"""Tests for gtm/contacts.py: title → persona, contact choice, and filling this week's slots.
The vendor is faked; no real API call is made."""
import pandas as pd
import pytest

from common import api_client
from common.config import load_config
from gtm import contacts

CFG = load_config()
RULES = CFG["title_rules"]


@pytest.mark.parametrize("title, expected", [
    ("IT-Leiterin (m/w/d)", "it leiter"),
    ("Geschäftsführerin", "geschaeftsfuehrer"),
    ("Co-Founder & CEO", "co founder ceo"),
    ("Quality & Compliance Manager (w/m/d)", "quality compliance manager"),
    ("Informationssicherheitsbeauftragte", "informationssicherheitsbeauftragter"),
])
def test_normalize_title(title, expected):
    assert contacts.normalize_title(title) == expected


@pytest.mark.parametrize("title, persona", [
    # Traps from CLAUDE.md: exclusions win, security before it, whole words only.
    ("Assistant to the CEO", "excluded"),
    ("Working Student IT", "excluded"),
    ("Praktikant Marketing", "excluded"),
    ("IT Security Manager (m/w/d)", "security"),
    ("Sales Director", "excluded"),
    ("Director of Operations", "unmapped"),              # "director" contains "cto" but isn't a CTO
    # personas.md titles in German and English
    ("CEO", "exec"), ("Geschäftsführerin", "exec"), ("Managing Director", "exec"),
    ("Co-Founder & CEO", "exec"), ("Gründer", "exec"), ("Inhaber", "exec"),
    ("CTO", "tech"), ("Technischer Leiter", "tech"),
    ("Head of IT", "it"), ("IT-Leiter", "it"), ("Leiter IT", "it"), ("Teamlead IT", "it"),
    ("CISO", "security"), ("Informationssicherheitsbeauftragter", "security"),
    ("Qualitätsmanager", "quality"), ("Quality & Compliance Manager", "quality"),
    # Real roles that are not personas (ASSUMPTION, README)
    ("CFO", "not_persona"), ("Datenschutzbeauftragter", "not_persona"),
    ("Security Engineer", "not_persona"), ("Software Engineer", "not_persona"),
    ("Product Manager", "not_persona"), ("Head of Operations", "not_persona"),
    ("Chief Happiness Officer", "unmapped"),
])
def test_map_title(title, persona):
    assert contacts.map_title(title, RULES) == persona


def person(pid: str, title: str, **values) -> dict:
    """A vendor person in the real shape (checked on cmp_09001), usable unless a test changes it."""
    return {"id": pid, "first_name": "A", "last_name": "B", "title": title, "email": f"{pid}@x.de",
            "email_status": "verified", "linkedin_url": None, "still_at_company": True,
            "last_verified_days_ago": 30} | values


def test_usable_drops_left_invalid_unreachable_and_non_personas():
    from collections import Counter
    people = [person("p1", "CEO"), person("p2", "CTO", still_at_company=False),
              person("p3", "Head of IT", email_status="invalid"),
              person("p4", "CTO", email=None, linkedin_url=None),
              person("p5", "Assistant to the CEO"), person("p6", "Chief Happiness Officer")]
    unmapped = Counter()
    assert [p["id"] for p in contacts.usable_contacts(people, CFG, unmapped)] == ["p1"]
    assert unmapped == {"Chief Happiness Officer": 1}


def test_pick_order_small_company():
    """personas.md, up to ~100: CEO → CTO → Head of IT; then verified email, then most recent."""
    usable = [dict(person("it", "Head of IT"), persona="it"),
              dict(person("cto", "CTO"), persona="tech"),
              dict(person("ceo_old", "CEO", last_verified_days_ago=300), persona="exec"),
              dict(person("ceo_catch", "CEO", email_status="catch_all", last_verified_days_ago=1), persona="exec"),
              dict(person("ceo_new", "CEO", last_verified_days_ago=5), persona="exec")]
    assert [p["id"] for p in contacts.pick_contacts(usable, 85, CFG)] == ["ceo_new", "ceo_old", "ceo_catch"]


def test_pick_order_large_company_skips_personas_not_listed():
    """personas.md, larger: CISO → Head of IT → CTO → Quality; a CEO isn't on that list."""
    usable = [dict(person("ceo", "CEO"), persona="exec"), dict(person("q", "Qualitätsmanager"), persona="quality"),
              dict(person("cto", "CTO"), persona="tech"), dict(person("ciso", "CISO"), persona="security")]
    assert [p["id"] for p in contacts.pick_contacts(usable, 250, CFG)] == ["ciso", "cto", "q"]


@pytest.fixture
def vendor(monkeypatch):
    """Fake people endpoint: vendor["pages"][vendor_id] = list of pages (lists of people)."""
    state = {"pages": {}, "calls": []}

    def fake_fetch(client, path, params, stage):
        vendor_id, page = path.split("/")[3], params["page"]
        state["calls"].append((vendor_id, page))
        pages = state["pages"].get(vendor_id)
        if pages is None:
            return (None, None)                                        # API problem
        return 200, {"data": pages[page - 1], "page": page, "total_pages": len(pages),
                     "next_page": page + 1 if page < len(pages) else None}

    monkeypatch.setattr(api_client, "fetch_json", fake_fetch)
    return state


def test_reads_past_page_one_until_enough_matches(vendor):
    """Real data: Brandtwerk's CEO, CTO and Head of IT are all on page 2."""
    vendor["pages"]["cmp_1"] = [[person("s", "Working Student IT"), person("e", "Software Engineer")],
                                [person("ceo", "CEO"), person("cto", "CTO"), person("it", "Head of IT")],
                                [person("x", "CEO")]]
    chosen = contacts.fetch_contacts({}, "cmp_1", 85, CFG, __import__("collections").Counter())
    assert [p["id"] for p in chosen] == ["ceo", "cto", "it"]
    assert vendor["calls"] == [("cmp_1", 1), ("cmp_1", 2)]             # page 3 never fetched


def ranked(n: int) -> pd.DataFrame:
    return pd.DataFrame({"company_id": [f"acc_{i}" for i in range(1, n + 1)],
                         "vendor_id": [f"cmp_{i}" for i in range(1, n + 1)],
                         "rank": pd.array(range(1, n + 1), dtype="Int64"),
                         "employees_max": 50, "exclude_reason": None})


def test_no_contact_account_is_replaced_by_the_next(vendor):
    """CLAUDE.md step 9: no usable contact → flagged; the next account fills the slot."""
    cfg = CFG | {"capacity": {"bdrs": 1, "accounts_per_day": 2, "days": 1}}       # 2 slots
    vendor["pages"] = {"cmp_1": [[person("a", "CEO")]], "cmp_2": [[person("b", "Sales Manager")]],
                       "cmp_3": [[person("c", "CTO")]], "cmp_4": [[person("d", "CEO")]]}
    accounts, people = contacts.run(ranked(4), cfg, {})
    assert list(accounts["account_status"]) == ["assigned", "no_contact", "assigned", "backlog"]
    assert list(people["person_id"]) == ["a", "c"]
    assert people["phone"].isna().all()                                 # brief: vendor has no phone field
    assert ("cmp_4", 1) not in vendor["calls"]                          # slots full: no more calls


def test_api_failure_leaves_account_in_backlog(vendor):
    """One bad company never stops the run; it is retried next run."""
    vendor["pages"] = {"cmp_2": [[person("b", "CEO")]]}                 # cmp_1: API problem
    accounts, _ = contacts.run(ranked(2), CFG, {})
    assert list(accounts["account_status"]) == ["backlog", "assigned"]
