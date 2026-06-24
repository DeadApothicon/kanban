"""SQLite connection management and schema bootstrap.

The schema mirrors the data model in the build brief. Every table carries a
server-side monotonic `seq` (bumped on every write via the `meta` counter) so
clients can pull only changes newer than their cursor.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from .config import settings

# A single write lock keeps `seq` allocation and writes atomic across requests.
_write_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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

-- Multi-user accounts (Phase 2). The legacy single-user `account` row is
-- migrated into here as an 'admin' user; login still reads `account` until the
-- Chunk 4 auth rework switches over (Chunk 3 is schema-only, no behavior change).
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user',   -- 'admin' | 'user'
    disabled      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- One-time, link-based invitations (no email). Only the token's hash is stored.
CREATE TABLE IF NOT EXISTS invites (
    id          TEXT PRIMARY KEY,
    token_hash  TEXT NOT NULL UNIQUE,
    role        TEXT NOT NULL DEFAULT 'user',
    created_by  TEXT,           -- user id of the admin who issued it
    created_at  TEXT NOT NULL,
    expires_at  TEXT,
    accepted_at TEXT,
    accepted_by TEXT            -- user id created when the invite was accepted
);

-- Project membership + per-project role. The owner row gives full control.
CREATE TABLE IF NOT EXISTS project_members (
    project_id TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    role       TEXT NOT NULL DEFAULT 'read',    -- 'owner' | 'read-write' | 'read'
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, user_id)
);

-- API keys for machine/AI access to the assistant API. The plaintext key is
-- shown once at creation; only its SHA-256 hash is stored here.
CREATE TABLE IF NOT EXISTS api_keys (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL DEFAULT '',
    key_hash     TEXT NOT NULL UNIQUE,
    user_id      TEXT,                         -- owning user; NULL = legacy/unscoped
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

CREATE INDEX IF NOT EXISTS idx_project_members_user    ON project_members(user_id);
CREATE INDEX IF NOT EXISTS idx_project_members_project ON project_members(project_id);
CREATE INDEX IF NOT EXISTS idx_invites_token ON invites(token_hash);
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

    # Phase 2: each project gains an owner. New tables are created by SCHEMA
    # (CREATE TABLE IF NOT EXISTS); only the column needs a guarded ALTER.
    project_cols = {r["name"] for r in conn.execute("PRAGMA table_info(projects)")}
    if "owner_id" not in project_cols:
        conn.execute("ALTER TABLE projects ADD COLUMN owner_id TEXT")

    api_key_cols = {r["name"] for r in conn.execute("PRAGMA table_info(api_keys)")}
    if "user_id" not in api_key_cols:
        conn.execute("ALTER TABLE api_keys ADD COLUMN user_id TEXT")

    _backfill_multiuser(conn)


def _backfill_multiuser(conn: sqlite3.Connection) -> None:
    """Migrate the legacy single-user install into the multi-user model.

    Idempotent and safe to run repeatedly:
      * the legacy `account` becomes an 'admin' row in `users` (matched by
        username, so a second run reuses it instead of duplicating);
      * every project without an owner is assigned to that admin;
      * every owned project gets an 'owner' membership row if missing.

    On a fresh install (no `account` yet) there is nothing to backfill — the
    Chunk 4 setup flow will create the admin user directly.
    """
    account = conn.execute("SELECT * FROM account WHERE id = 1").fetchone()
    if account is None:
        return

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ?", (account["username"],)
    ).fetchone()
    if admin is not None:
        admin_id = admin["id"]
    else:
        admin_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO users (id, username, password_hash, role, disabled, "
            "created_at, updated_at) VALUES (?, ?, ?, 'admin', 0, ?, ?)",
            (
                admin_id,
                account["username"],
                account["password_hash"],
                account["created_at"],
                account["updated_at"],
            ),
        )

    # Assign any unowned projects to the admin.
    conn.execute(
        "UPDATE projects SET owner_id = ? WHERE owner_id IS NULL OR owner_id = ''",
        (admin_id,),
    )

    # Ensure each owned project has a matching 'owner' membership row.
    ts = _now_iso()
    rows = conn.execute(
        "SELECT id, owner_id FROM projects WHERE owner_id IS NOT NULL AND owner_id != ''"
    ).fetchall()
    for row in rows:
        conn.execute(
            "INSERT OR IGNORE INTO project_members "
            "(project_id, user_id, role, created_at, updated_at) "
            "VALUES (?, ?, 'owner', ?, ?)",
            (row["id"], row["owner_id"], ts, ts),
        )

    # Pre-Phase-2 API keys belonged to the single account → attach them to the
    # migrated admin so they stay scoped to that user (Chunk 7).
    conn.execute(
        "UPDATE api_keys SET user_id = ? WHERE user_id IS NULL", (admin_id,)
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
