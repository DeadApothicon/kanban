"""Chunk 5 — project sharing + per-project role enforcement.

Exercises the authorization helper through the real endpoints: scoped
GET /api/projects, the /projects/{id}/shares management API, and role gating on
the assistant write surface (read / read-write / owner).
"""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("JWT_SECRET", "test-secret")

import pytest  # noqa: E402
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


def _admin() -> str:
    r = client.post("/auth/setup", json={"username": "owner", "password": "ownerpass1"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _invited_user(admin_token: str, username: str, role: str = "user") -> tuple[str, str]:
    """Create a user via invite; return (token, user_id)."""
    inv = client.post(
        "/admin/invites", json={"role": role}, headers=_auth(admin_token)
    ).json()["token"]
    token = client.post(
        f"/auth/invite/{inv}/accept",
        json={"username": username, "password": "memberpass1"},
    ).json()["token"]
    uid = client.get("/auth/me", headers=_auth(token)).json()["id"]
    return token, uid


def _make_project(token: str, name: str) -> str:
    r = client.post("/api/projects", json={"name": name}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _make_bucket(token: str, project: str, name: str) -> str:
    r = client.post(
        "/api/buckets", json={"project": project, "name": name}, headers=_auth(token)
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _share(owner_token: str, project_id: str, user_id: str, role: str):
    return client.post(
        f"/projects/{project_id}/shares",
        json={"user_id": user_id, "role": role},
        headers=_auth(owner_token),
    )


# --- scoping ----------------------------------------------------------------


def test_projects_scoped_and_tagged():
    owner = _admin()
    bob, bob_id = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")

    # Owner sees it as a personal project.
    mine = client.get("/api/projects", headers=_auth(owner)).json()["projects"]
    assert [(p["name"], p["role"], p["shared"]) for p in mine] == [("Alpha", "owner", False)]

    # Bob can't see it until it's shared.
    assert client.get("/api/projects", headers=_auth(bob)).json()["projects"] == []

    assert _share(owner, pid, bob_id, "read-write").status_code == 201
    bobs = client.get("/api/projects", headers=_auth(bob)).json()["projects"]
    assert [(p["name"], p["role"], p["shared"]) for p in bobs] == [("Alpha", "read-write", True)]


def test_non_member_cannot_access_project_or_cards():
    owner = _admin()
    bob, _ = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")
    _make_bucket(owner, pid, "To Do")

    # Hidden as 404 (not 403) so existence isn't leaked.
    assert client.get(f"/api/projects/{pid}", headers=_auth(bob)).status_code == 404
    assert client.post(
        "/api/cards",
        json={"project": pid, "bucket": "To Do", "title": "x"},
        headers=_auth(bob),
    ).status_code == 404


# --- role enforcement -------------------------------------------------------


def test_read_role_blocks_writes():
    owner = _admin()
    bob, bob_id = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")
    _make_bucket(owner, pid, "To Do")
    _share(owner, pid, bob_id, "read")

    # Read works...
    assert client.get(f"/api/projects/{pid}", headers=_auth(bob)).status_code == 200
    # ...writes are forbidden (member but insufficient -> 403).
    assert client.post(
        "/api/cards",
        json={"project": pid, "bucket": "To Do", "title": "x"},
        headers=_auth(bob),
    ).status_code == 403
    assert client.post(
        "/api/buckets", json={"project": pid, "name": "Doing"}, headers=_auth(bob)
    ).status_code == 403


def test_read_write_allows_cards_but_not_structural():
    owner = _admin()
    bob, bob_id = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")
    _make_bucket(owner, pid, "To Do")
    _share(owner, pid, bob_id, "read-write")

    # Can create + edit + move + delete cards.
    created = client.post(
        "/api/cards",
        json={"project": pid, "bucket": "To Do", "title": "task"},
        headers=_auth(bob),
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    assert client.patch(
        f"/api/cards/{cid}", json={"title": "task!"}, headers=_auth(bob)
    ).status_code == 200
    assert client.delete(f"/api/cards/{cid}", headers=_auth(bob)).status_code == 200

    # But not structural bucket changes (owner-only).
    assert client.post(
        "/api/buckets", json={"project": pid, "name": "Doing"}, headers=_auth(bob)
    ).status_code == 403


# --- sharing management -----------------------------------------------------


def test_sharing_endpoints_owner_only():
    owner = _admin()
    bob, bob_id = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")

    # Non-member can't view shares (404 hides the project).
    assert client.get(f"/projects/{pid}/shares", headers=_auth(bob)).status_code == 404

    # Owner can; only the owner is listed initially.
    shares = client.get(f"/projects/{pid}/shares", headers=_auth(owner))
    assert shares.status_code == 200
    members = shares.json()["members"]
    assert len(members) == 1 and members[0]["is_owner"] is True

    # Add bob; now a member but not owner -> can't manage shares.
    assert _share(owner, pid, bob_id, "read").status_code == 201
    assert client.get(f"/projects/{pid}/shares", headers=_auth(bob)).status_code == 403

    # Update + revoke.
    assert client.patch(
        f"/projects/{pid}/shares/{bob_id}", json={"role": "owner"}, headers=_auth(owner)
    ).json()["role"] == "owner"
    assert client.delete(
        f"/projects/{pid}/shares/{bob_id}", headers=_auth(owner)
    ).status_code == 200
    after = client.get(f"/projects/{pid}/shares", headers=_auth(owner)).json()["members"]
    assert {m["user_id"] for m in after} == {
        m["user_id"] for m in after if m["is_owner"]
    }  # only the owner remains


def test_sharing_validation():
    owner = _admin()
    bob, bob_id = _invited_user(owner, "bob")
    pid = _make_project(owner, "Alpha")
    owner_id = client.get("/auth/me", headers=_auth(owner)).json()["id"]

    assert _share(owner, pid, bob_id, "superuser").status_code == 400  # bad role
    assert _share(owner, pid, "no-such-user", "read").status_code == 404  # no user
    assert _share(owner, pid, owner_id, "read").status_code == 400  # can't reslot owner
    # Cannot remove the owner's membership.
    assert client.delete(
        f"/projects/{pid}/shares/{owner_id}", headers=_auth(owner)
    ).status_code == 400
