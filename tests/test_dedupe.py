"""Tests for gtm/dedupe.py: one row per company, nothing lost."""
import pandas as pd
import pytest

from common.config import PROJECT_ROOT, load_config
from gtm import clean, dedupe

CFG = load_config()


def raw_rows(*rows: tuple) -> pd.DataFrame:
    """Build a tiny raw CSV table: (name, website, country, city, employees, industry, notes)."""
    columns = ["Company Name", "Website", "Country", "City", "Employees", "Industry", "Notes"]
    df = pd.DataFrame(rows, columns=columns)
    df["Source"] = "Webinar"
    return clean.run(df, CFG)


@pytest.fixture(scope="module")
def companies():
    """The real kit file, cleaned and deduped once."""
    raw = clean.read_companies(PROJECT_ROOT / "data" / "companies.csv")
    return dedupe.run(clean.run(raw, CFG), CFG)


def test_brandtwerk_five_rows_become_three_companies(companies):
    """Trap (CLAUDE.md): Brandtwerk 5 rows -> 3 companies, keyed by domain."""
    brandtwerk = companies[companies["name_key"].str.startswith("brandtwerk")]
    assert sorted(brandtwerk["domain"]) == ["brandtwerk-software.de", "brandtwerk.de", "brandtwerkdigital.io"]
    assert brandtwerk["row_count"].sum() == 5


def test_one_row_per_domain_and_unique_ids(companies):
    """No domain appears twice after dedupe; every company has its own ID."""
    with_domain = companies[companies["domain"].notna()]
    assert with_domain["domain"].is_unique
    assert companies["company_id"].is_unique


def test_every_csv_row_is_kept_in_source_rows(companies):
    """Rule (CLAUDE.md §5): never delete data silently; all 2,978 CSV lines are traceable."""
    lines = [int(r) for rows in companies["source_rows"] for r in rows.split(",")]
    assert sorted(lines) == list(range(2, 2980))


def test_merge_keeps_best_values_and_all_notes():
    """Duplicates disagree: blanks are filled, an exact count beats a range, notes are joined."""
    df = raw_rows(
        ("Autoline GmbH", "autoline.de", "DE", "", "51-200", "", "wrong contact"),
        ("Autoline GmbH", "www.autoline.de", "DE", "Köln", "114", "SaaS", "already has ISO?"),
    )
    out = dedupe.run(df, CFG)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["city"] == "Köln"
    assert (row["employees_min"], row["employees_max"]) == (114, 114)
    assert row["industry_raw"] == "SaaS" and row["industry_group"] == "tech"
    assert row["notes"] == "already has ISO?; wrong contact"
    assert row["employees_raw"] == "114 | 51-200"
    assert row["source_rows"] == "2,3"


def test_twin_row_gives_its_domain():
    """Domain recovery 2a: a LinkedIn-only row takes the domain of its name+city twin."""
    df = raw_rows(
        ("Holzware Analytics GmbH", "https://www.linkedin.com/company/holzwareanalytics/", "DE", "Köln", "", "", ""),
        ("Holzware Analytics", "holzware.de", "DE", "Köln", "40", "", ""),
    )
    out = dedupe.run(df, CFG)
    assert len(out) == 1
    assert out.iloc[0]["domain"] == "holzware.de"
    assert out.iloc[0]["linkedin_slug"] == "holzwareanalytics"


def test_ambiguous_twin_is_not_filled():
    """Same name + city but two domains: we can't tell which, so no domain is copied."""
    df = raw_rows(
        ("Alpenpoint GmbH", "alpenpoint.de", "DE", "Nürnberg", "", "", ""),
        ("Alpenpoint GmbH", "alpenpoint.io", "DE", "Nürnberg", "", "", ""),
        ("Alpenpoint GmbH", "", "DE", "Nürnberg", "", "", ""),
    )
    out = dedupe.run(df, CFG)
    assert len(out) == 3
    assert out["domain"].isna().sum() == 1


def test_never_merge_on_name_alone():
    """Trap (CLAUDE.md): no domain and no city -> rows stay separate, even with the same name."""
    df = raw_rows(
        ("HofPath", "", "AT", "", "", "", ""),
        ("HofPath", "", "AT", "", "", "", ""),
    )
    assert len(dedupe.run(df, CFG)) == 2


def test_company_id_is_stable():
    """The same company gets the same ID on every run (needed for the weekly upsert)."""
    assert dedupe.company_id("domain:brandtwerk.de") == dedupe.company_id("domain:brandtwerk.de")
    assert dedupe.company_id("domain:brandtwerk.de") != dedupe.company_id("domain:brandtwerk-software.de")


def test_same_vendor_company_is_merged_after_enrich():
    """Trap: a recovered or moved domain can land on another row's domain (Klarline GmbH ×2).
    The row that kept its own CSV domain survives; the other folds in and is excluded with a reason."""
    from common import columns as C
    base = {C.EXCLUDE_REASON: None, C.EXCLUDE_STAGE: None, C.VENDOR_ID: "cmp_02267", C.MOVED_TO: None,
            C.DOMAIN: "klarline.ch", C.SOURCE: "", C.WEBSITE_RAW: "", C.COUNTRY_RAW: "", C.EMPLOYEES_RAW: ""}
    df = pd.DataFrame([
        base | {C.COMPANY_ID: "acc_guessed", C.DOMAIN_SOURCE: "derived+vendor_verified", C.NOTES: "call back Q1",
                C.ALL_NAME_KEYS: "klarline", C.SOURCE_ROWS: "1575", C.ROW_COUNT: 1},
        base | {C.COMPANY_ID: "acc_csv", C.DOMAIN_SOURCE: "csv", C.NOTES: "hot lead (old)",
                C.ALL_NAME_KEYS: "klarline|klarline schweiz", C.SOURCE_ROWS: "1856", C.ROW_COUNT: 1},
        base | {C.COMPANY_ID: "acc_other", C.VENDOR_ID: "cmp_1", C.DOMAIN_SOURCE: "csv", C.NOTES: None,
                C.ALL_NAME_KEYS: "other", C.SOURCE_ROWS: "7", C.ROW_COUNT: 1},
    ])
    out = dedupe.run(df, CFG, stage="vendor").set_index(C.COMPANY_ID)
    kept = out.loc["acc_csv"]
    assert pd.isna(kept[C.EXCLUDE_REASON])
    assert (kept[C.NOTES], kept[C.SOURCE_ROWS], kept[C.ROW_COUNT]) == ("hot lead (old); call back Q1", "1575,1856", 2)
    assert kept[C.ALL_NAME_KEYS] == "klarline|klarline schweiz"
    assert out.loc["acc_guessed", C.EXCLUDE_REASON] == "duplicate of acc_csv (same vendor company)"
    assert pd.isna(out.loc["acc_other", C.EXCLUDE_REASON])
