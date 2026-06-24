"""Chunk 3 — multi-user schema + migration.

Covers:
  * a fresh install creates the new schema (users / invites / project_members,
    projects.owner_id) with nothing to backfill;
  * running the migration against a copy of legacy single-user data backfills
    the admin user + project ownership correctly, and is safe to run twice.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile

# Configure env BEFORE importing the app (mirrors test_api / test_assistant).
_tmpdir = tempfile.mkdtemp()
os.environ.setdefault("DB_PATH", os.path.join(_tmpdir, "test.db"))
os.environ.setdefault("JWT_SECRET", "test-secret")

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_db_path():
    """Each test repoints settings.DB_PATH; restore it so other test modules
    (which share the same app instance) keep hitting their own database."""
    original = settings.DB_PATH
    yield
    settings.DB_PATH = original


NEW_TABLES = {"users", "invites", "project_members"}
EXPECTED_INDEXES = {
    "idx_project_members_user",
    "idx_project_members_project",
    "idx_invites_token",
}


def _fresh_db_path() -> str:
    d = tempfile.mkdtemp()
    return os.path.join(d, "kanban.db")


def _with_db(path: str):
    """Point the app's settings at `path` for the duration of a call."""
    settings.DB_PATH = path


def _table_names(path: str) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def _index_names(path: str) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()


def _columns(path: str, table: str) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def test_fresh_install_creates_new_schema():
    path = _fresh_db_path()
    _with_db(path)
    db.init_db()

    tables = _table_names(path)
    assert NEW_TABLES <= tables
    assert EXPECTED_INDEXES <= _index_names(path)
    assert "owner_id" in _columns(path, "projects")

    # Nothing to backfill on a fresh DB.
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM project_members").fetchone()[0] == 0
    finally:
        conn.close()


def _seed_legacy_db(path: str) -> None:
    """Build a pre-Phase-2 database: legacy tables, an account, two projects,
    and NO owner_id column / multi-user tables."""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
            CREATE TABLE account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0,
                seq INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        conn.execute("INSERT INTO meta(key, value) VALUES ('seq', 5)")
        conn.execute(
            "INSERT INTO account (id, username, password_hash, created_at, updated_at) "
            "VALUES (1, 'jack', 'argon2hash', '2024-01-01T00:00:00+00:00', "
            "'2024-01-01T00:00:00+00:00')"
        )
        for pid in ("p1", "p2"):
            conn.execute(
                "INSERT INTO projects (id, name, created_at, updated_at) "
                "VALUES (?, ?, '2024-01-01T00:00:00+00:00', '2024-01-01T00:00:00+00:00')",
                (pid, pid),
            )
        conn.commit()
    finally:
        conn.close()


def _migration_state(path: str) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        users = conn.execute("SELECT id, username, role FROM users").fetchall()
        projects = conn.execute("SELECT id, owner_id FROM projects").fetchall()
        members = conn.execute(
            "SELECT project_id, user_id, role FROM project_members"
        ).fetchall()
        return {
            "users": [dict(r) for r in users],
            "projects": {r["id"]: r["owner_id"] for r in projects},
            "members": [dict(r) for r in members],
        }
    finally:
        conn.close()


def test_migration_backfills_admin_and_ownership():
    path = _fresh_db_path()
    _seed_legacy_db(path)
    _with_db(path)

    db.init_db()
    state = _migration_state(path)

    # Legacy account became the single admin user.
    assert len(state["users"]) == 1
    admin = state["users"][0]
    assert admin["username"] == "jack"
    assert admin["role"] == "admin"
    admin_id = admin["id"]

    # Both projects are owned by the admin, with matching owner memberships.
    assert state["projects"] == {"p1": admin_id, "p2": admin_id}
    owner_members = {(m["project_id"], m["role"]) for m in state["members"]}
    assert owner_members == {("p1", "owner"), ("p2", "owner")}
    assert all(m["user_id"] == admin_id for m in state["members"])


def test_migration_attaches_legacy_api_keys_to_admin():
    """A pre-Phase-2 api_keys row (no user_id) is bound to the migrated admin."""
    path = _fresh_db_path()
    _seed_legacy_db(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE api_keys (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', "
        "key_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, last_used_at TEXT, "
        "revoked INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        "INSERT INTO api_keys (id, name, key_hash, created_at) "
        "VALUES ('k1', 'old', 'hash1', '2024-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    _with_db(path)
    db.init_db()

    check = sqlite3.connect(path)
    check.row_factory = sqlite3.Row
    key = check.execute("SELECT user_id FROM api_keys WHERE id = 'k1'").fetchone()
    admin = check.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()
    check.close()
    assert key["user_id"] == admin["id"]


def test_migration_is_idempotent():
    path = _fresh_db_path()
    _seed_legacy_db(path)
    _with_db(path)

    db.init_db()
    first = _migration_state(path)
    # Running again must not duplicate the admin user or membership rows.
    db.init_db()
    second = _migration_state(path)

    assert first == second
    assert len(second["users"]) == 1
    assert len(second["members"]) == 2
