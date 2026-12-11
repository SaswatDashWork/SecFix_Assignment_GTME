"""Tests for gtm/export.py: CRM CSVs and the weekly upsert (CLAUDE.md "weekly upsert test
with snapshot 2"). Uses a temp SQLite file and made-up rows; no API call."""
import sqlite3

import pandas as pd
import pytest

from common.config import load_config
from gtm import export

CFG = load_config() | {"capacity": {"bdrs": 2, "accounts_per_day": 1, "days": 2}}   # 2 per day, 4 slots
W1, W2 = "2026-W50", "2026-W51"


def account(cid: str, rank: int | None, status: str | None, **values) -> dict:
    """One account row as contacts.run() returns it (only the columns export uses)."""
    return {"company_id": cid, "account_status": status, "rank": rank, "priority": "A", "score": 80,
            "company_name": f"{cid} GmbH", "domain": f"{cid}.de", "country_code": "DE", "city": "Köln",
            "employees_min": 85, "employees_max": 85, "industry": "Software / SaaS", "industry_group": "tech",
            "reason": "r", "signals": "", "likely_need": "ISO 27001", "flags": "", "contact_count": 1,
            "exclude_reason": None, "notes": "", "source": "Webinar", "source_rows": "2",
            "vendor_id": f"cmp_{cid}", "name_source": "vendor", "domain_source": "csv",
            "country_source": "vendor", "employees_source": "vendor", "industry_source": "vendor",
            "contacts_checked": True} | values


def contact(pid: str, cid: str, rank: int, title: str) -> dict:
    return {"company_id": cid, "person_id": pid, "contact_rank": rank, "first_name": "A", "last_name": "B",
            "title": title, "persona": "exec", "email": f"{pid}@x.de", "email_status": "verified",
            "linkedin_url": None, "phone": None, "last_verified_days_ago": 10}


def week(conn, out, name, accounts, contacts):
    """Run export for one week, the way accounts.py does."""
    before = export.load_assigned_before(conn, name)
    export.run(pd.DataFrame(accounts), pd.DataFrame(contacts), CFG, conn, name, out, before)


@pytest.fixture
def two_weeks(tmp_path):
    """Week 1, BDR edits, then week 2 with snapshot-2-style changes. Returns (conn, out dir)."""
    conn = sqlite3.connect(tmp_path / "t.sqlite")
    week(conn, tmp_path, W1,
         [account("a", 1, "assigned"), account("b", 2, "assigned"), account("c", 3, "backlog", contacts_checked=False),
          account("x", None, None, exclude_reason="customer (domain match: X)")],
         [contact("p1", "a", 1, "CEO"), contact("p2", "a", 2, "CTO"), contact("p3", "b", 1, "Head of IT")])

    # A BDR works in the CRM; a sync writes their fields back into the database.
    conn.execute("UPDATE accounts SET bdr_notes = 'called, follow up Thu', bdr_status = 'contacted' WHERE company_id = 'a'")
    conn.execute("UPDATE contacts SET bdr_notes = 'prefers email' WHERE person_id = 'p2'")
    conn.commit()

    # Week 2 (snapshot 2): a's size changed and its CEO left (p1 not picked, new CEO p4);
    # b's people call failed (not checked); c is newly assigned; a's domain comes back blank.
    week(conn, tmp_path, W2,
         [account("a", 2, "assigned", employees_min=95, employees_max=95, domain=None),
          account("b", 1, "assigned", contacts_checked=False),
          account("c", 3, "assigned"),
          account("x", None, None, exclude_reason="customer (domain match: X)")],
         [contact("p4", "a", 1, "CEO"), contact("p2", "a", 2, "CTO"), contact("p5", "c", 1, "CTO")])
    return conn, tmp_path


def rows(conn, table: str) -> pd.DataFrame:
    key = "company_id" if table == "accounts" else "person_id"
    return pd.read_sql(f"SELECT * FROM {table}", conn).set_index(key)


def test_no_duplicates(two_weeks):
    conn, out = two_weeks
    assert len(rows(conn, "accounts")) == 4 and len(rows(conn, "contacts")) == 5
    assert pd.read_csv(out / "accounts.csv")["company_id"].is_unique


def test_vendor_changes_update_but_blanks_never_erase(two_weeks):
    a = rows(two_weeks[0], "accounts").loc["a"]
    assert a["employees"] == "95"                              # changed count updated
    assert a["domain"] == "a.de"                               # blank this week: old value kept
    assert a["last_updated_week"] == W2


def test_csv_fallback_never_overwrites_a_vendor_value(tmp_path):
    """Brief: "without overwriting good data". Week 2 the vendor wasn't reached for this company
    (API down, quota, or the optional AI step off), so merge fell back to the CSV: the vendor's
    industry and size from week 1 must stay. A newer vendor value still replaces an older one."""
    conn = sqlite3.connect(tmp_path / "t.sqlite")
    week(conn, tmp_path, W1, [account("a", 1, "backlog", contacts_checked=False),
                              account("b", 2, "backlog", contacts_checked=False)], [])
    week(conn, tmp_path, W2,
         [account("a", 1, "backlog", contacts_checked=False, industry="Systemhaus", industry_source="csv",
                  employees_min=11, employees_max=50, employees_source="csv"),
          account("b", 2, "backlog", contacts_checked=False, employees_min=120, employees_max=120)], [])
    accounts = rows(conn, "accounts")
    a, b = accounts.loc["a"], accounts.loc["b"]
    assert (a["industry"], a["industry_source"]) == ("Software / SaaS", "vendor")
    assert (a["employees"], a["employees_source"]) == ("85", "vendor")
    assert b["employees"] == "120"                              # vendor → newer vendor value: updated


