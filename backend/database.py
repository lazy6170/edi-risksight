"""SQLite database: table definitions and small helper functions.

We use Python's built-in sqlite3 module so there is nothing extra to install.
The database file is created automatically the first time the server starts.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DATABASE_PATH, DEFAULT_SETTINGS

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
