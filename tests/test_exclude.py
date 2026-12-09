"""Tests for gtm/exclude.py, stage "csv": who must never be contacted, and who isn't ICP."""
import pandas as pd
import pytest

from common.config import PROJECT_ROOT, load_config
from gtm import clean, dedupe, exclude

CFG = load_config()

# A small made-up never-contact list, so each rule is tested on its own.
ENTRIES = [
    {"kind": "customer", "name": "AutoData", "name_key": "autodata", "domain": "autodata.com"},
    {"kind": "customer", "name": "HofPath", "name_key": "hofpath", "domain": None},
    {"kind": "competitor", "name": "CertiFlow GmbH", "name_key": "certiflow", "domain": "certiflow.io"},
]


@pytest.mark.parametrize("domain, keys, expected", [
    ("certiflow.io", ["whatever"], "competitor (domain match: CertiFlow GmbH)"),
    ("hofpath.at", ["hofpath"], "customer (name match: HofPath)"),          # their side has no domain
    (None, ["autodata"], "customer (name match: AutoData)"),                 # our side has no domain
    ("autodata.tech", ["autodata"], "possible customer – review (same name as AutoData, autodata.com)"),
    ("autodatahandel.de", ["autodata handel"], None),                        # different name: kept
    ("x.de", ["brandttec medizintechnik", "autodata"], "possible customer – review (same name as AutoData, autodata.com)"),
    ("x.de", [""], None),                                                    # empty name never matches
])
def test_match_never_contact(domain, keys, expected):
    """ICP.md "Never contact" + open question 5 (same name, other domain -> review)."""
    assert exclude.match_never_contact(domain, keys, ENTRIES) == expected


def company(**values) -> pd.Series:
    """One deduped company that passes every check unless a test changes a field."""
    row = {"domain": "ok.de", "all_name_keys": "ok", "country_code": "DE", "industry_group": "tech",
           "industry_raw": "Software", "employees_min": 50, "employees_max": 50, "employees_raw": "50"}
    return pd.Series(row | values)


@pytest.mark.parametrize("values, expected", [
    ({}, None),
    ({"country_code": "NL"}, "outside DACH (NL)"),
    ({"country_code": None}, None),                                          # unknown country: vendor decides
    ({"industry_group": "not_fit", "industry_raw": "Bau"}, "not-fit industry (Bau)"),
    ({"industry_group": "unknown"}, None),                                   # unknown industry: vendor decides
    ({"employees_min": 1, "employees_max": 5, "employees_raw": "5"}, "too small (CSV: 5 employees)"),
    ({"employees_min": 1, "employees_max": 10, "employees_raw": "1-10"}, None),  # may be 10: vendor decides
    ({"employees_min": 1001, "employees_max": 5000, "employees_raw": "1001-5000"},
     "too large (CSV: 1001-5000 employees)"),
    ({"employees_min": pd.NA, "employees_max": pd.NA}, None),                # unknown size: vendor decides
])
def test_csv_reason(values, expected):
    """ICP.md "Not a fit": outside DACH, other industries, <10 or >500. Unknowns stay."""
    assert exclude.csv_reason(company(**values), [], CFG) == expected


def test_prefilter_off_keeps_industry_and_size():
    """config prefilter.csv_industry_size = false: only never-contact and country exclude."""
    cfg = CFG | {"prefilter": {"csv_industry_size": False}}
    row = company(industry_group="not_fit", industry_raw="Bau", employees_min=2, employees_max=2)
    assert exclude.csv_reason(row, [], cfg) is None


@pytest.fixture(scope="module")
def excluded():
    """The real kit file: clean -> dedupe -> exclude (csv)."""
    raw = clean.read_companies(PROJECT_ROOT / "data" / "companies.csv")
    return exclude.run(dedupe.run(clean.run(raw, CFG), CFG), CFG, stage="csv")


def reason_for(df: pd.DataFrame, domain: str) -> str | None:
    return df.loc[df["domain"] == domain, "exclude_reason"].iloc[0]


def test_real_traps(excluded):
    """Kit traps: comma-domain competitor, customer under another domain, short-name customer."""
    assert reason_for(excluded, "certiflow.io").startswith("competitor (domain match")   # CSV: certiflow,io
    assert reason_for(excluded, "autodata.tech").startswith("possible customer – review")
    assert reason_for(excluded, "brandttecmedizintechnik.ch").startswith("possible customer – review")
    assert pd.isna(reason_for(excluded, "autodatahandel.de"))        # kept; pandas stores "no reason" as NaN


def test_nothing_is_deleted(excluded):
    """Rule (CLAUDE.md §5): excluded companies stay, with a reason and the stage."""
    assert len(excluded) == 2702
    has_reason = excluded["exclude_reason"].notna()
    assert (excluded.loc[has_reason, "exclude_stage"] == "csv").all()
    assert excluded.loc[~has_reason, "exclude_stage"].isna().all()


# --- stage "vendor" ----------------------------------------------------------

def found(**values) -> pd.Series:
    """One company the vendor found, passing every check unless a test changes a field."""
    row = {"lookup_status": "ok", "vendor_domain": "ok.de", "moved_to": None, "vendor_name": "OK GmbH",
           "vendor_country": "DE", "vendor_employees": 80, "vendor_industry": "Software / SaaS"}
    return pd.Series(row | values)


@pytest.mark.parametrize("values, expected", [
    ({}, None),
    ({"vendor_country": "PL"}, "outside DACH (vendor: PL)"),
    ({"vendor_industry": "Construction"}, "not-fit industry (vendor: Construction)"),
    ({"vendor_industry": "Telecommunications"}, None),                      # unmapped label: not excluded
    ({"vendor_employees": 5}, "too small (vendor: 5 employees)"),
    ({"vendor_employees": 1200}, "too large (vendor: 1200 employees)"),
    ({"vendor_employees": 10}, None),                                       # the ICP range includes 10 and 500
    ({"vendor_employees": 500}, None),
    ({"moved_to": "certiflow.io"}, "competitor (domain match: CertiFlow GmbH)"),       # moved to a competitor
    ({"vendor_domain": "autodata.com"}, "customer (domain match: AutoData)"),          # recovered domain = customer
    ({"vendor_name": "HofPath GmbH"}, "customer (name match: HofPath)"),               # vendor name = customer
    ({"lookup_status": "not_found", "vendor_country": None}, None),          # no vendor data: pass 1 stands
])
def test_vendor_reason(values, expected):
    """CLAUDE.md pipeline step 6: re-check vendor domain, moved domain, name, country, size, industry."""
    assert exclude.vendor_reason(found(**values), ENTRIES, CFG) == expected


def test_vendor_stage_keeps_first_reason():
    """A company excluded in pass 1 keeps its CSV reason; pass 2 only checks the rest."""
    df = pd.DataFrame([found(vendor_country="PL", exclude_reason="customer (domain match: X)", exclude_stage="csv"),
                       found(vendor_country="PL", exclude_reason=None, exclude_stage=None)])
    out = exclude.run(df, CFG, stage="vendor")
    assert list(out["exclude_reason"]) == ["customer (domain match: X)", "outside DACH (vendor: PL)"]
    assert list(out["exclude_stage"]) == ["csv", "vendor"]