def test_bdr_fields_and_assignment_are_kept(two_weeks):
    a = rows(two_weeks[0], "accounts").loc["a"]
    assert (a["bdr_notes"], a["bdr_status"]) == ("called, follow up Thu", "contacted")
    assert (a["assigned_week"], a["bdr"], a["day"]) == (W1, "BDR 1", 1)       # not re-assigned in week 2
    assert rows(two_weeks[0], "contacts").loc["p2", "bdr_notes"] == "prefers email"


def test_departed_contact_inactive_new_one_added(two_weeks):
    c = rows(two_weeks[0], "contacts")
    assert c.loc["p1", "status"] == "inactive"                 # old CEO: kept, not deleted
    assert c.loc["p1", "inactive_reason"] == f"not a current contact at the vendor ({W2})"
    assert c.loc["p4", "status"] == "active"                   # new CEO added
    assert c.loc["p3", "status"] == "active"                   # b not re-checked: left as it was


def test_new_week_assigns_new_accounts_only(two_weeks):
    acc = rows(two_weeks[0], "accounts")
    assert acc.loc["c", "assigned_week"] == W2
    assert (acc.loc["c", "bdr"], acc.loc["c", "day"]) == ("BDR 1", 1)          # first new slot of week 2
    assert export.load_assigned_before(two_weeks[0], W2) == {"a", "b"}
    assert export.load_assigned_before(two_weeks[0], W1) == frozenset()


def test_excluded_go_to_excluded_csv(two_weeks):
    out = two_weeks[1]
    assert list(pd.read_csv(out / "excluded.csv")["company_id"]) == ["x"]
    assert "x" not in set(pd.read_csv(out / "accounts.csv")["company_id"])


def test_phone_column_exists_and_is_blank(two_weeks):
    """Brief: the vendor has no phone field; the column is there, empty."""
    contacts = pd.read_csv(two_weeks[1] / "contacts.csv")
    assert "phone" in contacts.columns and contacts["phone"].isna().all()


def test_rerun_same_week_changes_nothing(tmp_path):
    """Running twice in a row: same rows, no duplicates, same assignment."""
    conn = sqlite3.connect(tmp_path / "t.sqlite")
    data = ([account("a", 1, "assigned"), account("b", 2, "assigned")], [contact("p1", "a", 1, "CEO")])
    week(conn, tmp_path, W1, *data)
    first = rows(conn, "accounts")
    week(conn, tmp_path, W1, *data)
    pd.testing.assert_frame_equal(rows(conn, "accounts"), first)


def test_bdr_and_day_split():
    """3 BDRs x 25/day: round-robin over BDRs, day 1 = the best 75."""
    cfg = load_config()
    df = pd.DataFrame([account(f"c{i}", i, "assigned") for i in range(1, 80)])
    out = export.assign_bdr_and_day(df, cfg, W1, frozenset()).set_index("company_id")
    assert [out.loc[f"c{i}", "bdr"] for i in (1, 2, 3, 4)] == ["BDR 1", "BDR 2", "BDR 3", "BDR 1"]
    assert (out.loc["c75", "day"], out.loc["c76", "day"]) == (1, 2)


def test_same_week_rerun_reassigns_after_a_change(tmp_path):
    """Live drill "change capacity / rerun": within the same week the assignment is
    recomputed (only EARLIER weeks' assignments are kept). An account that drops out of
    this week loses its week stamp, and its contacts leave contacts.csv (kept in the DB)."""
    conn = sqlite3.connect(tmp_path / "t.sqlite")
    week(conn, tmp_path, W1, [account("a", 1, "assigned"), account("b", 2, "assigned"), account("c", 3, "backlog")],
         [contact("p1", "a", 1, "CEO"), contact("p2", "b", 1, "CEO")])
    # Rerun the same week after a change: b is no longer assigned, c is.
    week(conn, tmp_path, W1, [account("a", 1, "assigned"), account("b", 2, "backlog"), account("c", 3, "assigned")],
         [contact("p1", "a", 1, "CEO"), contact("p3", "c", 1, "CEO")])
    accounts = rows(conn, "accounts")
    assert accounts.loc["c", "bdr"] == "BDR 2" and accounts.loc["c", "assigned_week"] == W1
    assert pd.isna(accounts.loc["b", "assigned_week"]) and pd.isna(accounts.loc["b", "bdr"])
    assert export.load_assigned_before(conn, W2) == {"a", "c"}
    assert set(pd.read_csv(tmp_path / "contacts.csv")["person_id"]) == {"p1", "p3"}
    assert "p2" in rows(conn, "contacts").index          # never deleted
