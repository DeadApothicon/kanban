"""Chunk 4 — multi-user auth: users, invites, self-service password, role guards.

Each test runs against a fresh database (autouse fixture repoints
settings.DB_PATH), so user/admin state is fully isolated.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("JWT_SECRET", "test-secret")

import pytest  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_db():
    original = settings.DB_PATH
    settings.DB_PATH = os.path.join(tempfile.mkdtemp(), "test.db")
    init_db()
    yield
    settings.DB_PATH = original


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _setup_admin(username: str = "admin", password: str = "adminpass1") -> str:
    r = client.post("/auth/setup", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["role"] == "admin"
    return body["token"]


def _invite_user(admin_token: str, role: str = "user") -> str:
    r = client.post("/admin/invites", json={"role": role}, headers=_auth(admin_token))
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _accept(token: str, username: str, password: str = "userpass1") -> dict:
    r = client.post(
        f"/auth/invite/{token}/accept",
        json={"username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return r.json()


# --- setup / identity -------------------------------------------------------


def test_setup_creates_admin_and_me():
    token = _setup_admin()
    me = client.get("/auth/me", headers=_auth(token))
    assert me.status_code == 200
    assert me.json()["role"] == "admin"
    assert me.json()["username"] == "admin"
    assert me.json()["id"]


# --- invites ----------------------------------------------------------------


def test_invite_accept_and_login():
    admin = _setup_admin()
    token = _invite_user(admin, role="user")

    info = client.get(f"/auth/invite/{token}")
    assert info.status_code == 200
    assert info.json()["role"] == "user"

    accepted = _accept(token, "bob")
    assert accepted["role"] == "user"
    assert accepted["token"]

    # The invited user can now log in.
    assert client.post(
        "/auth/login", json={"username": "bob", "password": "userpass1"}
    ).status_code == 200

    # One-time: the link can't be reused, and info now 404s.
    assert client.post(
        f"/auth/invite/{token}/accept",
        json={"username": "bob2", "password": "userpass1"},
    ).status_code == 404
    assert client.get(f"/auth/invite/{token}").status_code == 404


def test_invite_invalid_token():
    _setup_admin()
    assert client.get("/auth/invite/nope").status_code == 404
    assert client.post(
        "/auth/invite/nope/accept", json={"username": "x", "password": "yyyyyyyy"}
    ).status_code == 404


def test_invite_requires_admin():
    admin = _setup_admin()
    bob = _accept(_invite_user(admin), "bob")["token"]
    # A non-admin cannot mint invites.
    r = client.post("/admin/invites", json={"role": "user"}, headers=_auth(bob))
    assert r.status_code == 403


# --- self-service password --------------------------------------------------


def test_change_password():
    token = _setup_admin(password="adminpass1")

    # Wrong current password is rejected.
    bad = client.post(
        "/auth/change-password",
        json={"current_password": "wrong", "new_password": "newpass12"},
        headers=_auth(token),
    )
    assert bad.status_code == 403

    ok = client.post(
        "/auth/change-password",
        json={"current_password": "adminpass1", "new_password": "newpass12"},
        headers=_auth(token),
    )
    assert ok.status_code == 200

    # Old password no longer works; new one does.
    assert client.post(
        "/auth/login", json={"username": "admin", "password": "adminpass1"}
    ).status_code == 401
    assert client.post(
        "/auth/login", json={"username": "admin", "password": "newpass12"}
    ).status_code == 200


# --- admin user management + role guards ------------------------------------


def test_admin_user_management():
    admin = _setup_admin()
    _accept(_invite_user(admin), "bob")

    users = client.get("/admin/users", headers=_auth(admin))
    assert users.status_code == 200
    listed = {u["username"]: u for u in users.json()["users"]}
    assert set(listed) == {"admin", "bob"}
    bob_id = listed["bob"]["id"]

    # Promote, then disable bob.
    assert client.patch(
        f"/admin/users/{bob_id}", json={"role": "admin"}, headers=_auth(admin)
    ).json()["role"] == "admin"
    disabled = client.patch(
        f"/admin/users/{bob_id}", json={"disabled": True}, headers=_auth(admin)
    )
    assert disabled.json()["disabled"] is True

    # Disabled user cannot log in.
    assert client.post(
        "/auth/login", json={"username": "bob", "password": "userpass1"}
    ).status_code == 401

    # Re-enable + admin reset password, then bob logs in with the new password.
    client.patch(f"/admin/users/{bob_id}", json={"disabled": False}, headers=_auth(admin))
    assert client.post(
        f"/admin/users/{bob_id}/reset-password",
        json={"new_password": "resetpass1"},
        headers=_auth(admin),
    ).status_code == 200
    assert client.post(
        "/auth/login", json={"username": "bob", "password": "resetpass1"}
    ).status_code == 200

    # Delete bob.
    assert client.delete(f"/admin/users/{bob_id}", headers=_auth(admin)).status_code == 200
    remaining = client.get("/admin/users", headers=_auth(admin)).json()["users"]
    assert {u["username"] for u in remaining} == {"admin"}


def test_disabled_user_token_revoked_immediately():
    admin = _setup_admin()
    bob_login = _accept(_invite_user(admin), "bob")
    bob_token = bob_login["token"]
    bob_id = client.get("/auth/me", headers=_auth(bob_token)).json()["id"]

    # bob's existing token works...
    assert client.get("/auth/check", headers=_auth(bob_token)).status_code == 200
    # ...until the admin disables him — then the live token is rejected.
    client.patch(f"/admin/users/{bob_id}", json={"disabled": True}, headers=_auth(admin))
    assert client.get("/auth/check", headers=_auth(bob_token)).status_code == 401


def test_role_guards_block_non_admin():
    admin = _setup_admin()
    bob = _accept(_invite_user(admin), "bob")["token"]
    assert client.get("/admin/users", headers=_auth(bob)).status_code == 403
    assert client.post(
        "/admin/invites", json={"role": "user"}, headers=_auth(bob)
    ).status_code == 403
    # Admin passes the same guard.
    assert client.get("/admin/users", headers=_auth(admin)).status_code == 200


def test_last_admin_cannot_be_removed():
    admin = _setup_admin()
    admin_id = client.get("/auth/me", headers=_auth(admin)).json()["id"]

    assert client.patch(
        f"/admin/users/{admin_id}", json={"role": "user"}, headers=_auth(admin)
    ).status_code == 400
    assert client.patch(
        f"/admin/users/{admin_id}", json={"disabled": True}, headers=_auth(admin)
    ).status_code == 400
    assert client.delete(f"/admin/users/{admin_id}", headers=_auth(admin)).status_code == 400

    # With a second admin present, one of them may be demoted.
    _accept(_invite_user(admin, role="admin"), "bob")
    bob_id = None
    for u in client.get("/admin/users", headers=_auth(admin)).json()["users"]:
        if u["username"] == "bob":
            bob_id = u["id"]
    assert client.patch(
        f"/admin/users/{bob_id}", json={"role": "user"}, headers=_auth(admin)
    ).status_code == 200


def test_migrated_legacy_account_can_log_in():
    """End-to-end Chunk 3 + 4: a pre-Phase-2 `account` (with its original
    password hash) is migrated to an admin user and can log in unchanged."""
    path = os.path.join(tempfile.mkdtemp(), "legacy.db")
    pw_hash = PasswordHasher().hash("legacypass1")
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
        CREATE TABLE account (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL, password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        "INSERT INTO account VALUES (1, 'jack', ?, '2024-01-01T00:00:00+00:00', "
        "'2024-01-01T00:00:00+00:00')",
        (pw_hash,),
    )
    conn.commit()
    conn.close()

    settings.DB_PATH = path  # restored by the autouse fixture
    init_db()  # runs the migration

    assert client.get("/auth/status").json()["configured"] is True
    r = client.post("/auth/login", json={"username": "jack", "password": "legacypass1"})
    assert r.status_code == 200
    assert r.json()["role"] == "admin"


def test_api_key_cannot_use_admin_or_password_routes():
    admin = _setup_admin()
    key = client.post(
        "/auth/api-keys", json={"name": "bot"}, headers=_auth(admin)
    ).json()["key"]

    # API keys are rejected by the JWT-only guards (require_jwt / require_admin).
    assert client.get("/admin/users", headers=_auth(key)).status_code == 403
    assert client.post(
        "/auth/change-password",
        json={"current_password": "adminpass1", "new_password": "newpass12"},
        headers=_auth(key),
    ).status_code == 403
