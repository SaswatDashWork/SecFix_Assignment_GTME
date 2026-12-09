"""Tests for gtm/score.py: ICP signals, weights from config, plain-words reason, stable rank."""
import pandas as pd
import pytest

from common.config import load_config
from gtm import score

CFG = load_config()


def company(**values) -> pd.Series:
    """A kept tech company with 85 staff and no signals, unless a test changes a field.
    Base score: tech 25 + size known 10 = 35."""
    row = {"company_id": "acc_1", "industry": "Software / SaaS", "industry_group": "tech",
           "employees_min": 85, "employees_max": 85, "employees_source": "vendor",
           "vendor_funding_months_ago": None, "vendor_funding_eur": None,
           "vendor_open_roles": "Senior Backend Engineer", "vendor_certifications": "",
           "notes": "", "source": "Partner list", "lookup_status": "ok", "domain_source": "csv",
           "exclude_reason": None}
    return pd.Series(row | values)


def scored(**values) -> dict:
    return score.score_company(company(**values), CFG)


def test_base_company():
    out = scored()
    assert (out["score"], out["score_detail"]) == (35, "tech +25; size known +10")
    assert (out["signals"], out["priority"], out["likely_need"]) == ("", "C", "ISO 27001")
    assert out["reason"] == "Software / SaaS, 85 staff."


def test_all_three_signals():
    """ICP.md signals: funding <= 12 months, security hiring, automotive without TISAX."""
    out = scored(industry="Automotive Supplier", industry_group="tech_near",
                 vendor_funding_months_ago=11, vendor_funding_eur=6_000_000,
                 vendor_open_roles="IT Security Manager (m/w/d); Senior Backend Engineer")
    assert out["score"] == 20 + 10 + 20 + 20 + 20
    assert out["signals"] == "funding; security hiring; no TISAX"
    assert out["priority"] == "A"
    assert out["reason"] == ("Automotive Supplier, 85 staff, raised €6.0M 11 months ago, "
                             "hiring IT Security Manager (m/w/d), no TISAX.")
    assert out["likely_need"] == "TISAX (likely AL2)"


@pytest.mark.parametrize("values, signal", [
    ({"vendor_funding_months_ago": 12}, "funding"),                         # 12 is inside the window
    ({"vendor_funding_months_ago": 13}, ""),                                # 13 is not
    ({"vendor_open_roles": "Senior Backend Engineer"}, ""),                 # not a security role
    ({"vendor_open_roles": "Informationssicherheitsbeauftragter (m/w/d)"}, "security hiring"),
    ({"industry": "Automobilzulieferer"}, "no TISAX"),                      # German label counts
    ({"industry": "Automotive Supplier", "vendor_certifications": "TISAX"}, ""),   # has TISAX
])
def test_each_signal(values, signal):
    """Trap (CLAUDE.md): only security titles count as the hiring signal."""
    assert scored(**values)["signals"] == signal


def test_iso_27001_lowers_but_does_not_exclude():
    """ICP.md: companies with ISO 27001 are a lower priority, still scored and ranked."""
    out = scored(vendor_certifications="ISO 27001")
    assert out["score"] == 35 - 15
    assert out["reason"] == "Software / SaaS, 85 staff, already ISO 27001 (lower priority)."
    assert out["likely_need"] == "has ISO 27001: check TISAX / renewal"


def test_notes_nudge_and_flag_but_are_not_facts():
    """Open question 2: notes change the score slightly and are shown as flags."""
    out = scored(notes="not interested 2024; already has ISO?", vendor_certifications="ISO 27001")
    assert out["score"] == 35 - 15 - 5
    assert out["flags"] == "Note: not interested 2024 | Note 'already has ISO?': vendor confirms ISO 27001"


def test_already_has_iso_note_checked_against_vendor():
    out = scored(notes="already has ISO?")
    assert out["flags"] == "Note 'already has ISO?': vendor shows no ISO 27001"
    assert out["score"] == 35                                                # the note itself is 0 points


def test_source_nudge():
    assert scored(source="Messe it-sa 2025; Partner list")["score"] == 35 + 3


def test_unknown_size_and_csv_range():
    unknown = scored(employees_min=pd.NA, employees_max=pd.NA, employees_source="unknown",
                     lookup_status="not_found", vendor_open_roles=None)
    assert unknown["score"] == 25                                            # no size points
    assert unknown["reason"] == "Software / SaaS, size unknown."
    assert unknown["flags"] == "size unknown – BDR to check | not found at vendor – CSV data only"
    ranged = scored(employees_min=51, employees_max=200, employees_source="csv")
    assert ranged["reason"] == "Software / SaaS, 51-200 staff (CSV)."


def test_same_input_same_reason():
    """CLAUDE.md: the reason is deterministic (testable, nothing invented)."""
    assert scored(vendor_funding_months_ago=3)["reason"] == scored(vendor_funding_months_ago=3)["reason"]


def test_run_ranks_kept_companies_and_breaks_ties():
    """Rank 1 = highest score; a tie goes to more recent funding, then company_id; excluded: no rank."""
    df = pd.DataFrame([
        company(company_id="acc_b"),                                          # 35
        company(company_id="acc_a"),                                          # 35, wins the tie by ID
        company(company_id="acc_f", vendor_funding_months_ago=10),            # 55
        company(company_id="acc_g", vendor_funding_months_ago=2),             # 55, more recent funding
        company(company_id="acc_x", exclude_reason="customer (domain match: X)"),
    ])
    out = score.run(df, CFG)
    assert list(out["company_id"]) == ["acc_g", "acc_f", "acc_a", "acc_b", "acc_x"]
    assert list(out["rank"][:4]) == [1, 2, 3, 4]
    assert pd.isna(out["rank"].iloc[4]) and pd.isna(out["score"].iloc[4])
