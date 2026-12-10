"""Tests for common/api_client.py and common/db.py. The real API is never called:
a fake session plays back prepared answers, and sleeping is switched off."""
from types import SimpleNamespace

import pytest
import requests

from common import api_client, db
from common.config import load_config

CFG = load_config()
LOOKUP = "/v1/companies/lookup"
OK = {"status": "ok", "company": {"id": "cmp_1", "name": "Firm GmbH"}}


def answer(status: int, body: dict | None = None, headers: dict | None = None) -> SimpleNamespace:
    """A fake HTTP response with what fetch_json reads: status, headers, json(), content."""
    return SimpleNamespace(status_code=status, headers={"X-Quota-Remaining": "5000"} | (headers or {}),
                           json=lambda: body, content=b"x" if body is not None else b"")


def vendor_error(status: int, code: str, headers: dict | None = None) -> SimpleNamespace:
    """A fake vendor error in the real shape (checked with curl): {"detail": {"error": code}}."""
    return answer(status, {"detail": {"error": code, "message": "..."}}, headers)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A client with a temp cache file, a fast rate limit, no real sleeping, and a fake session.

    Put answers in client["replies"]; each real call takes the next one.
    client["slept"] lists every wait in seconds.
    """
    monkeypatch.setenv("DATANEST_API_KEY", "dn_test_fake")
    slept = []
    monkeypatch.setattr(api_client.time, "sleep", slept.append)
    cfg = CFG | {"db_path": str(tmp_path / "test.sqlite"), "api": CFG["api"] | {"rate_per_second": 1000}}
    c = api_client.make_client(cfg)
    c["replies"], c["slept"] = [], slept

    def fake_get(url, params, timeout):
        reply = c["replies"].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    c["session"] = SimpleNamespace(get=fake_get)
    return c


def lookup(c: dict, domain: str = "firm.de") -> tuple:
    return api_client.fetch_json(c, LOOKUP, {"domain": domain}, "lookup")


def test_second_call_comes_from_cache(client):
    """Brief: running it twice makes no unnecessary API calls."""
    client["replies"] = [answer(200, OK)]
    assert lookup(client) == (200, OK)
    assert lookup(client) == (200, OK)
    assert client["calls"]["lookup"] == 1 and client["cache_hits"]["lookup"] == 1


def test_404_is_cached_too(client):
    """CLAUDE.md: cache every final answer, 404s included (a rerun doesn't ask again)."""
    client["replies"] = [vendor_error(404, "not_found")]
    assert lookup(client)[0] == 404
    assert lookup(client)[0] == 404
    assert client["calls"]["lookup"] == 1


def test_503_is_retried_then_succeeds(client):
    """README: occasional 503s. Retry with a growing wait; the run keeps going."""
    client["replies"] = [answer(503), answer(503), answer(200, OK)]
    assert lookup(client) == (200, OK)
    assert client["calls"]["lookup"] == 3
    assert [s for s in client["slept"] if s >= 1] == [1, 2]   # backoff doubles: 1 s, then 2 s (tiny rate-limit waits ignored)


def test_rate_limited_waits_retry_after(client):
    """README: 429 rate_limited comes with Retry-After; wait that long, then retry."""
    client["replies"] = [vendor_error(429, "rate_limited", {"Retry-After": "3"}), answer(200, OK)]
    assert lookup(client) == (200, OK)
    assert 3.0 in client["slept"]


def test_quota_exceeded_stops_without_retry(client):
    """README: 429 quota_exceeded → stop all calls, don't retry; later calls make 0 requests."""
    client["replies"] = [vendor_error(429, "quota_exceeded")]
    assert lookup(client) == (None, None)
    assert client["stopped"] and client["calls"]["lookup"] == 1
    assert lookup(client, "other.de") == (None, None)    # no reply queued: a call would crash
    assert client["calls"]["lookup"] == 1


def test_gives_up_after_max_retries_and_does_not_cache(client):
    """One bad company never stops the run: give up, return (None, None), retry next run."""
    tries = CFG["api"]["max_retries"] + 1
    client["replies"] = [answer(503)] * tries
    assert lookup(client) == (None, None)
    assert db.load_cached(client["conn"], f"{LOOKUP}?domain=firm.de", 7) is None


def test_timeout_is_retried(client):
    """README: some answers are slow; a timeout is retried like a 503."""
    client["replies"] = [requests.Timeout(), answer(200, OK)]
    assert lookup(client) == (200, OK)


def test_low_quota_stops_after_saving_the_answer(client):
    """CLAUDE.md: stop when X-Quota-Remaining is low, but keep the answer just paid for."""
    client["replies"] = [answer(200, OK, {"X-Quota-Remaining": "10"})]
    assert lookup(client) == (200, OK)
    assert client["stopped"]
    assert lookup(client) == (200, OK)                    # still served from the cache


def test_refresh_ignores_the_cache(client):
    """--refresh (weekly update): ask the vendor again even if the answer is cached."""
    client["replies"] = [answer(200, OK), answer(200, OK | {"status": "moved"})]
    lookup(client)
    client["refresh"] = True
    assert lookup(client)[1]["status"] == "moved"
    assert client["calls"]["lookup"] == 2


def test_cache_expires(tmp_path):
    """Cache expiry: an answer older than cache_max_age_days counts as missing."""
    conn = db.connect(tmp_path / "t.sqlite")
    db.save_cached(conn, "k", 200, OK)
    assert db.load_cached(conn, "k", max_age_days=7) == (200, OK)
    assert db.load_cached(conn, "k", max_age_days=0) is None


def test_missing_key_gives_a_clear_error(monkeypatch):
    """No key in .env → a plain error before any call."""
    monkeypatch.delenv("DATANEST_API_KEY", raising=False)
    monkeypatch.setattr(api_client, "load_dotenv", lambda path: None)   # don't read the real .env
    with pytest.raises(RuntimeError, match="DATANEST_API_KEY is missing"):
        api_client.make_client(CFG)


def test_vendor_down_stops_after_three_companies(client):
    """If the vendor API isn't running, stop after 3 companies in a row fail completely,
    instead of waiting ~30 s per company for hours. Calls already cached still work."""
    tries = CFG["api"]["max_retries"] + 1
    client["replies"] = [requests.ConnectionError("refused")] * (3 * tries)
    for n in range(4):
        assert api_client.fetch_json(client, LOOKUP, {"domain": f"x{n}.de"}, "lookup") == (None, None)
    assert client["stopped"] and client["replies"] == []      # the 4th company made no call


def test_logo_is_cached_as_a_data_url(client):
    """binary=True (the logo): the PNG becomes a data: URL, is cached, and a rerun makes 0 calls."""
    png = SimpleNamespace(status_code=200, headers={"Content-Type": "image/png", "X-Quota-Remaining": "5000"},
                          content=b"\x89PNG", json=lambda: None)
    client["replies"] = [png]
    first = api_client.fetch_json(client, "/v1/companies/cmp_1/logo", {}, "logo", binary=True)
    again = api_client.fetch_json(client, "/v1/companies/cmp_1/logo", {}, "logo", binary=True)
    assert first == again == (200, {"data_url": "data:image/png;base64,iVBORw=="})
    assert client["calls"]["logo"] == 1 and client["cache_hits"]["logo"] == 1


def test_logo_404_stays_json(client):
    """A dead logo link (~5% in the kit) is a normal 404 answer, cached like any other."""
    client["replies"] = [vendor_error(404, "not_found")]
    status, body = api_client.fetch_json(client, "/v1/companies/cmp_1/logo", {}, "logo", binary=True)
    assert status == 404 and body["detail"]["error"] == "not_found"
