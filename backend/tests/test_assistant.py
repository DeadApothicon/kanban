"""Tests for the AI assistant API: API-key auth, CRUD, and write guardrails."""
from __future__ import annotations

import os
import tempfile

# Configure env BEFORE importing the app.
_tmpdir = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmpdir, "assistant.db")
os.environ["JWT_SECRET"] = "test-secret"

from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def _api_key() -> str:
    _, plaintext = auth.create_api_key("test")
    return plaintext


def _jwt() -> str:
    """A logged-in human's JWT (sets up the account once if needed)."""
    if not client.get("/auth/status").json()["configured"]:
        client.post("/auth/setup", json={"username": "jack", "password": "supersecret"})
    return client.post(
        "/auth/login", json={"username": "jack", "password": "supersecret"}
    ).json()["token"]


def _auth(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


_seed_counter = 0


def _seed_user_card(key: str) -> dict:
    """Create a project, bucket, and a *user-origin* card by pushing through /sync
    (the path the UI uses), so we can assert the assistant can't edit/delete it.
    Uses a unique project name + id refs so repeated seeds don't collide."""
    global _seed_counter
    _seed_counter += 1
    n = _seed_counter
    project = client.post(
        "/api/projects", json={"name": f"Kanban-{n}"}, headers=_auth(key)
    ).json()
    bucket = client.post(
        "/api/buckets", json={"project": project["id"], "name": "Queued"}, headers=_auth(key)
    ).json()
    card_id = f"user-card-{n}"
    user_card = {
        "id": card_id, "bucket_id": bucket["id"], "project_id": project["id"],
        "position": 0, "title": "User task", "notes": "mine", "priority": "none",
        "due_date": None, "tags": [],
        "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
        "deleted": False,
    }
    r = client.post("/sync", json={"last_seen_seq": 0, "cards": [user_card]}, headers=_auth(key))
    assert r.status_code == 200
    return {"project": project, "bucket": bucket, "user_card_id": card_id}


# --- auth -------------------------------------------------------------------


def test_api_requires_auth():
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects", headers=_auth("kpm_garbage")).status_code == 401


def test_api_key_accepted_and_revocable():
    key_id, plaintext = auth.create_api_key("revoke-me")
    assert client.get("/api/projects", headers=_auth(plaintext)).status_code == 200
    assert auth.revoke_api_key(key_id) is True
    assert client.get("/api/projects", headers=_auth(plaintext)).status_code == 401


def test_key_management_is_jwt_only():
    jwt = _jwt()
    # Human (JWT) can mint a key and gets the plaintext exactly once.
    r = client.post("/auth/api-keys", json={"name": "ui"}, headers=_auth(jwt))
    assert r.status_code == 201
    minted = r.json()
    assert minted["key"].startswith("kpm_")

    # It shows up in the list (without the secret) and can be revoked.
    listed = client.get("/auth/api-keys", headers=_auth(jwt)).json()["keys"]
    assert any(k["id"] == minted["id"] for k in listed)
    assert all("key" not in k for k in listed)
    assert client.delete(f"/auth/api-keys/{minted['id']}", headers=_auth(jwt)).status_code == 200

    # An API key must NOT be able to mint or list keys (privilege escalation guard).
    api_key = _api_key()
    assert client.post("/auth/api-keys", json={"name": "x"}, headers=_auth(api_key)).status_code == 403
    assert client.get("/auth/api-keys", headers=_auth(api_key)).status_code == 403


# --- create + read ----------------------------------------------------------


def test_create_project_bucket_card_marks_ai_origin():
    key = _api_key()
    client.post("/api/projects", json={"name": "Alpha"}, headers=_auth(key))
    client.post("/api/buckets", json={"project": "Alpha", "name": "Todo"}, headers=_auth(key))
    r = client.post(
        "/api/cards",
        json={"project": "Alpha", "bucket": "Todo", "title": "AI task", "notes": "n"},
        headers=_auth(key),
    )
    assert r.status_code == 201
    card = r.json()
    assert card["origin"] == "ai"
    assert card["title"] == "AI task"

    # Readable via get_project filtered to the bucket.
    proj = client.get("/api/projects/Alpha", params={"bucket": "Todo"}, headers=_auth(key)).json()
    titles = [c["title"] for b in proj["buckets"] for c in b["cards"]]
    assert "AI task" in titles


def test_name_resolution_ambiguous_conflicts():
    key = _api_key()
    client.post("/api/projects", json={"name": "Dup"}, headers=_auth(key))
    client.post("/api/projects", json={"name": "Dup"}, headers=_auth(key))
    r = client.get("/api/projects/Dup", headers=_auth(key))
    assert r.status_code == 409


def test_unknown_project_404():
    key = _api_key()
    assert client.get("/api/projects/nope-nope", headers=_auth(key)).status_code == 404


# --- write guardrails -------------------------------------------------------


def test_move_user_card_allowed():
    key = _api_key()
    seed = _seed_user_card(key)
    client.post(
        "/api/buckets", json={"project": seed["project"]["id"], "name": "In Progress"},
        headers=_auth(key),
    )
    r = client.post(
        f"/api/cards/{seed['user_card_id']}/move",
        json={"to_bucket": "In Progress"},
        headers=_auth(key),
    )
    assert r.status_code == 200
    moved = r.json()
    assert moved["origin"] == "user"  # still the user's card
    # bucket changed
    assert moved["bucket_id"] != seed["bucket"]["id"]


def test_edit_and_delete_user_card_forbidden():
    key = _api_key()
    seed = _seed_user_card(key)
    cid = seed["user_card_id"]
    assert client.patch(f"/api/cards/{cid}", json={"title": "hacked"}, headers=_auth(key)).status_code == 403
    assert client.delete(f"/api/cards/{cid}", headers=_auth(key)).status_code == 403


def test_edit_and_delete_ai_card_allowed():
    key = _api_key()
    client.post("/api/projects", json={"name": "Beta"}, headers=_auth(key))
    client.post("/api/buckets", json={"project": "Beta", "name": "Col"}, headers=_auth(key))
    card = client.post(
        "/api/cards", json={"project": "Beta", "bucket": "Col", "title": "draft"},
        headers=_auth(key),
    ).json()
    cid = card["id"]

    edited = client.patch(f"/api/cards/{cid}", json={"title": "final"}, headers=_auth(key))
    assert edited.status_code == 200
    assert edited.json()["title"] == "final"

    assert client.delete(f"/api/cards/{cid}", headers=_auth(key)).status_code == 200
    # Soft-deleted: no longer readable.
    assert client.get(f"/api/cards/{cid}", headers=_auth(key)).status_code == 404
