"""Vendor API client: every call to the DataNest API goes through fetch_json().

What it handles, so the pipeline steps don't have to:
    cache      answer from output/gtm.sqlite if we asked before (rerun = 0 calls)
    rate limit at most `rate_per_second` calls (vendor allows 5/s; we use 4)
    retries    503, 429 rate_limited and timeouts → wait and try again (max_retries)
    quota      429 quota_exceeded or X-Quota-Remaining too low → stop calling,
               the run finishes with what is cached
    logging    calls and cache hits per stage, quota left

One bad answer never stops the run: fetch_json() returns (None, None) and logs
a warning; the caller marks that company and moves on.

Used by: gtm/enrich.py (lookups), gtm/contacts.py (people), followup/company.py (lookup, people, logo).

Rules implemented: data/enrichment_api/README.md (auth, limits, errors);
CLAUDE.md "Enrichment API" trap row; brief "When the API fails or rate-limits,
the pipeline keeps going and logs what happened."

LIVE CHANGES:
    Rate limit (e.g. 2/s)    → config.yaml `api.rate_per_second`.
    Retries / waits          → `api.max_retries`, `api.backoff_seconds`.
    Quota safety margin      → `api.min_quota_remaining`.
    Cache lifetime           → `api.cache_max_age_days`; `refresh=True` ignores the cache.
"""
import base64
import logging
import os
import time
from collections import Counter
from urllib.parse import urlencode

import requests
from dotenv import load_dotenv

from common import db
from common.config import PROJECT_ROOT

log = logging.getLogger(__name__)

# HTTP statuses that are a final answer about the company: cache and return them.
FINAL_STATUSES = (200, 400, 404)


def make_client(cfg: dict, refresh: bool = False) -> dict:
    """Set up everything the API calls need, in one dict passed to fetch_json().

    Args:
        cfg: the loaded config.yaml (uses `api` and `db_path`).
        refresh: True = ignore the cache and ask the vendor again (weekly refresh).
    Returns:
        A dict with the HTTP session, cache connection, settings and counters.
    Example: client = make_client(cfg); fetch_json(client, "/v1/companies/lookup", {...}, "lookup")
    Edge cases: no DATANEST_API_KEY in .env → a clear error before any call.
    Called by: gtm/accounts.py.
    """
    if os.environ.get("DATANEST_API_KEY") == "":   # empty in the terminal = missing (see common/llm.py)
        del os.environ["DATANEST_API_KEY"]
    load_dotenv(PROJECT_ROOT / ".env")     # copies the lines of .env into os.environ
    key = os.environ.get("DATANEST_API_KEY")
    if not key:
        raise RuntimeError("DATANEST_API_KEY is missing: copy .env.example to .env and fill it in.")

    # A Session reuses one connection and sends the auth header with every call.
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {key}"   # README: "Authorization: Bearer <key>"
    return {
        "settings": cfg["api"],
        "base_url": os.environ.get("DATANEST_BASE_URL", "http://localhost:8000"),
        "session": session,
        "conn": db.connect(PROJECT_ROOT / cfg["db_path"]),
        "refresh": refresh,
        "last_call": 0.0,             # time of the last real call (for the rate limit)
        "failed_in_a_row": 0,         # companies in a row where every try failed
        "stopped": False,             # True after quota_exceeded / low quota / bad key
        "quota_remaining": None,      # last X-Quota-Remaining seen
        "calls": Counter(),           # real API calls per stage (Counter = dict that starts at 0)
        "cache_hits": Counter(),      # answers served from the cache per stage
    }


def wait_for_rate_limit(client: dict) -> None:
    """Sleep just long enough to stay at or under rate_per_second.

    With 4/s, calls must be at least 0.25 s apart. This spacing is the simplest
    form of a token bucket for one caller making one call at a time.

    Example: two calls in a row at 4/s -> the second waits ~0.25 s.
    Called by: fetch_json(), before every real call.
    """
    gap = 1 / client["settings"]["rate_per_second"]
    # monotonic() is a clock that never jumps (unlike the wall clock), good for measuring gaps.
    wait = client["last_call"] + gap - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    client["last_call"] = time.monotonic()


def error_code(response: requests.Response) -> str | None:
    """Read the vendor's error code from an answer, if there is one.

    The vendor answers errors as {"detail": {"error": "not_found", "message": "..."}}
    (checked with curl on 9 Dec).
    Example: error_code(<429 response>) -> "quota_exceeded"
    Called by: fetch_json().
    """
    try:
        return response.json()["detail"]["error"]
    except (ValueError, KeyError, TypeError):    # not JSON, or another shape
        return None


def stop(client: dict, why: str) -> None:
    """Stop all further API calls for this run and say why, once.

    Called by: fetch_json() on quota_exceeded, low quota or a rejected key.
    """
    if not client["stopped"]:
        log.error("API calls stopped: %s. The run continues with cached data only.", why)
    client["stopped"] = True


def data_url(response: requests.Response) -> str:
    """Turn an image answer into a data: URL, text that holds the whole picture.

    The cache stores text (JSON), and the one-pager template accepts a data: URL as the logo.
    Example: data_url(<PNG response>) -> "data:image/png;base64,iVBORw0KGgo..."
    Called by: fetch_json() when binary=True.
    """
    kind = response.headers.get("Content-Type", "image/png").split(";")[0]
    # base64 writes any bytes as plain letters and digits, so they fit in text.
    return f"data:{kind};base64,{base64.b64encode(response.content).decode()}"


