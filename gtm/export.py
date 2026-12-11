"""Step 9, export: save this week's result into the history and write the CSVs.

1. Give this week's NEW accounts a BDR and a day (day 1 = the best 75, round-robin over BDRs).
2. Upsert accounts and contacts into SQLite (output/gtm.sqlite): no duplicates,
   a blank never erases good data, BDR-edited fields are never touched.
3. Contacts that were active but are no longer picked at a company whose people
   were re-read this run become "inactive" (never deleted).
4. Write output/accounts.csv, output/contacts.csv, output/excluded.csv from the
   database, so the files always show the full history, CRM-ready.

Pipeline:  contacts → THIS (export)

Input: the account table from contacts.run() and its contact table.
Output: the three CSVs + the accounts / contacts tables in SQLite.

Rules implemented:
    Brief: one row per company, CRM-ready (clean column names, stable company ID);
        next week's file adds and updates without duplicates and without
        overwriting good data; outputs committed to the repo.
    CLAUDE.md: departed contacts inactive (not deleted), new ones added, BDR-edited
        fields kept; phone column empty (vendor has none).
    ASSUMPTION: BDR-owned fields are bdr_status and bdr_notes (accounts) and
        bdr_notes (contacts); a CRM sync would write them back into SQLite.

LIVE CHANGES:
    Export columns / CRM names → ACCOUNT_COLUMNS / CONTACT_COLUMNS.
    Fields BDRs own            → BDR_FIELDS.
    How BDRs and days are split → assign_bdr_and_day().
"""
import logging
from pathlib import Path

import pandas as pd

from common import columns as C
from common import db

log = logging.getLogger(__name__)

# CRM column name → where its value comes from (a column of the account table).
# Order = column order in accounts.csv.
ACCOUNT_COLUMNS = {
    "company_id": C.COMPANY_ID, "status": C.ACCOUNT_STATUS, "assigned_week": "assigned_week",
    "bdr": "bdr", "day": "day", "rank": C.RANK, "priority": C.PRIORITY, "score": C.SCORE,
    "company_name": C.COMPANY_NAME, "domain": C.DOMAIN, "country": C.COUNTRY_CODE, "city": C.CITY,
    "employees": "employees", "industry": C.INDUSTRY, "icp_group": C.INDUSTRY_GROUP,
    "reason": C.REASON, "signals": C.SIGNALS, "likely_need": C.LIKELY_NEED, "flags": C.FLAGS,
    "contact_count": C.CONTACT_COUNT, "exclude_reason": C.EXCLUDE_REASON,
    "csv_notes": C.NOTES, "lead_sources": C.SOURCE, "csv_rows": C.SOURCE_ROWS,
    "vendor_id": C.VENDOR_ID, "name_source": C.NAME_SOURCE, "domain_source": C.DOMAIN_SOURCE,
    "country_source": C.COUNTRY_SOURCE, "employees_source": C.EMPLOYEES_SOURCE,
    "industry_source": C.INDUSTRY_SOURCE, "last_updated_week": "last_updated_week",
    # Optional AI layer (--ai); blank without it.
    "domain_confidence": C.DOMAIN_CONFIDENCE, "industry_confidence": C.INDUSTRY_CONFIDENCE,
    "talking_points": C.TALKING_POINTS, "web_findings": C.WEB_FINDINGS, "web_checked_at": C.WEB_CHECKED_AT,
}
CONTACT_COLUMNS = [C.PERSON_ID, C.COMPANY_ID, "status", "inactive_reason", C.CONTACT_RANK,
                   C.FIRST_NAME, C.LAST_NAME, C.TITLE, C.PERSONA, C.EMAIL, C.EMAIL_STATUS,
                   C.LINKEDIN_URL, C.PHONE, C.LAST_VERIFIED_DAYS, "last_updated_week"]

# Fields only BDRs write (in the CRM); the pipeline creates them blank and never updates them.
BDR_FIELDS = {"accounts": ["bdr_status", "bdr_notes"], "contacts": ["bdr_notes"]}
# Fields that describe THIS run: always replaced, even by a blank (e.g. rank of a now-excluded company).
ACCOUNT_STATE = ["status", "rank", "priority", "score", "reason", "signals", "likely_need",
                 "flags", "contact_count", "exclude_reason", "last_updated_week"]
CONTACT_STATE = ["status", "inactive_reason", C.CONTACT_RANK, "last_updated_week"]
# Value → its source column: a stored vendor value is never replaced by a CSV fallback (the vendor
# wasn't reached this week: API down, quota, or the optional AI step off). See db.upsert_rows().
GUARDED = {"company_name": "name_source", "domain": "domain_source", "country": "country_source",
           "employees": "employees_source", "industry": "industry_source", "icp_group": "industry_source"}
# Set the first time and never changed (a BDR keeps their account).
KEEP_FIRST = ["assigned_week", "bdr", "day"]
# Number columns written as whole numbers in the CSVs (blanks would otherwise turn them into 1.0, 2.0).
WHOLE_NUMBERS = ["day", "rank", "score", "contact_count", C.CONTACT_RANK, C.LAST_VERIFIED_DAYS]


