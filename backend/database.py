"""Database: table definitions and small helper functions.

Two backends, same code everywhere else:
- SQLite (default, on your PC): Python's built-in sqlite3, the file is created on first start.
- PostgreSQL (hosted, e.g. a free Neon database): used when DATABASE_URL is set. Data then
  survives restarts and redeploys of the web server (Render's free disk does not).
The rest of the app writes SQLite-style SQL with ? placeholders; _PgConn translates it.
"""
import atexit
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DATABASE_PATH, DATABASE_URL, DEFAULT_SETTINGS

IS_POSTGRES = bool(DATABASE_URL)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,               -- Google's account id ("sub"), or "pw:<random>" for email accounts
    email       TEXT NOT NULL,
    name        TEXT,
    picture     TEXT,
    created_at  TEXT NOT NULL,
    last_login  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS password_logins (    -- email + password accounts (users.id starts with "pw:")
    email          TEXT PRIMARY KEY,                -- stored lower-case
    user_id        TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    password_hash  TEXT NOT NULL,                   -- scrypt$N$r$p$salt$hash, never the password
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,               -- SHA-256 of the cookie value
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key      TEXT NOT NULL,
    value    TEXT NOT NULL,                     -- stored as JSON
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS user_state (
    user_id     TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    state_json  TEXT NOT NULL,                  -- selected portfolio, period, page, chart ranges
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT REFERENCES users(id) ON DELETE CASCADE,  -- owner
    name        TEXT NOT NULL,
    capital     REAL NOT NULL DEFAULT 500000,   -- used when assets are added by weight
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id  INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    ticker        TEXT NOT NULL,
    name          TEXT,
    currency      TEXT,
    quantity      REAL NOT NULL,         -- number of units held
    cost_price    REAL NOT NULL,         -- price per unit in INR when added
    input_mode    TEXT NOT NULL,         -- 'amount', 'quantity' or 'weight'
    input_value   REAL NOT NULL,         -- what the user typed
    added_at      TEXT NOT NULL,
    UNIQUE (portfolio_id, ticker)
);

CREATE TABLE IF NOT EXISTS settings (    -- legacy (before sign-in): copied to the first user
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_cache (
    ticker  TEXT NOT NULL,
    date    TEXT NOT NULL,               -- YYYY-MM-DD
    close   REAL NOT NULL,               -- adjusted close in the asset's own currency
    PRIMARY KEY (ticker, date)
);

CREATE TABLE IF NOT EXISTS fetch_log (
    ticker      TEXT PRIMARY KEY,
    fetched_at  TEXT NOT NULL,
    source      TEXT NOT NULL,           -- 'yahoo' or 'demo'
    name        TEXT,
    currency    TEXT,
    error       TEXT
);

CREATE TABLE IF NOT EXISTS analysis_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id  INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    period        TEXT NOT NULL,
    score         REAL,
    category      TEXT,
    is_demo       INTEGER NOT NULL DEFAULT 0,
    metrics_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id  INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    kind          TEXT NOT NULL,         -- 'pdf' or 'csv:<type>'
    filename      TEXT NOT NULL
);
"""


def now_iso() -> str:
    """Current UTC time as an ISO string, e.g. 2026-12-12T08:15:00+00:00."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _pg_schema() -> str:
    """The SQLite schema in PostgreSQL types (REAL would be 4-byte floats in PostgreSQL)."""
    out = SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    return re.sub(r"\bREAL\b", "DOUBLE PRECISION", out)


class _Row(dict):
    """A dict row that, like sqlite3.Row, can also be read by position: row[0]."""
    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: _Row(zip(names, values))


_INSERT_TABLE = re.compile(r"^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+(\w+)", re.I)
_ID_TABLES = {"portfolios", "assets", "analysis_history", "reports"}


def _to_pg(sql: str) -> str:
    """SQLite-style SQL -> PostgreSQL: ? -> %s (and a literal % -> %%), INSERT OR IGNORE -> ON CONFLICT DO NOTHING."""
    sql = sql.replace("%", "%%").replace("?", "%s")
    if re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+", sql, re.I):
        sql = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+", "INSERT ", sql, flags=re.I) + " ON CONFLICT DO NOTHING"
    return sql


class _PgCursor:
    def __init__(self, cur, lastrowid=None):
        self._cur, self.lastrowid = cur, lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur.fetchall())


