"""Tests for followup/company.py: company facts, logo and people, never a real vendor call.

Rules proved (CLAUDE.md "company.py (code)", "Task 1 link"):
- a Task 1 company: vendor facts from the cache (0 new calls), Task 1 panel for the AE only
- Task 1's score / reason / talking points / CSV notes and the vendor's funding / open roles
  never reach the "company" dict the writer sees
- a company not in Task 1 → one /lookup (cached: the rerun makes 0 calls); "moved" followed once
- logo: null or a dead link (404) → None (the name shows instead), never a crash
- people: who left is skipped, an "invalid" email becomes None, pages are followed
- not found / vendor down / no domain → company None + a plain message for the AE
- Task 1 excluded the company → a warning in the AE panel
"""
from types import SimpleNamespace

import pytest

from common import api_client, db
from common.config import load_config
from followup import company as C

CFG = load_config()
LOGO = "http://localhost:8000/v1/companies/cmp_1/logo"
VENDOR = {"id": "cmp_1", "name": "Testwerk Software GmbH", "domain": "testwerk.de", "country_code": "DE",
          "city": "Ingolstadt", "employee_count": 85, "industry": "Automotive Supplier", "founded_year": 2014,
          "certifications": [], "last_funding": {"months_ago": 11, "amount_eur": 6000000},
          "logo_url": LOGO, "open_roles": ["IT Security Manager (m/w/d)"]}


def person(first: str, last: str, title: str, email_status: str = "verified", here: bool = True) -> dict:
    return {"id": f"p_{first}", "first_name": first, "last_name": last, "title": title,
            "email": f"{first.lower()}@testwerk.de", "email_status": email_status,
            "linkedin_url": None, "still_at_company": here, "last_verified_days_ago": 9}


PEOPLE_1 = {"data": [person("Jana", "Kessler", "CTO"), person("Old", "Boss", "CEO", here=False),
                     person("Tobias", "Wendt", "Head of IT", email_status="invalid")], "next_page": 2}
PEOPLE_2 = {"data": [person("Michael", "Brandt", "CEO")], "next_page": None}


def reply(status: int, body: dict | None = None) -> SimpleNamespace:
    """A fake vendor answer; a PNG when body is None and status is 200."""
    content = b"\x89PNG" if body is None else b"x"
    return SimpleNamespace(status_code=status, headers={"X-Quota-Remaining": "5000", "Content-Type": "image/png"},
                           json=lambda: body, content=content)


