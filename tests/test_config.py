"""Tests for common/config.py and the country / industry maps in config.yaml."""
import pytest

from common.config import load_config
from gtm.clean import industry_group, normalize_label

CFG = load_config()


def test_load_config_has_the_sections_the_pipeline_needs():
    for section in ["countries", "dach", "legal_forms", "industry_groups"]:
        assert section in CFG, f"config.yaml is missing '{section}'"
    assert CFG["dach"] == ["DE", "AT", "CH"]
    assert CFG["countries"]["österreich"] == "AT"   # umlauts survive the UTF-8 read


@pytest.mark.parametrize("spelling, code", [
    ("niederlande", "NL"), ("vereinigte staaten", "US"), ("vereinigtes königreich", "GB"),
    ("oesterreich", "AT"), ("republik österreich", "AT"), ("swiss confederation", "CH"),
    ("che", "CH"), ("deu", "DE"), ("polen", "PL"), ("frankreich", "FR"), ("japan", "JP"),
    ("ger", "DE"), ("uk", "GB"), ("suisse", "CH"), ("svizzera", "CH"), ("holland", "NL"),
])
def test_countries_in_english_german_and_aliases(spelling, code):
    """Future lists: any official English or German name, ISO code, or common alias."""
    assert CFG["countries"][spelling] == code


def test_every_iso_country_is_there():
    """reference/countries.yaml covers all 249 ISO 3166-1 countries (alpha-2 codes)."""
    codes = set(CFG["countries"].values())
    assert len(codes) == 249
    assert all(len(code) == 2 and code.isupper() for code in codes)


# Every label the vendor returned in the full run (9 Dec, from the cache).
VENDOR_LABELS = {
    "Software / SaaS": "tech", "IT Services & Consulting": "tech", "Fintech": "tech",
    "Cybersecurity": "tech", "Machinery & Manufacturing": "tech_near",
    "Automotive Supplier": "tech_near", "Medical Devices": "tech_near",
    "Electronics & Semiconductors": "tech_near", "Retail & E-commerce": "not_fit",
    "Marketing & Advertising": "not_fit", "Healthcare Provider": "not_fit",
    "Construction": "not_fit", "Management Consulting": "not_fit", "Logistics": "not_fit",
    "Banking & Insurance": "not_fit", "Education": "not_fit",
}


@pytest.mark.parametrize("label, group", VENDOR_LABELS.items())
def test_every_vendor_label_is_mapped(label, group):
    assert industry_group(label, CFG["industry_groups"]) == group


def test_no_label_is_in_two_groups():
    """After normalizing, each label belongs to exactly one group (else the first group would silently win)."""
    seen = {}
    for group, labels in CFG["industry_groups"].items():
        for label in labels:
            key = normalize_label(label)
            assert key not in seen or seen[key] == group, f"{label!r} is in {seen.get(key)} and {group}"
            seen[key] = group


@pytest.mark.parametrize("a, b", [
    ("IT Services & Consulting", "IT Services and Consulting"),
    ("IT-Dienstleistungen", "it dienstleistungen"),
    ("Maschinen- und Anlagenbau", "Maschinen Anlagenbau"),
    ("Öffentliche Verwaltung", "Oeffentliche Verwaltung"),
    ("Software / SaaS", "software saas"),
])
def test_normalize_label_ignores_small_differences(a, b):
    assert normalize_label(a) == normalize_label(b)


@pytest.mark.parametrize("label, group", [
    ("Computer and Network Security", "tech"),            # config has "Computer & Network Security"
    ("IT Services and IT Consulting", "tech"),
    ("Motor Vehicle Parts Manufacturing", "tech_near"),
    ("Kfz-Zulieferer", "tech_near"),
    ("Hospitals and Health Care", "not_fit"),
    ("Telecommunications", "unknown"),                    # unclear on purpose: vendor decides
])
def test_future_list_labels(label, group):
    assert industry_group(label, CFG["industry_groups"]) == group
