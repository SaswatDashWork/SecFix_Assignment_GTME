"""SQLite storage: the API response cache (later also the weekly account/contact tables).

SQLite is a database that lives in one file (output/gtm.sqlite); Python has it
built in (`sqlite3`), so there is no server to run.

The cache is why a rerun makes 0 API calls: every final vendor answer (200,
400 and 404 included) is saved under a key like
"/v1/companies/lookup?domain=brandtwerk.de". Next time, the answer comes from
the file instead of the API.

Used by: common/api_client.py.

Rules implemented (brief + CLAUDE.md): "Running it twice gives no unnecessary
API calls"; "Cache every final response, 404s included".

LIVE CHANGES:
    Cache lifetime → config.yaml `api.cache_max_age_days` (read by api_client).
    File location  → config.yaml `db_path`.
"""
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

# The table is created on first use. PRIMARY KEY on cache_key = at most one row per request.
CREATE_CACHE_TABLE = """
CREATE TABLE IF NOT EXISTS api_cache (
    cache_key   TEXT PRIMARY KEY,   -- path + query, e.g. /v1/companies/lookup?domain=x.de
    status      INTEGER NOT NULL,   -- HTTP status code: 200, 400, 404
    body        TEXT,               -- the JSON answer, as text
    fetched_at  TEXT NOT NULL       -- when we got it (ISO time), for the cache expiry
)
"""


