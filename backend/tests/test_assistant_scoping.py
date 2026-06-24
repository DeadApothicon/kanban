"""Chunk 7 — the assistant API is scoped to the user behind its API key.

A key minted by a signed-in user resolves names and enforces roles exactly as
that user would; a legacy key with no owner stays unscoped.
"""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("JWT_SECRET", "test-secret")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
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


def _admin() -> str:
    return client.post(
        "/auth/setup", json={"username": "alice", "password": "alicepass1"}
    ).json()["token"]


def _invited(admin_token: str, username: str) -> tuple[str, str]:
    inv = client.post(
        "/admin/invites", json={"role": "user"}, headers=_auth(admin_token)
    ).json()["token"]
    token = client.post(
        f"/auth/invite/{inv}/accept", json={"username": username, "password": "memberpass1"}
    ).json()["token"]
    uid = client.get("/auth/me", headers=_auth(token)).json()["id"]
    return token, uid


def _key(jwt: str, name: str = "bot") -> str:
    return client.post("/auth/api-keys", json={"name": name}, headers=_auth(jwt)).json()["key"]


def _project(key: str, name: str) -> str:
    return client.post("/api/projects", json={"name": name}, headers=_auth(key)).json()["id"]


def _names(key: str) -> list[str]:
    return [p["name"] for p in client.get("/api/projects", headers=_auth(key)).json()["projects"]]


# --- scoping ----------------------------------------------------------------


def test_scoped_key_only_sees_its_users_projects():
    alice = _admin()
    bob_jwt, _ = _invited(alice, "bob")
    alice_key = _key(alice, "alice-bot")
    bob_key = _key(bob_jwt, "bob-bot")

    _project(alice_key, "Alpha")
    _project(bob_key, "Beta")

    assert _names(alice_key) == ["Alpha"]
    assert _names(bob_key) == ["Beta"]


def test_scoped_key_cannot_touch_another_users_project():
    alice = _admin()
    bob_jwt, _ = _invited(alice, "bob")
    alice_key = _key(alice)
    bob_key = _key(bob_jwt)

    pid = _project(alice_key, "Alpha")
    client.post("/api/buckets", json={"project": pid, "name": "To Do"}, headers=_auth(alice_key))

    # Bob's key can't read it or write into it (404 hides existence).
    assert client.get(f"/api/projects/{pid}", headers=_auth(bob_key)).status_code == 404
    assert client.post(
        "/api/cards",
        json={"project": pid, "bucket": "To Do", "title": "x"},
        headers=_auth(bob_key),
    ).status_code == 404


def test_name_resolution_is_within_scope():
    alice = _admin()
    bob_jwt, _ = _invited(alice, "bob")
    alice_key = _key(alice)
    bob_key = _key(bob_jwt)

    # Same project name owned by two different users.
    _project(alice_key, "Plan")
    _project(bob_key, "Plan")

    # Each key resolves "Plan" to its own project — not a cross-user 409.
    assert client.get("/api/projects/Plan", headers=_auth(alice_key)).status_code == 200
    assert client.get("/api/projects/Plan", headers=_auth(bob_key)).status_code == 200

    # But a duplicate *within one user's* scope is still ambiguous.
    _project(alice_key, "Plan")
    assert client.get("/api/projects/Plan", headers=_auth(alice_key)).status_code == 409


def test_scoped_key_inherits_per_project_role():
    alice = _admin()
    bob_jwt, bob_id = _invited(alice, "bob")
    alice_key = _key(alice)
    bob_key = _key(bob_jwt)

    pid = _project(alice_key, "Alpha")
    client.post("/api/buckets", json={"project": pid, "name": "To Do"}, headers=_auth(alice_key))
    client.post(
        f"/projects/{pid}/shares", json={"user_id": bob_id, "role": "read"}, headers=_auth(alice)
    )

    # Bob's key now sees it (read) but can't write...
    assert "Alpha" in _names(bob_key)
    assert client.post(
        "/api/cards", json={"project": pid, "bucket": "To Do", "title": "x"}, headers=_auth(bob_key)
    ).status_code == 403

    # ...until promoted to read-write.
    client.patch(
        f"/projects/{pid}/shares/{bob_id}", json={"role": "read-write"}, headers=_auth(alice)
    )
    assert client.post(
        "/api/cards", json={"project": pid, "bucket": "To Do", "title": "x"}, headers=_auth(bob_key)
    ).status_code == 201


def test_origin_guardrail_holds_for_scoped_key():
    alice = _admin()
    key = _key(alice)
    pid = _project(key, "Alpha")
    client.post("/api/buckets", json={"project": pid, "name": "To Do"}, headers=_auth(key))

    # Assistant-created card (origin='ai') can be edited/deleted by the key.
    cid = client.post(
        "/api/cards", json={"project": pid, "bucket": "To Do", "title": "draft"}, headers=_auth(key)
    ).json()["id"]
    assert client.patch(f"/api/cards/{cid}", json={"title": "final"}, headers=_auth(key)).status_code == 200

    # A user-origin card pushed via /sync may be moved but not edited/deleted.
    bid = client.get(f"/api/projects/{pid}", headers=_auth(key)).json()["buckets"][0]["id"]
    ts = "2030-01-01T00:00:00+00:00"
    client.post(
        "/sync",
        json={"last_seen_seq": 0, "cards": [{
            "id": "u1", "bucket_id": bid, "project_id": pid, "position": 0, "title": "mine",
            "notes": "", "priority": "none", "due_date": None, "tags": [],
            "created_at": ts, "updated_at": ts, "deleted": False,
        }]},
        headers=_auth(key),
    )
    assert client.patch(f"/api/cards/u1", json={"title": "hack"}, headers=_auth(key)).status_code == 403
    assert client.delete(f"/api/cards/u1", headers=_auth(key)).status_code == 403


def test_disabled_users_key_is_rejected():
    alice = _admin()
    bob_jwt, bob_id = _invited(alice, "bob")
    bob_key = _key(bob_jwt)
    assert client.get("/api/projects", headers=_auth(bob_key)).status_code == 200

    client.patch(f"/admin/users/{bob_id}", json={"disabled": True}, headers=_auth(alice))
    assert client.get("/api/projects", headers=_auth(bob_key)).status_code == 401


def test_unscoped_legacy_key_keeps_full_access():
    alice = _admin()
    bob_jwt, _ = _invited(alice, "bob")
    _project(_key(alice), "Alpha")
    _project(_key(bob_jwt), "Beta")

    # A key minted without an owning user (legacy / CLI) sees everything.
    _, legacy = auth.create_api_key("legacy")
    assert set(_names(legacy)) == {"Alpha", "Beta"}