def describe_employees(low: object, high: object) -> str | None:
    """Employees as one CRM cell.

    Example: (114, 114) -> "114" ; (51, 200) -> "51-200" ; (None, None) -> None
    Called by: account_rows().
    """
    if pd.isna(low):
        return None
    return f"{low}" if low == high else f"{low}-{high}"


def assign_bdr_and_day(df: pd.DataFrame, cfg: dict, week: str,
                       assigned_before: frozenset[str]) -> pd.DataFrame:
    """Give this week's new accounts a week, a BDR and a day, best rank first.

    Args:
        df: accounts after contacts.run().
        cfg: config (`capacity`).
        week: ISO week label, e.g. "2026-W50".
        assigned_before: company_ids assigned in earlier weeks (keep their BDR/day).
    Returns:
        df with assigned_week, bdr, day (blank for everyone else).
    Example (3 BDRs, 25/day): new ranks 1, 2, 3, 4 -> (BDR 1, day 1), (BDR 2, day 1),
        (BDR 3, day 1), (BDR 1, day 1); the 76th new account -> day 2.
    Called by: run().
    """
    df = df.copy()
    for column in ("assigned_week", "bdr", "day"):
        df[column] = None
    new = df[(df[C.ACCOUNT_STATUS] == "assigned") & ~df[C.COMPANY_ID].isin(assigned_before)].sort_values(C.RANK)
    bdrs, per_day = cfg["capacity"]["bdrs"], cfg["capacity"]["accounts_per_day"]
    for slot, index in enumerate(new.index):
        df.at[index, "assigned_week"] = week
        df.at[index, "bdr"] = f"BDR {slot % bdrs + 1}"           # 1, 2, 3, 1, 2, 3, ...
        df.at[index, "day"] = slot // (bdrs * per_day) + 1        # 75 accounts per day across 3 BDRs
    return df


def to_python(value: object) -> object:
    """Make a value storable in SQLite: pandas blanks → None, numpy numbers → plain Python.

    Example: to_python(pd.NA) -> None ; to_python(numpy.int64(5)) -> 5
    Called by: account_rows(), contact_rows().
    """
    if not isinstance(value, (list, dict)) and pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value     # numpy types have .item()


def account_rows(df: pd.DataFrame, week: str) -> list[dict]:
    """Turn the account table into CRM rows (one dict per company).

    Example: -> {"company_id": "acc_…", "status": "assigned", "employees": "85", ...}
    Edge cases: excluded companies get status "excluded".
    Called by: run().
    """
    df = df.copy()
    df["employees"] = [describe_employees(lo, hi) for lo, hi in zip(df[C.EMPLOYEES_MIN], df[C.EMPLOYEES_MAX])]
    df[C.ACCOUNT_STATUS] = df[C.ACCOUNT_STATUS].where(df[C.EXCLUDE_REASON].isna(), "excluded")
    df["last_updated_week"] = week
    # row.get: AI columns exist only after an --ai run; missing → blank.
    return [{crm: to_python(row.get(source)) for crm, source in ACCOUNT_COLUMNS.items()}
            for _, row in df.iterrows()]


def contact_rows(contacts: pd.DataFrame, week: str) -> list[dict]:
    """Turn this run's chosen contacts into active contact rows.

    Called by: run().
    """
    contacts = contacts.assign(status="active", inactive_reason=None, last_updated_week=week)
    return [{c: to_python(row[c]) for c in CONTACT_COLUMNS} for _, row in contacts.iterrows()]


def mark_inactive(conn: object, checked_ids: list[str], active_ids: list[str], week: str) -> int:
    """Set contacts inactive who were active but are no longer picked at a re-checked company.

    Args:
        conn: open connection.
        checked_ids: company_ids whose people were read this run.
        active_ids: person_ids picked this run.
        week: ISO week label.
    Returns:
        How many contacts became inactive.
    Example: week 2, the old CEO left (still_at_company false) and isn't picked
        -> status "inactive", inactive_reason "not a current contact at the vendor (2026-W51)"
    Edge cases: companies NOT re-checked (API problem) keep their contacts as they were.
    Called by: run().
    """
    # A temp table holds the two id lists, so the SQL stays short whatever their size.
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS checked (id PRIMARY KEY)")
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS picked (id PRIMARY KEY)")
    conn.execute("DELETE FROM checked")
    conn.execute("DELETE FROM picked")
    conn.executemany("INSERT OR IGNORE INTO checked VALUES (?)", [(i,) for i in checked_ids])
    conn.executemany("INSERT OR IGNORE INTO picked VALUES (?)", [(i,) for i in active_ids])
    cursor = conn.execute(
        """UPDATE contacts SET status = 'inactive', contact_rank = NULL, last_updated_week = ?,
               inactive_reason = 'not a current contact at the vendor (' || ? || ')'
           WHERE status = 'active'
             AND company_id IN (SELECT id FROM checked)
             AND person_id NOT IN (SELECT id FROM picked)""", (week, week))
    conn.commit()
    return cursor.rowcount


