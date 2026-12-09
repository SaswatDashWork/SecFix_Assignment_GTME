"""Tests for gtm/clean.py: one test per cleaning rule and per trap in companies.csv."""
import pytest

from common.config import PROJECT_ROOT, load_config
from gtm import clean
from gtm.clean import (clean_domain, country_from_tld, industry_group, name_key, normalize_country,
                       parse_employees, parse_linkedin_slug, read_companies)

CFG = load_config()


# One case per kind of mess found in the Website column.
@pytest.mark.parametrize("raw, expected", [
    ("elbline.de", "elbline.de"),
    ("WWW.X.DE", "x.de"),
    ("www.kraftnet.de", "kraftnet.de"),
    ("http://suedbase.cloud", "suedbase.cloud"),
    ("https://www.tektoworks.cloud/", "tektoworks.cloud"),
    ("https://www.movilabsmedia.de/en/home", "movilabsmedia.de"),
    ("info@elbline.de", "elbline.de"),
    ("prismaworks,de", "prismaworks.de"),
    ("netflow,co,uk", "netflow.co.uk"),
])
def test_clean_domain(raw, expected):
    assert clean_domain(raw) == expected


@pytest.mark.parametrize("raw", [
    "", None, "https://www.linkedin.com/company/varinova/", "nodot", "two words.de",
])
def test_clean_domain_without_a_usable_domain_gives_none(raw):
    assert clean_domain(raw) is None


@pytest.mark.parametrize("domain, expected", [
    ("a.de", "DE"), ("a.at", "AT"), ("a.ch", "CH"), ("a.com", None), (None, None),
])
def test_country_from_tld(domain, expected):
    assert country_from_tld(domain) == expected


@pytest.mark.parametrize("raw, expected", [
    ("https://www.linkedin.com/company/holzwareanalytics/", "holzwareanalytics"),
    ("linkedin.com/company/Blauworks", "blauworks"),
    ("firm.de", None), ("", None), (None, None),
])
def test_parse_linkedin_slug(raw, expected):
    """LinkedIn URLs keep their slug for domain recovery; normal websites give None."""
    assert parse_linkedin_slug(raw) == expected


# All 25 spellings found in data/companies.csv, with the code we expect.
@pytest.mark.parametrize("raw, expected", [
    ("Germany", "DE"), ("Germany ", "DE"), ("germany", "DE"),
    ("GER", "DE"), ("DE", "DE"), ("Deutschland", "DE"),
    ("Austria", "AT"), ("austria", "AT"), ("Österreich", "AT"), ("AT", "AT"),
    ("Switzerland", "CH"), ("Schweiz", "CH"), ("Suisse", "CH"), ("CH", "CH"),
    ("NL", "NL"), ("Netherlands", "NL"),
    ("France", "FR"), ("FR", "FR"),
    ("UK", "GB"), ("United Kingdom", "GB"),
    ("PL", "PL"), ("Poland", "PL"),
    ("US", "US"), ("USA", "US"), ("United States", "US"),
])
def test_normalize_country_known_spellings(raw, expected):
    assert normalize_country(raw, CFG["countries"]) == expected


@pytest.mark.parametrize("raw", ["", "   ", None, "Narnia"])
def test_normalize_country_blank_or_unknown_gives_none(raw):
    assert normalize_country(raw, CFG["countries"]) is None


# Every shape found in the Employees column.
@pytest.mark.parametrize("raw, expected", [
    ("114", (114, 114)),
    ("51-200", (51, 200)),
    ("1001-5000", (1001, 5000)),
    ("ca. 80", (80, 80)),
    ("45 Mitarbeiter", (45, 45)),
    ("45 employees", (45, 45)),
    ("-", (None, None)),
    ("unknown", (None, None)),
    ("n/a", (None, None)),
    ("", (None, None)),
    (None, (None, None)),
])
def test_parse_employees(raw, expected):
    assert parse_employees(raw) == expected


def test_parse_employees_warns_on_a_new_format(caplog):
    assert parse_employees("about a hundred") == (None, None)
    assert "about a hundred" in caplog.text


@pytest.mark.parametrize("raw, expected", [
    ("BrandtWerk UG (haftungsbeschränkt) ", "brandtwerk"),
    ("BRANDTWERK UG (HAFTUNGSBESCHRÄNKT)", "brandtwerk"),
    ("Brandtwerk Software GmbH", "brandtwerk software"),
    ("Verocore GmbH & Co. KG", "verocore"),
    ("Südflow Gmbh", "suedflow"),
    ("Foo, Inc.", "foo"),
    ("HofPath", "hofpath"),
    ("Visa", "visa"),             # ends in "sa", but it is not a separate word
    ("AG Data GmbH", "ag data"),  # a legal form is only removed at the end
    ("", ""),
    (None, ""),
])
def test_name_key(raw, expected):
    assert name_key(raw, CFG["legal_forms"]) == expected


@pytest.mark.parametrize("raw, expected", [
    ("Softwareentwicklung", "tech"),
    ("software", "tech"),             # matching ignores case
    ("Maschinenbau", "tech_near"),
    ("Krankenhaus", "not_fit"),
    ("", "unknown"),
    (None, "unknown"),
    ("Space Mining", "unknown"),
])
def test_industry_group(raw, expected):
    assert industry_group(raw, CFG["industry_groups"]) == expected


@pytest.fixture(scope="module")
def cleaned():
    """The real kit file, cleaned once and shared by the tests below."""
    return clean.run(read_companies(PROJECT_ROOT / "data" / "companies.csv"), CFG)


def test_run_keeps_every_row(cleaned):
    """Clean never drops or merges rows (that is dedupe's job)."""
    assert len(cleaned) == 2978
    assert cleaned["source_row"].iloc[0] == 2      # line 1 of the file is the header
    assert cleaned["source_row"].is_unique


def test_brandtwerk_rows_give_three_domains(cleaned):
    rows = cleaned[cleaned["name_key"].str.startswith("brandtwerk")]
    assert len(rows) == 5
    assert set(rows["domain"]) == {"brandtwerk-software.de", "brandtwerk.de", "brandtwerkdigital.io"}


def test_every_linkedin_row_gets_a_slug_and_no_domain(cleaned):
    """All 116 LinkedIn website values (checked with grep) give a slug and never a domain."""
    linkedin = cleaned[cleaned["website_raw"].str.contains("linkedin", case=False)]
    assert len(linkedin) == 116
    assert linkedin["linkedin_slug"].notna().all()
    assert linkedin["domain"].isna().all()
