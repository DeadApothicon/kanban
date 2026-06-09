"""SQLite connection management and schema bootstrap.

The schema mirrors the data model in the build brief. Every table carries a
server-side monotonic `seq` (bumped on every write via the `meta` counter) so
clients can pull only changes newer than their cursor.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

from .config import settings

# A single write lock keeps `seq` allocation and writes atomic across requests.
_write_lock = threading.Lock()


def _ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    """Open a connection with sane pragmas. Caller is responsible for closing."""
    _ensure_parent_dir(settings.DB_PATH)
    conn = sqlite3.connect(settings.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);

-- Single-user account, created on first-run setup. The CHECK pins it to one row.
CREATE TABLE IF NOT EXISTS account (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    username      TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- String settings (e.g. an auto-generated, persisted JWT signing secret).
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- API keys for machine/AI access to the assistant API. The plaintext key is
-- shown once at creation; only its SHA-256 hash is stored here.
CREATE TABLE IF NOT EXISTS api_keys (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL DEFAULT '',
    key_hash     TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    revoked      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS projects (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted    INTEGER NOT NULL DEFAULT 0,
    seq        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS buckets (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name       TEXT NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted    INTEGER NOT NULL DEFAULT 0,
    seq        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cards (
    id         TEXT PRIMARY KEY,
    bucket_id  TEXT NOT NULL,
    project_id TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    title      TEXT NOT NULL DEFAULT '',
    notes      TEXT NOT NULL DEFAULT '',
    priority   TEXT NOT NULL DEFAULT 'none',
    due_date   TEXT,
    tags       TEXT NOT NULL DEFAULT '[]',
    origin     TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted    INTEGER NOT NULL DEFAULT 0,
    seq        INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_projects_seq ON projects(seq);
CREATE INDEX IF NOT EXISTS idx_buckets_seq  ON buckets(seq);
CREATE INDEX IF NOT EXISTS idx_buckets_project ON buckets(project_id);
CREATE INDEX IF NOT EXISTS idx_cards_seq    ON cards(seq);
CREATE INDEX IF NOT EXISTS idx_cards_bucket ON cards(bucket_id);
CREATE INDEX IF NOT EXISTS idx_cards_project ON cards(project_id);
"""


def init_db() -> None:
    """Create tables and seed the seq counter on first run (idempotent)."""
    with connection() as conn:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('seq', 0)"
        )
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Apply additive migrations to DBs created before a column existed."""
    card_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cards)")}
    if "origin" not in card_cols:
        # Existing cards (and everything created through the UI) are the user's.
        conn.execute(
            "ALTER TABLE cards ADD COLUMN origin TEXT NOT NULL DEFAULT 'user'"
        )


def next_seq(conn: sqlite3.Connection) -> int:
    """Atomically bump and return the server-wide seq. Call inside _write_lock."""
    conn.execute("UPDATE meta SET value = value + 1 WHERE key = 'seq'")
    row = conn.execute("SELECT value FROM meta WHERE key = 'seq'").fetchone()
    return int(row["value"])


def current_seq(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = 'seq'").fetchone()
    return int(row["value"]) if row else 0


@contextmanager
def write_transaction() -> Iterator[sqlite3.Connection]:
    """Serialised write transaction so seq allocation stays monotonic."""
    with _write_lock:
        with connection() as conn:
            yield conn