def routes(vendor: dict = VENDOR, logo: SimpleNamespace | None = None) -> dict:
    """The fake vendor: (path, params) → answer."""
    return {("/v1/companies/lookup", (("domain", vendor["domain"]),)): reply(200, {"status": "ok", "company": vendor}),
            ("/v1/companies/cmp_1/people", (("page", 1),)): reply(200, PEOPLE_1),
            ("/v1/companies/cmp_1/people", (("page", 2),)): reply(200, PEOPLE_2),
            ("/v1/companies/cmp_1/logo", ()): logo or reply(200)}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A real api_client with a temp SQLite file, no sleeping, and a fake session reading client["routes"]."""
    monkeypatch.setenv("DATANEST_API_KEY", "dn_test_fake")
    monkeypatch.setattr(api_client.time, "sleep", lambda s: None)
    cfg = CFG | {"db_path": str(tmp_path / "test.sqlite"), "api": CFG["api"] | {"rate_per_second": 1000}}
    c = api_client.make_client(cfg)
    c["routes"] = routes()

    def fake_get(url, params, timeout):
        path = url.removeprefix(c["base_url"])
        return c["routes"].get((path, tuple(sorted(params.items()))), reply(404, {"detail": {"error": "not_found"}}))

    c["session"] = SimpleNamespace(get=fake_get)
    return c


def add_task1_account(client: dict, **values: object) -> None:
    """Write one row into a Task 1 accounts table, the way gtm/export.py does."""
    # Every column the panel and the picker read exists, as in the real table (unset → None).
    # (SQLite quirk: a missing column in "double quotes" is read as a text value, not an error.)
    empty = dict.fromkeys(("company_id", "domain", "city", *C.PANEL_COLUMNS))
    row = empty | {"company_id": "acc_1", "company_name": "Testwerk Software GmbH", "domain": "testwerk.de",
                   "city": "Ingolstadt", "status": "assigned", "score": 93,
                   "reason": "Automotive supplier, raised €6.0M", "talking_points": "Congrats on raising €6.0M",
                   "csv_notes": "hot lead (old)"} | values
    db.ensure_table(client["conn"], "accounts", "company_id", list(row))
    db.upsert_rows(client["conn"], "accounts", "company_id", [row], [], [])


def total_calls(client: dict) -> int:
    return sum(client["calls"].values())


# --- Golden path ---------------------------------------------------------------------------

def test_vendor_company_with_logo_and_people(client) -> None:
    """Not in Task 1: lookup + 2 people pages + logo; customer-safe fields only."""
    result = C.run("https://www.Testwerk.de/en/home", client, CFG)     # messy input is cleaned
    company = result["company"]
    assert result["problem"] is None and result["task1"] is None
    assert company["source"] == "vendor" and company["short_name"] == "Testwerk Software"
    assert company["logo"] == "data:image/png;base64,iVBORw=="
    assert company["people"] == [
        {"name": "Jana Kessler", "title": "CTO", "email": "jana@testwerk.de"},
        {"name": "Tobias Wendt", "title": "Head of IT", "email": None},        # invalid → AE types it
        {"name": "Michael Brandt", "title": "CEO", "email": "michael@testwerk.de"}]   # "Old Boss" left
    assert total_calls(client) == 4


def test_internal_fields_never_reach_the_writer(client) -> None:
    """Funding, open roles, score, reason, talking points and CSV notes stay out of "company"."""
    add_task1_account(client)
    result = C.run("testwerk.de", client, CFG)
    assert set(result["company"]) == set(C.CUSTOMER_SAFE) | {"short_name", "logo", "people", "source"}
    text = str(result["company"])
    for internal in ("6000000", "€", "IT Security Manager", "hot lead", "93", "Congrats"):
        assert internal not in text
    # … but the AE sees them in the side panel.
    assert result["task1"]["csv_notes"] == "hot lead (old)" and result["task1"]["score"] == 93
    assert result["company"]["source"] == "task1"


def test_rerun_makes_zero_calls(client) -> None:
    """Everything is cached: the second run asks the vendor nothing (Task 1 companies are already cached)."""
    first = C.run("testwerk.de", client, CFG)
    calls = total_calls(client)
    assert C.run("testwerk.de", client, CFG) == first
    assert total_calls(client) == calls


# --- Logo -----------------------------------------------------------------------------------

def test_no_logo_url_means_no_call(client) -> None:
    client["routes"] = routes(VENDOR | {"logo_url": None})
    assert C.run("testwerk.de", client, CFG)["company"]["logo"] is None
    assert client["calls"]["followup_logo"] == 0


def test_dead_logo_link_gives_none(client) -> None:
    """~5% of logo links 404 (API README): the name shows instead, no crash."""
    client["routes"] = routes(logo=reply(404, {"detail": {"error": "not_found"}}))
    assert C.run("testwerk.de", client, CFG)["company"]["logo"] is None


# --- Lookup problems ----------------------------------------------------------------------------

def test_moved_is_followed_once(client) -> None:
    client["routes"] |= {("/v1/companies/lookup", (("domain", "old-testwerk.de"),)):
                         reply(200, {"status": "moved", "new_domain": "testwerk.de"})}
    assert C.run("old-testwerk.de", client, CFG)["company"]["domain"] == "testwerk.de"


def test_not_found_gives_a_plain_message(client) -> None:
    result = C.run("nobody.de", client, CFG)
    assert result["company"] is None
    assert result["problem"].startswith("We couldn't find nobody.de")


def test_vendor_down_gives_a_plain_message(client) -> None:
    """503 on every try: no crash, the AE can go on and fill the company fields in."""
    client["routes"] = {k: reply(503, {"detail": {"error": "unavailable"}}) for k in routes()}
    result = C.run("testwerk.de", client, CFG)
    assert result["company"] is None and "didn't answer" in result["problem"]


def test_no_domain(client) -> None:
    """A LinkedIn link or nothing is not a domain: ask the AE, call nothing."""
    for value in ("", None, "linkedin.com/company/testwerk"):
        assert C.run(value, client, CFG)["problem"] == C.MESSAGES["no_domain"]
    assert total_calls(client) == 0


# --- Task 1 link ----------------------------------------------------------------------------

def test_excluded_company_warns_the_ae(client) -> None:
    add_task1_account(client, status="excluded", exclude_reason="customer (domain match)")
    result = C.run("testwerk.de", client, CFG)
    assert result["task1"]["warning"] == "Task 1 excluded this company: customer (domain match)"


def test_search_task1(client) -> None:
    add_task1_account(client)
    assert [r["domain"] for r in C.search_task1(client["conn"], "TESTWERK")] == ["testwerk.de"]
    assert C.search_task1(client["conn"], "  ") == []


def test_search_without_task1_db(client) -> None:
    """Task 1 never ran: the picker is empty, the AE types a domain instead."""
    assert C.search_task1(client["conn"], "testwerk") == []


@pytest.mark.parametrize("name, short", [("Brandtwerk Software GmbH", "Brandtwerk Software"),
                                         ("KesselWave AG", "KesselWave"), ("Klarflow", "Klarflow")])
def test_short_name(name: str, short: str) -> None:
    assert C.short_name(name, CFG["legal_forms"]) == short