class _PgConn:
    """Wraps a psycopg connection so it behaves like the sqlite3 connection the app expects."""
    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        m = _INSERT_TABLE.match(sql)
        want_id = bool(m) and m.group(1).lower() in _ID_TABLES and "RETURNING" not in sql.upper()
        q = _to_pg(sql) + (" RETURNING id" if want_id else "")
        cur = self._conn.cursor(row_factory=_row_factory)
        cur.execute(q, tuple(params))
        last = cur.fetchone()["id"] if want_id else None
        return _PgCursor(cur, last)

    def executemany(self, sql, seq):
        cur = self._conn.cursor()
        cur.executemany(_to_pg(sql), [tuple(p) for p in seq])
        return _PgCursor(cur)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()


_pool = None
_pool_lock = threading.Lock()


def _get_pool():
    """A few reusable connections: opening a new one to a hosted database for every request is slow."""
    global _pool
    with _pool_lock:
        if _pool is None:
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, open=True,
                                   check=ConnectionPool.check_connection,   # free databases sleep and drop idle connections
                                   kwargs={"autocommit": False})
            atexit.register(_pool.close)
        return _pool


def connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # timeout: wait up to 30 s for another request's write instead of failing with "database is locked".
    conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row          # rows behave like dictionaries
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")        # readers and one writer can work at the same time
    conn.execute("PRAGMA synchronous = NORMAL")      # safe with WAL, and much faster
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    """Use as: `with db() as conn:` — commits on success, rolls back on error."""
    if IS_POSTGRES:
        with _get_pool().connection() as raw:   # the pool commits on success and rolls back on error
            yield _PgConn(raw)
        return
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    if IS_POSTGRES:
        with db() as conn:
            conn._conn.execute(_pg_schema())   # several statements, no parameters
            conn.execute("CREATE INDEX IF NOT EXISTS idx_portfolios_user ON portfolios(user_id)")
        return
    with db() as conn:
        # Databases created before sign-in existed have no portfolios.user_id: add it.
        if conn.execute("SELECT name FROM sqlite_master WHERE name='portfolios'").fetchone():
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(portfolios)")]
            if "user_id" not in cols:
                conn.execute("ALTER TABLE portfolios ADD COLUMN user_id TEXT REFERENCES users(id) ON DELETE CASCADE")
        conn.executescript(SCHEMA)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_portfolios_user ON portfolios(user_id)")


# ---------- users ----------

def upsert_user(profile: dict) -> dict:
    """Create or update the signed-in Google user. A brand-new user gets a clean default portfolio.
    The very first account to sign in also takes over portfolios made before sign-in existed."""
    t = now_iso()
    with db() as conn:
        exists = conn.execute("SELECT 1 FROM users WHERE id=?", (profile["sub"],)).fetchone()
        if exists:
            conn.execute("UPDATE users SET email=?, name=?, picture=?, last_login=? WHERE id=?",
                         (profile["email"], profile["name"], profile["picture"], t, profile["sub"]))
        else:
            first = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
            conn.execute("INSERT INTO users (id, email, name, picture, created_at, last_login) VALUES (?, ?, ?, ?, ?, ?)",
                         (profile["sub"], profile["email"], profile["name"], profile["picture"], t, t))
            if first:
                conn.execute("UPDATE portfolios SET user_id=? WHERE user_id IS NULL", (profile["sub"],))
                conn.execute("INSERT OR IGNORE INTO user_settings (user_id, key, value) SELECT ?, key, value FROM settings",
                             (profile["sub"],))
        if conn.execute("SELECT COUNT(*) FROM portfolios WHERE user_id=?", (profile["sub"],)).fetchone()[0] == 0:
            conn.execute("INSERT INTO portfolios (user_id, name, capital, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                         (profile["sub"], "My portfolio", 500000, t, t))
        return dict(conn.execute("SELECT * FROM users WHERE id=?", (profile["sub"],)).fetchone())


def get_state(user_id: str) -> dict:
    with db() as conn:
        row = conn.execute("SELECT state_json FROM user_state WHERE user_id=?", (user_id,)).fetchone()
    return json.loads(row["state_json"]) if row else {}


def save_state(user_id: str, state: dict) -> dict:
    with db() as conn:
        conn.execute("INSERT INTO user_state (user_id, state_json, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                     (user_id, json.dumps(state), now_iso()))
    return state


# ---------- settings (per user) ----------

def get_settings(user_id: str) -> dict:
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM user_settings WHERE user_id=?", (user_id,)).fetchall()
    saved = {r["key"]: json.loads(r["value"]) for r in rows}
    return {**DEFAULT_SETTINGS, **saved}


def save_settings(user_id: str, values: dict) -> dict:
    with db() as conn:
        for key, value in values.items():
            if key in DEFAULT_SETTINGS:
                conn.execute(
                    "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?) "
                    "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
                    (user_id, key, json.dumps(value)),
                )
    return get_settings(user_id)


def rows_to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]
