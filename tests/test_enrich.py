"""Tests for gtm/enrich.py. The vendor is faked: a dict of domain -> answer."""
import pandas as pd
import pytest

from common import api_client
from common.config import load_config
from gtm import enrich

CFG = load_config()


def company(name: str, domain: str, city: str = "Köln", **extra) -> tuple:
    """A vendor "ok" answer in the real shape (checked on brandtwerk.de)."""
    return 200, {"status": "ok", "company": {"id": f"cmp_{domain}", "name": name, "domain": domain,
                                             "city": city, "country_code": "DE", "employee_count": 80,
                                             "certifications": [], "last_funding": None,
                                             "open_roles": []} | extra}


NOT_FOUND = (404, {"detail": {"error": "not_found", "message": "..."}})


@pytest.fixture
def vendor(monkeypatch):
    """Replace fetch_json with a fake vendor. Fill vendor["answers"]; vendor["asked"] lists
    every domain requested, in order. Unknown domains answer 404."""
    state = {"answers": {}, "asked": []}

    def fake_fetch(client, path, params, stage):
        state["asked"].append(params["domain"])
        return state["answers"].get(params["domain"], NOT_FOUND)

    monkeypatch.setattr(api_client, "fetch_json", fake_fetch)
    return state


def row(**values) -> pd.Series:
    base = {"domain": None, "linkedin_slug": None, "name_key": "holzware analytics",
            "all_name_keys": "holzware analytics", "city": "Köln", "country_code": "DE",
            "exclude_reason": None, "domain_source": None}
    return pd.Series(base | values)


def test_lookup_ok(vendor):
    vendor["answers"]["firm.de"] = company("Firm GmbH", "firm.de")
    status, found, moved_to = enrich.lookup_domain({}, "firm.de", "lookup")
    assert (status, found["name"], moved_to) == ("ok", "Firm GmbH", None)


def test_moved_is_followed_once(vendor):
    """CLAUDE.md: follow "moved" once and record the new domain."""
    vendor["answers"]["old.de"] = (200, {"status": "moved", "new_domain": "new.de"})
    vendor["answers"]["new.de"] = company("Firm GmbH", "new.de")
    status, found, moved_to = enrich.lookup_domain({}, "old.de", "lookup")
    assert (status, found["domain"], moved_to) == ("ok", "new.de", "new.de")


def test_moved_twice_is_not_followed_again(vendor):
    """Only one hop: a chain of moves stops after the first (no loops, bounded calls)."""
    vendor["answers"]["a.de"] = (200, {"status": "moved", "new_domain": "b.de"})
    vendor["answers"]["b.de"] = (200, {"status": "moved", "new_domain": "c.de"})
    assert enrich.lookup_domain({}, "a.de", "lookup")[0] == "moved_again"
    assert vendor["asked"] == ["a.de", "b.de"]


def test_failed_and_error_codes(vendor):
    """The run keeps going: no answer -> "failed"; 400/404 -> the vendor's error code."""
    vendor["answers"]["down.de"] = (None, None)
    vendor["answers"]["www.bad.de"] = (400, {"detail": {"error": "invalid_domain", "message": "..."}})
    assert enrich.lookup_domain({}, "down.de", "lookup")[0] == "failed"
    assert enrich.lookup_domain({}, "www.bad.de", "lookup")[0] == "invalid_domain"
    assert enrich.lookup_domain({}, "nobody.de", "lookup")[0] == "not_found"


@pytest.mark.parametrize("values, expected", [
    ({"linkedin_slug": "holzwareanalytics"}, ["holzwareanalytics.de", "holzware.de", "holzwareanalytics.com"]),
    ({"linkedin_slug": "holzware-hq"}, ["holzware-hq.de", "holzwareanalytics.de", "holzware.de"]),
    ({"country_code": "AT"}, ["holzwareanalytics.at", "holzware.at", "holzwareanalytics.com"]),
    ({"country_code": None}, ["holzwareanalytics.com", "holzware.com", "holzwareanalytics.io"]),
    ({"name_key": "codesoft"}, ["codesoft.de", "codesoft.com", "codesoft.io"]),
])
def test_candidate_domains(values, expected):
    """Domain recovery 2b: stems x country TLD first, then .com .io ...; max 3, no repeats."""
    assert enrich.candidate_domains(row(**values), CFG) == expected


def test_recovery_keeps_first_verified_match(vendor):
    """A hit counts only if the vendor's name (and city) match; then stop trying."""
    vendor["answers"]["holzwareanalytics.de"] = company("Holzware Analytics GmbH", "holzwareanalytics.de")
    domain, status, found, _ = enrich.recover_domain({}, row(), CFG)
    assert (domain, status) == ("holzwareanalytics.de", "ok")
    assert vendor["asked"] == ["holzwareanalytics.de"]


def test_recovery_rejects_another_company(vendor):
    """holzware.de exists but is a different company: not accepted, keep trying."""
    vendor["answers"]["holzware.de"] = company("Holzware Möbel GmbH", "holzware.de")
    vendor["answers"]["holzwareanalytics.com"] = company("Holzware Analytics", "holzwareanalytics.com")
    domain, status, _, _ = enrich.recover_domain({}, row(), CFG)
    assert domain == "holzwareanalytics.com"
    assert len(vendor["asked"]) == 3


def test_recovery_rejects_same_name_other_city(vendor):
    vendor["answers"]["holzwareanalytics.de"] = company("Holzware Analytics", "holzwareanalytics.de", city="Berlin")
    domain, status, _, _ = enrich.recover_domain({}, row(), CFG)
    assert (domain, status) == (None, "no_domain_found")


def test_recovery_stops_after_max_tries(vendor):
    """Quota: never more than max_tries guesses per company."""
    enrich.recover_domain({}, row(linkedin_slug="other"), CFG)
    assert len(vendor["asked"]) == CFG["domain_recovery"]["max_tries"]


def test_run_skips_excluded_and_fills_vendor_columns(vendor):
    """Excluded companies cost no calls; vendor values land in vendor_* columns."""
    vendor["answers"]["firm.de"] = company("Firm GmbH", "firm.de", certifications=["ISO 27001", "TISAX"],
                                           last_funding={"months_ago": 5, "amount_eur": 6000000},
                                           open_roles=["IT Security Manager (m/w/d)", "Backend Engineer"])
    df = pd.DataFrame([row(domain="firm.de"), row(domain="customer.de", exclude_reason="customer")])
    out = enrich.run(df, CFG, {})
    assert vendor["asked"] == ["firm.de"]
    first = out.iloc[0]
    assert first["lookup_status"] == "ok" and first["vendor_employees"] == 80
    assert first["vendor_certifications"] == "ISO 27001; TISAX"
    assert first["vendor_funding_months_ago"] == 5
    assert first["vendor_open_roles"] == "IT Security Manager (m/w/d); Backend Engineer"
    assert pd.isna(out.iloc[1]["lookup_status"])


def test_run_records_recovered_domain(vendor):
    vendor["answers"]["holzwareanalytics.de"] = company("Holzware Analytics GmbH", "holzwareanalytics.de")
    out = enrich.run(pd.DataFrame([row()]), CFG, {})
    assert out.iloc[0]["domain"] == "holzwareanalytics.de"
    assert out.iloc[0]["domain_source"] == "derived+vendor_verified"
