"""Chunk 6 — sync scoping + revocation.

Verifies that /sync pulls are scoped to the caller's projects, that sharing
surfaces a project's *existing* (older-seq) rows to the new member, that
revocation tells the client to drop them, and that push permission is enforced.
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
    return client.post(
        "/auth/setup", json={"username": "alice", "password": "alicepass1"}
    ).json()["token"]


def _invited(admin_token: str, username: str) -> tuple[str, str]:
    inv = client.post(
        "/admin/invites", json={"role": "user"}, headers=_auth(admin_token)
    ).json()["token"]
    token = client.post(
        f"/auth/invite/{inv}/accept", json={"username": username, "password": "bobpass123"}
    ).json()["token"]
    uid = client.get("/auth/me", headers=_auth(token)).json()["id"]
    return token, uid


def _make_project(token: str, name: str) -> str:
    return client.post("/api/projects", json={"name": name}, headers=_auth(token)).json()["id"]


def _make_bucket(token: str, project: str, name: str) -> str:
    return client.post(
        "/api/buckets", json={"project": project, "name": name}, headers=_auth(token)
    ).json()["id"]


def _make_card(token: str, project: str, bucket: str, title: str) -> str:
    return client.post(
        "/api/cards",
        json={"project": project, "bucket": bucket, "title": title},
        headers=_auth(token),
    ).json()["id"]


def _sync(token: str, *, since: int = 0, cards=None, buckets=None, known=None) -> dict:
    return client.post(
        "/sync",
        json={
            "last_seen_seq": since,
            "projects": [],
            "buckets": buckets or [],
            "cards": cards or [],
            "known_project_ids": known or [],
        },
        headers=_auth(token),
    ).json()


def _share(owner: str, pid: str, uid: str, role: str):
    return client.post(
        f"/projects/{pid}/shares", json={"user_id": uid, "role": role}, headers=_auth(owner)
    )


def _card_payload(pid: str, bid: str, cid: str, title: str, ts: str) -> dict:
    return {
        "id": cid, "bucket_id": bid, "project_id": pid, "position": 0,
        "title": title, "notes": "", "priority": "none", "due_date": None,
        "tags": [], "created_at": ts, "updated_at": ts, "deleted": False,
    }


# --- isolation --------------------------------------------------------------


def test_user_cannot_see_others_data_via_sync():
    alice = _admin()
    bob, _ = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")
    bid = _make_bucket(alice, pid, "To Do")
    _make_card(alice, pid, bid, "secret")

    bobs = _sync(bob, since=0)
    assert pid not in [p["id"] for p in bobs["projects"]]
    assert bid not in [b["id"] for b in bobs["buckets"]]
    assert all(c["project_id"] != pid for c in bobs["cards"])

    # Alice (owner) does see it.
    alices = _sync(alice, since=0)
    assert pid in [p["id"] for p in alices["projects"]]


# --- sharing surfaces existing (older-seq) rows -----------------------------


def test_sharing_backfills_existing_rows_to_new_member():
    alice = _admin()
    bob, bob_id = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")
    bid = _make_bucket(alice, pid, "To Do")
    cid = _make_card(alice, pid, bid, "task")

    # Bob advances his cursor past all of Alice's data (he sees none of it yet).
    bob_cursor = _sync(bob, since=0)["seq"]
    assert pid not in [p["id"] for p in _sync(bob, since=bob_cursor)["projects"]]

    # Alice shares -> re-stamp makes the existing rows newer than Bob's cursor.
    assert _share(alice, pid, bob_id, "read").status_code == 201
    pulled = _sync(bob, since=bob_cursor)
    assert pid in [p["id"] for p in pulled["projects"]]
    assert bid in [b["id"] for b in pulled["buckets"]]
    assert cid in [c["id"] for c in pulled["cards"]]


# --- revocation -------------------------------------------------------------


def test_synced_project_carries_role_and_role_changes_propagate():
    alice = _admin()
    bob, bob_id = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")

    # Owner sees their project tagged 'owner'.
    a = _sync(alice, since=0)
    assert next(p for p in a["projects"] if p["id"] == pid)["role"] == "owner"

    # Share read; bob pulls it tagged 'read'.
    _share(alice, pid, bob_id, "read")
    cursor = 0
    pulled = _sync(bob, since=cursor)
    assert next(p for p in pulled["projects"] if p["id"] == pid)["role"] == "read"
    cursor = pulled["seq"]

    # A role change re-stamps the project so it reaches bob with the new role.
    client.patch(
        f"/projects/{pid}/shares/{bob_id}", json={"role": "read-write"}, headers=_auth(alice)
    )
    after = _sync(bob, since=cursor)
    assert next(p for p in after["projects"] if p["id"] == pid)["role"] == "read-write"


def test_revocation_signals_client_to_drop_project():
    alice = _admin()
    bob, bob_id = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")
    _share(alice, pid, bob_id, "read")

    # Bob now sees it.
    assert pid in [p["id"] for p in _sync(bob, since=0)["projects"]]

    # Alice revokes; Bob's next sync (declaring he still caches pid) is told to drop it.
    client.delete(f"/projects/{pid}/shares/{bob_id}", headers=_auth(alice))
    after = _sync(bob, since=0, known=[pid])
    assert pid in after["removed_projects"]
    assert pid not in [p["id"] for p in after["projects"]]


# --- push permission --------------------------------------------------------


def test_read_only_member_push_is_dropped():
    alice = _admin()
    bob, bob_id = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")
    bid = _make_bucket(alice, pid, "To Do")
    _share(alice, pid, bob_id, "read")

    # Bob (read) tries to push a new card via sync — server must drop it.
    _sync(bob, since=0, cards=[_card_payload(pid, bid, "c-bob", "sneaky", "2030-01-01T00:00:00+00:00")])

    # Alice never sees Bob's card.
    alices = _sync(alice, since=0)
    assert "c-bob" not in [c["id"] for c in alices["cards"]]


def test_read_write_member_push_is_accepted_but_not_structural():
    alice = _admin()
    bob, bob_id = _invited(alice, "bob")
    pid = _make_project(alice, "Alpha")
    bid = _make_bucket(alice, pid, "To Do")
    _share(alice, pid, bob_id, "read-write")

    ts = "2030-01-01T00:00:00+00:00"
    # A card push is accepted...
    _sync(bob, since=0, cards=[_card_payload(pid, bid, "c-ok", "real", ts)])
    # ...but a structural bucket push from a non-owner is dropped.
    _sync(
        bob,
        since=0,
        buckets=[{
            "id": "b-bob", "project_id": pid, "name": "Doing", "position": 1,
            "created_at": ts, "updated_at": ts, "deleted": False,
        }],
    )

    alices = _sync(alice, since=0)
    assert "c-ok" in [c["id"] for c in alices["cards"]]
    assert "b-bob" not in [b["id"] for b in alices["buckets"]]