def load_assigned_before(conn: object, week: str) -> frozenset[str]:
    """company_ids assigned in an EARLIER week (this week's own assignments don't count,
    so rerunning the same week gives the same list).

    Example: week 2 -> the 300 company_ids assigned in week 1
    Called by: gtm/accounts.py, before contacts.run().
    """
    if not db.table_exists(conn, "accounts"):
        return frozenset()
    rows = conn.execute("SELECT company_id FROM accounts WHERE assigned_week IS NOT NULL AND assigned_week < ?",
                        (week,)).fetchall()
    return frozenset(r[0] for r in rows)


def write_csvs(conn: object, output_dir: Path) -> None:
    """Write accounts.csv, contacts.csv, excluded.csv from the database (full history).

    accounts.csv: every non-excluded company; this week's list first (by day, BDR, rank).
    contacts.csv: every contact of an assigned account (this or an earlier week), in the BDRs' work order (day, BDR, account rank,
        contact rank); inactive ones last, so the CRM still receives their status.
    excluded.csv: excluded companies with their reason.
    Called by: run().
    """
    accounts = pd.read_sql("SELECT * FROM accounts", conn)
    contacts = pd.read_sql("SELECT * FROM contacts", conn)
    # merge = SQL-style join: add each contact's company name, BDR, day and rank.
    # how="inner" + assigned_week: only contacts of accounts a BDR works on (this or an
    # earlier week). Contacts of accounts that left the list stay in the database.
    assigned = accounts[accounts["assigned_week"].notna()]
    contacts = contacts.merge(assigned[["company_id", "company_name", "bdr", "day", "rank"]],
                              on="company_id", how="inner")
    for table in (accounts, contacts):
        for column in WHOLE_NUMBERS:
            if column in table:
                table[column] = table[column].astype("Int64")     # whole numbers that allow blanks

    kept = accounts[accounts["status"] != "excluded"].sort_values(
        ["assigned_week", "day", "bdr", "rank"], ascending=[False, True, True, True], na_position="last")
    kept.to_csv(output_dir / "accounts.csv", index=False)
    accounts[accounts["status"] == "excluded"].sort_values("company_name").to_csv(
        output_dir / "excluded.csv", index=False)
    contacts.sort_values(["status", "day", "bdr", "rank", C.CONTACT_RANK], na_position="last").to_csv(
        output_dir / "contacts.csv", index=False)
    log.info("export: wrote %d accounts, %d contacts, %d excluded to %s",
             len(kept), len(contacts), (accounts["status"] == "excluded").sum(), output_dir)


def run(df: pd.DataFrame, contacts: pd.DataFrame, cfg: dict, conn: object, week: str,
        output_dir: Path, assigned_before: frozenset[str] = frozenset()) -> None:
    """Upsert this run into the history and write the three CSVs.

    Args:
        df: accounts from contacts.run().
        contacts: the contact table from contacts.run().
        cfg: the loaded config.yaml.
        conn: open SQLite connection (the same file as the API cache).
        week: ISO week label, e.g. "2026-W50".
        output_dir: where the CSVs go.
        assigned_before: company_ids assigned in earlier weeks.
    Example: week 1 → 300 assigned; week 2 (snapshot 2) → 300 more assigned,
        week-1 accounts keep their BDR/day, departed contacts inactive.
    Called by: gtm/accounts.py.
    """
    df = assign_bdr_and_day(df, cfg, week, assigned_before)
    accounts = account_rows(df, week)
    people = contact_rows(contacts, week)

    db.ensure_table(conn, "accounts", "company_id", list(ACCOUNT_COLUMNS) + BDR_FIELDS["accounts"])
    db.ensure_table(conn, "contacts", C.PERSON_ID, CONTACT_COLUMNS + BDR_FIELDS["contacts"])
    # Only assignments from EARLIER weeks are kept (keep-first). This week's are recomputed,
    # so a same-week rerun after a change (capacity, weights, --limit test) gives a clean split.
    conn.execute("UPDATE accounts SET assigned_week = NULL, bdr = NULL, day = NULL WHERE assigned_week = ?", (week,))
    # RULE (brief): adds and updates without duplicates and without overwriting good data.
    db.upsert_rows(conn, "accounts", "company_id", accounts, ACCOUNT_STATE, KEEP_FIRST, GUARDED)
    db.upsert_rows(conn, "contacts", C.PERSON_ID, people, CONTACT_STATE, [])

    # RULE (CLAUDE.md): departed contacts become inactive, never deleted.
    checked = df.loc[df[C.CONTACTS_CHECKED].astype(bool), C.COMPANY_ID].tolist()
    inactive = mark_inactive(conn, checked, [p[C.PERSON_ID] for p in people], week)
    log.info("export: %d accounts, %d active contacts upserted; %d contacts set inactive",
             len(accounts), len(people), inactive)
    write_csvs(conn, output_dir)
