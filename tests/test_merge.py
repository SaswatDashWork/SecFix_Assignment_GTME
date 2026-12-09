"""Tests for gtm/merge.py: vendor wins, CSV fills gaps, every value says where it came from."""
import pandas as pd
import pytest

from common.config import load_config
from gtm import merge

CFG = load_config()


def company(**values) -> pd.Series:
    """One enriched company: CSV values and vendor values that disagree, unless a test changes them."""
    row = {"company_name": "Firm GmbH", "domain": "firm.de", "domain_source": "csv", "country_code": "DE",
           "city": "Köln", "employees_min": 51, "employees_max": 200, "industry_raw": "Software",
           "industry_group": "tech", "moved_to": None, "vendor_name": "Firm Software GmbH",
           "vendor_domain": "firm.de", "vendor_country": "DE", "vendor_city": "Bonn",
           "vendor_employees": 114, "vendor_industry": "Automotive Supplier", "exclude_reason": None}
    return pd.Series(row | values)


def test_vendor_wins_and_sources_are_recorded():
    """Open question 3: the vendor wins; <field>_source says so."""
    out = merge.merge_row(company(), CFG)
    assert (out["employees_min"], out["employees_max"], out["employees_source"]) == (114, 114, "vendor")
    assert (out["industry"], out["industry_group"], out["industry_source"]) == ("Automotive Supplier", "tech_near", "vendor")
    assert (out["company_name"], out["name_source"]) == ("Firm Software GmbH", "vendor")
    assert (out["city"], out["city_source"]) == ("Bonn", "vendor")


def test_csv_fills_what_the_vendor_lacks():
    """Company not found at the vendor: every value comes from the CSV."""
    blank = {k: None for k in ["vendor_name", "vendor_domain", "vendor_country", "vendor_city",
                               "vendor_employees", "vendor_industry"]}
    out = merge.merge_row(company(**blank), CFG)
    assert (out["employees_min"], out["employees_max"], out["employees_source"]) == (51, 200, "csv")
    assert (out["industry"], out["industry_source"]) == ("Software", "csv")
    assert (out["country_code"], out["country_source"]) == ("DE", "csv")


@pytest.mark.parametrize("values, expected", [
    ({"vendor_country": None, "country_code": None, "domain": "firm.at", "vendor_domain": None}, ("AT", "tld")),
    ({"vendor_country": None, "country_code": None, "domain": "firm.com", "vendor_domain": None}, ("unknown", "unknown")),
    ({"vendor_country": "CH", "country_code": "DE"}, ("CH", "vendor")),
])
def test_country_order(values, expected):
    """Traps: blank country → vendor, else the domain ending, else "unknown" (kept, flagged)."""
    out = merge.merge_row(company(**values), CFG)
    assert (out["country_code"], out["country_source"]) == expected


def test_moved_domain_becomes_the_domain():
    out = merge.merge_row(company(moved_to="firm-new.de", vendor_domain="firm-new.de"), CFG)
    assert (out["domain"], out["domain_source"]) == ("firm-new.de", "vendor (moved)")


def test_unmapped_vendor_label_falls_back_to_csv():
    """A vendor label config.yaml doesn't know doesn't override a CSV label it does know."""
    out = merge.merge_row(company(vendor_industry="Telecommunications"), CFG)
    assert (out["industry"], out["industry_group"], out["industry_source"]) == ("Software", "tech", "csv")


def test_nothing_mapped_keeps_the_label_as_unknown():
    out = merge.merge_row(company(vendor_industry="Telecommunications", industry_raw="", industry_group="unknown"), CFG)
    assert (out["industry"], out["industry_group"], out["industry_source"]) == ("Telecommunications", "unknown", "vendor")


def test_run_keeps_csv_copies():
    """Rule (CLAUDE.md §5): never delete data silently; the CSV value survives in <field>_csv."""
    out = merge.run(pd.DataFrame([company()]), CFG)
    row = out.iloc[0]
    assert (row["employees_min"], row["employees_min_csv"]) == (114, 51)
    assert (row["company_name"], row["company_name_csv"]) == ("Firm Software GmbH", "Firm GmbH")


@pytest.mark.parametrize("source", ["derived+vendor_verified", "ai+vendor_verified"])
def test_guessed_domain_keeps_its_source(source):
    """A guessed domain the vendor confirmed stays labelled as guessed (score flags it; README trust)."""
    out = merge.merge_row(company(domain_source=source), CFG)
    assert (out["domain"], out["domain_source"]) == ("firm.de", source)