def connect(path: Path) -> sqlite3.Connection:
    """Open (or create) the SQLite file and make sure the cache table exists.

    Args:
        path: the database file, e.g. output/gtm.sqlite.
    Returns:
        An open connection.
    Example: connect(Path("output/gtm.sqlite")) -> <sqlite3.Connection>
    Called by: api_client.make_client().
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(CREATE_CACHE_TABLE)
    return conn


def load_cached(conn: sqlite3.Connection, key: str, max_age_days: float) -> tuple[int, dict | None] | None:
    """Return a cached answer if there is one younger than max_age_days.

    Args:
        conn: open connection.
        key: the request key.
        max_age_days: older answers count as missing (so next week's data is fetched).
    Returns:
        (status, body) or None if not cached / too old.
    Example: load_cached(conn, "/v1/companies/lookup?domain=x.de", 7) -> (404, {"detail": ...})
    Called by: api_client.fetch_json().
    """
    # "?" placeholders: sqlite fills them in safely (never build SQL by gluing strings).
    row = conn.execute("SELECT status, body, fetched_at FROM api_cache WHERE cache_key = ?",
                       (key,)).fetchone()
    if row is None:
        return None
    status, body, fetched_at = row
    if datetime.now() - datetime.fromisoformat(fetched_at) > timedelta(days=max_age_days):
        return None
    return status, (json.loads(body) if body else None)


def save_cached(conn: sqlite3.Connection, key: str, status: int, body: dict | None) -> None:
    """Store (or replace) one answer in the cache.

    Args:
        conn: open connection.
        key: the request key.
        status: HTTP status code.
        body: the JSON answer as a dict (or None).
    Example: save_cached(conn, "/v1/companies/lookup?domain=x.de", 404, {...})
    Called by: api_client.fetch_json().
    """
    # Upsert: insert a new row, or, if the key already exists (a --refresh or an
    # expired entry), overwrite that row instead of failing on the PRIMARY KEY.
    conn.execute(
        """INSERT INTO api_cache (cache_key, status, body, fetched_at) VALUES (?, ?, ?, ?)
           ON CONFLICT(cache_key) DO UPDATE SET
               status = excluded.status, body = excluded.body, fetched_at = excluded.fetched_at""",
        (key, status, json.dumps(body) if body is not None else None, datetime.now().isoformat()),
    )
    conn.commit()   # write to the file now, so a crash later doesn't lose paid calls


# --- Account / contact history (weekly upsert) ------------------------------------
# Used by gtm/export.py. The tables are created from the column lists export.py
# passes in, so adding an export column needs no SQL change.

def ensure_table(conn: sqlite3.Connection, table: str, key: str, columns: list[str]) -> None:
    """Create the table if missing, and add any new columns to an existing one.

    Args:
        conn: open connection.
        table: e.g. "accounts".
        key: the primary key column, e.g. "company_id".
        columns: every column the table should have (key included).
    Example: ensure_table(conn, "accounts", "company_id", ["company_id", "company_name", ...])
    Edge cases: columns have no fixed type (SQLite stores numbers as numbers, text as text).
    Called by: export.run().
    """
    others = ", ".join(f'"{c}"' for c in columns if c != key)
    conn.execute(f'CREATE TABLE IF NOT EXISTS {table} ("{key}" PRIMARY KEY, {others})')
    # PRAGMA table_info lists the existing columns; add the ones a newer version introduced.
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for column in columns:
        if column not in existing:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN "{column}"')


def upsert_rows(conn: sqlite3.Connection, table: str, key: str, rows: list[dict],
                always_set: list[str], keep_first: list[str], guarded: dict[str, str] | None = None) -> None:
    """Insert new rows; update existing ones by key without losing good data.

    Args:
        conn: open connection.
        table: table name.
        key: primary key column.
        rows: one dict per row (column → value; None = blank).
        always_set: columns that describe THIS run (status, rank, ...): always replaced.
        keep_first: columns set once and never changed (assigned week, BDR, day).
        guarded: data column → its source column, e.g. {"industry": "industry_source"}. A stored
            vendor value is never replaced by a non-vendor one (CSV fallback when the vendor wasn't
            reached this week); the source column follows its value.
        Every other column in the row is "data": a new non-blank value replaces the
        old one, a blank keeps the old one. Columns NOT in the row (BDR-owned
        fields like bdr_notes) are never touched.
    Example:
        week 1: {"company_id": "acc_1", "employees": "85", "status": "assigned"}
        week 2: {"company_id": "acc_1", "employees": None, "status": "assigned"}
        -> employees stays "85" (a blank never erases), status is replaced.
        week 1: industry "Software" (source vendor); week 2: "Systemhaus" (source csv)
        -> industry stays "Software" (guarded: a CSV fallback never replaces vendor data).
    Called by: export.run().
    """
    if not rows:
        return
    columns = list(rows[0])
    guarded = guarded or {}
    sources = set(guarded.values())
    updates = []
    for c in columns:
        if c == key:
            continue
        source = guarded.get(c, c if c in sources else None)
        if source:
            # RULE (brief: "without overwriting good data"): old vendor value + new non-vendor value
            # → keep the old one. LIKE '%vendor%' also matches "derived+vendor_verified".
            # In an UPDATE, SQLite reads every {table}."x" as the value BEFORE this update.
            updates.append(f'"{c}" = CASE WHEN {table}."{source}" LIKE \'%vendor%\' '
                           f'AND COALESCE(excluded."{source}", \'\') NOT LIKE \'%vendor%\' '
                           f'THEN {table}."{c}" ELSE COALESCE(excluded."{c}", {table}."{c}") END')
        elif c in always_set:
            updates.append(f'"{c}" = excluded."{c}"')
        elif c in keep_first:
            updates.append(f'"{c}" = COALESCE({table}."{c}", excluded."{c}")')   # old value wins
        else:
            updates.append(f'"{c}" = COALESCE(excluded."{c}", {table}."{c}")')   # new non-blank wins
    # "excluded" here is SQLite's name for the row we tried to insert (not our exclude step).
    quoted = ", ".join(f'"{c}"' for c in columns)             # "company_id", "company_name", ...
    sql = (f'INSERT INTO {table} ({quoted}) '
           f'VALUES ({", ".join("?" for _ in columns)}) '
           f'ON CONFLICT("{key}") DO UPDATE SET {", ".join(updates)}')
    conn.executemany(sql, [tuple(row[c] for c in columns) for row in rows])
    conn.commit()


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    """True if the table exists (sqlite_master lists every table in the file).

    Called by: export.load_assigned_before().
    """
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None
