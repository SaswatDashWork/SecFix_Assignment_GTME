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