def fetch_json(client: dict, path: str, params: dict, stage: str,
               binary: bool = False) -> tuple[int | None, dict | None]:
    """Get one vendor answer: from the cache if possible, else from the API.

    Args:
        client: from make_client().
        path: e.g. "/v1/companies/lookup" or "/v1/companies/cmp_09001/people".
        params: query values, e.g. {"domain": "brandtwerk.de"} or {"page": 1}.
        stage: label for the call counts in the log, e.g. "lookup", "recovery", "people".
        binary: True for an image (the logo): a 200 answer becomes {"data_url": "data:image/png;base64,..."}.
    Returns:
        (status, body): status 200/400/404 with the JSON body, or
        (None, None) when no answer was possible (gave up after retries, or stopped).
    Example:
        fetch_json(client, "/v1/companies/lookup", {"domain": "brandtwerk.de"}, "lookup")
            -> (200, {"status": "ok", "company": {...}})
    Edge cases: 503 / rate_limited / timeout → retried; quota_exceeded → stop, no retry;
        failures are NOT cached, so the next run tries again.
    Called by: gtm/enrich.py, gtm/contacts.py, followup/company.py.
    """
    settings, conn = client["settings"], client["conn"]
    # urlencode(sorted(...)) gives the same key whatever order params were given in.
    key = f"{path}?{urlencode(sorted(params.items()))}"

    # 1. Cache first: a rerun with the same inputs makes 0 calls.
    if not client["refresh"]:
        cached = db.load_cached(conn, key, settings["cache_max_age_days"])
        if cached:
            client["cache_hits"][stage] += 1
            return cached

    # 2. Quota guard: once stopped, never call again in this run.
    if client["stopped"]:
        return (None, None)

    # 3. Call, retrying the temporary failures. backoff * 2**attempt = 1, 2, 4, 8 s.
    for attempt in range(settings["max_retries"] + 1):
        backoff = settings["backoff_seconds"] * 2 ** attempt
        wait_for_rate_limit(client)
        client["calls"][stage] += 1
        try:
            response = client["session"].get(client["base_url"] + path, params=params,
                                             timeout=settings["timeout_seconds"])
        except requests.RequestException as error:      # timeout, connection refused, ...
            log.warning("%s: %s (try %d)", key, type(error).__name__, attempt + 1)
            time.sleep(backoff)
            continue

        client["failed_in_a_row"] = 0                   # the vendor answered: it's up
        # Every answer (errors too) reports the quota left; remember the latest.
        if "X-Quota-Remaining" in response.headers:
            client["quota_remaining"] = int(response.headers["X-Quota-Remaining"])
        status, code = response.status_code, error_code(response)

        # RULE (README): 10k/day; quota_exceeded has no Retry-After → stop, don't retry.
        if status == 429 and code == "quota_exceeded":
            stop(client, "daily quota exceeded")
            return (None, None)
        # RULE (README): 5/s; rate_limited says how long to wait in Retry-After (seconds).
        if status == 429:
            time.sleep(float(response.headers.get("Retry-After", backoff)))
            continue
        # The vendor is "not perfectly reliable": ~3% random 503s. Wait, then retry.
        if status >= 500:
            log.warning("%s: HTTP %d (try %d)", key, status, attempt + 1)
            time.sleep(backoff)
            continue
        # A wrong key fails every call the same way: stop instead of trying 1,600 times.
        if status == 401:
            stop(client, "the API key was rejected (check DATANEST_API_KEY in .env)")
            return (None, None)

        if binary and status == 200:
            body = {"data_url": data_url(response)}        # PNG bytes, not JSON
        else:
            body = response.json() if response.content else None
        if status in FINAL_STATUSES:
            # RULE (CLAUDE.md): cache every final answer, 404s included.
            db.save_cached(conn, key, status, body)
        else:
            log.warning("%s: unexpected HTTP %d, not cached", key, status)
        # Stop early while some quota is left for next week's refresh.
        if client["quota_remaining"] is not None and client["quota_remaining"] < settings["min_quota_remaining"]:
            stop(client, f"only {client['quota_remaining']} calls left today")
        return (status, body)

    log.warning("%s: gave up after %d tries", key, settings["max_retries"] + 1)
    # One bad company never stops the run, but 3 in a row means the vendor is down or
    # unreachable: stop instead of waiting ~30 s per company for hours. LIVE CHANGE: the 3.
    client["failed_in_a_row"] += 1
    if client["failed_in_a_row"] >= 3:
        stop(client, "3 companies in a row failed completely: is the vendor API running? "
                     "(check http://localhost:8000/v1/health)")
    return (None, None)


def log_summary(client: dict) -> None:
    """Log real calls and cache hits per stage, and the quota left.

    Example log line: "API lookup: 1452 calls, 0 from cache"
    Called by: gtm/accounts.py at the end of a run.
    """
    for stage in sorted(set(client["calls"]) | set(client["cache_hits"])):
        log.info("API %s: %d calls, %d from cache", stage, client["calls"][stage], client["cache_hits"][stage])
    log.info("API quota remaining: %s", client["quota_remaining"])
