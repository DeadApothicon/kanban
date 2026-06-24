"""Push + pull reconciliation with entity-level last-write-wins.

Each table is upserted independently. On conflict we compare the incoming
`updated_at` against the stored one and keep the newer (string ISO-8601
timestamps compare lexicographically, which is correct for UTC `Z` stamps).
Every accepted write gets a fresh server-wide `seq`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import current_seq, next_seq, write_transaction
from .models import SyncRequest

# Column lists per table (excluding seq, which the server owns).
_PROJECT_COLS = ["id", "name", "position", "created_at", "updated_at", "deleted"]
_BUCKET_COLS = ["id", "project_id", "name", "position", "created_at", "updated_at", "deleted"]
_CARD_COLS = [
    "id", "bucket_id", "project_id", "position", "title", "notes",
    "priority", "due_date", "tags", "created_at", "updated_at", "deleted",
]


def _newer(incoming_updated: str, existing_updated: str) -> bool:
    """LWW: incoming wins iff strictly newer. Ties keep the existing row."""
    return incoming_updated > existing_updated


def _upsert(conn: sqlite3.Connection, table: str, cols: list[str], row: dict[str, Any]) -> None:
    existing = conn.execute(
        f"SELECT updated_at FROM {table} WHERE id = ?", (row["id"],)
    ).fetchone()

    if existing is not None and not _newer(row["updated_at"], existing["updated_at"]):
        return  # stale write — keep what we have

    seq = next_seq(conn)
    values = [row[c] for c in cols] + [seq]
    placeholders = ", ".join(["?"] * (len(cols) + 1))
    col_list = ", ".join(cols + ["seq"])
    update_assignments = ", ".join(f"{c}=excluded.{c}" for c in cols + ["seq"])
    conn.execute(
        f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) "
        f"ON CONFLICT(id) DO UPDATE SET {update_assignments}",
        values,
    )


def _project_to_row(p) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "position": p.position,
        "created_at": p.created_at, "updated_at": p.updated_at,
        "deleted": 1 if p.deleted else 0,
    }


def _bucket_to_row(b) -> dict[str, Any]:
    return {
        "id": b.id, "project_id": b.project_id, "name": b.name, "position": b.position,
        "created_at": b.created_at, "updated_at": b.updated_at,
        "deleted": 1 if b.deleted else 0,
    }


def _card_to_row(c) -> dict[str, Any]:
    return {
        "id": c.id, "bucket_id": c.bucket_id, "project_id": c.project_id,
        "position": c.position, "title": c.title, "notes": c.notes,
        "priority": c.priority, "due_date": c.due_date,
        "tags": json.dumps(c.tags or []),
        "created_at": c.created_at, "updated_at": c.updated_at,
        "deleted": 1 if c.deleted else 0,
    }


def _serialize_project(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"], "name": r["name"], "position": r["position"],
        "created_at": r["created_at"], "updated_at": r["updated_at"],
        "deleted": bool(r["deleted"]),
    }


def _serialize_bucket(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"], "project_id": r["project_id"], "name": r["name"],
        "position": r["position"], "created_at": r["created_at"],
        "updated_at": r["updated_at"], "deleted": bool(r["deleted"]),
    }


def _serialize_card(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"], "bucket_id": r["bucket_id"], "project_id": r["project_id"],
        "position": r["position"], "title": r["title"], "notes": r["notes"],
        "priority": r["priority"], "due_date": r["due_date"],
        "tags": json.loads(r["tags"] or "[]"),
        # Read-only: server-owned, set only by the assistant API. Kept out of
        # _CARD_COLS so client sync writes never overwrite it.
        "origin": r["origin"],
        "created_at": r["created_at"], "updated_at": r["updated_at"],
        "deleted": bool(r["deleted"]),
    }


# --- per-project authorization (Phase 2 scoping) ---------------------------
#
# Roles ordered by power. Duplicated from auth.PROJECT_ROLES to avoid a circular
# import (auth re-stamps project rows on share and would otherwise import sync).
_ROLE_RANK = {"read": 0, "read-write": 1, "owner": 2}


def _write_level(conn: sqlite3.Connection, user_id: str | None, project_id: str) -> str | None:
    """The caller's write capability on a project, leniently:

    A project with no owner (`owner_id IS NULL`) — legacy data, or anything the
    assistant API created before Chunk 7 scopes keys to a user — is treated as
    world-writable so it keeps syncing to the single user's PWA. Orphan
    references (no such project row) are likewise open."""
    if user_id is None:  # API-key caller — unscoped until Chunk 7
        return "owner"
    proj = conn.execute("SELECT owner_id FROM projects WHERE id = ?", (project_id,)).fetchone()
    if proj is None or proj["owner_id"] is None:
        return "owner"
    if proj["owner_id"] == user_id:
        return "owner"
    m = conn.execute(
        "SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()
    return m["role"] if m else None


def _allows(level: str | None, minimum: str) -> bool:
    return level is not None and _ROLE_RANK[level] >= _ROLE_RANK[minimum]


def _can_read(conn: sqlite3.Connection, user_id: str | None, project_id: str) -> bool:
    if user_id is None:
        return True
    proj = conn.execute("SELECT owner_id FROM projects WHERE id = ?", (project_id,)).fetchone()
    if proj is None or proj["owner_id"] is None:
        return True
    if proj["owner_id"] == user_id:
        return True
    return conn.execute(
        "SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone() is not None


# Pull predicate: a project is visible if it's unowned (legacy/AI) or owned by /
# shared with the caller. Child rows are visible if their project is visible, or
# if the project row doesn't exist at all (orphan test/legacy data).
_PROJECT_VISIBLE = (
    "(owner_id IS NULL OR owner_id = ? "
    "OR id IN (SELECT project_id FROM project_members WHERE user_id = ?))"
)


def _child_visible(table: str) -> str:
    return (
        f"(NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = {table}.project_id) "
        f"OR EXISTS (SELECT 1 FROM projects p WHERE p.id = {table}.project_id AND ("
        f"p.owner_id IS NULL OR p.owner_id = ? "
        f"OR p.id IN (SELECT project_id FROM project_members WHERE user_id = ?))))"
    )


def apply_sync(req: SyncRequest, principal: Any = None) -> dict[str, Any]:
    """Run push then pull in a single serialised transaction, scoped to the
    caller's accessible projects. `principal` is the authenticated caller;
    None / an API-key caller is unscoped (sees everything)."""
    # The scoping key. None => unscoped (an unscoped legacy API key), which the
    # helpers below treat as "see everything".
    user_id: str | None = principal.user_id if principal is not None else None

    with write_transaction() as conn:
        # --- PUSH (server-side permission enforcement) ---
        for p in req.projects:
            existing = conn.execute(
                "SELECT owner_id FROM projects WHERE id = ?", (p.id,)
            ).fetchone()
            if existing is None:
                # New project: the pusher becomes its owner (unowned for API keys).
                _upsert(conn, "projects", _PROJECT_COLS, _project_to_row(p))
                if user_id is not None:
                    conn.execute(
                        "UPDATE projects SET owner_id = ? WHERE id = ?", (user_id, p.id)
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO project_members (project_id, user_id, "
                        "role, created_at, updated_at) VALUES (?, ?, 'owner', ?, ?)",
                        (p.id, user_id, p.updated_at, p.updated_at),
                    )
            elif _allows(_write_level(conn, user_id, p.id), "owner"):
                _upsert(conn, "projects", _PROJECT_COLS, _project_to_row(p))
            # else: not the owner — drop the unauthorized project write.

        for b in req.buckets:
            # Bucket create/rename/reorder/delete are structural → owner only.
            if _allows(_write_level(conn, user_id, b.project_id), "owner"):
                _upsert(conn, "buckets", _BUCKET_COLS, _bucket_to_row(b))

        for c in req.cards:
            if _allows(_write_level(conn, user_id, c.project_id), "read-write"):
                _upsert(conn, "cards", _CARD_COLS, _card_to_row(c))

        # --- PULL --- everything strictly newer than the cursor, scoped.
        since = req.last_seen_seq
        if user_id is None:
            proj_rows = conn.execute(
                "SELECT * FROM projects WHERE seq > ? ORDER BY seq", (since,)
            ).fetchall()
            bucket_rows = conn.execute(
                "SELECT * FROM buckets WHERE seq > ? ORDER BY seq", (since,)
            ).fetchall()
            card_rows = conn.execute(
                "SELECT * FROM cards WHERE seq > ? ORDER BY seq", (since,)
            ).fetchall()
        else:
            proj_rows = conn.execute(
                f"SELECT * FROM projects WHERE seq > ? AND {_PROJECT_VISIBLE} ORDER BY seq",
                (since, user_id, user_id),
            ).fetchall()
            bucket_rows = conn.execute(
                f"SELECT * FROM buckets WHERE seq > ? AND {_child_visible('buckets')} "
                "ORDER BY seq",
                (since, user_id, user_id),
            ).fetchall()
            card_rows = conn.execute(
                f"SELECT * FROM cards WHERE seq > ? AND {_child_visible('cards')} ORDER BY seq",
                (since, user_id, user_id),
            ).fetchall()

        # --- REVOCATION --- tell the client which of its known projects it can
        # no longer see, so it can drop the locally cached rows.
        removed = [
            pid for pid in (req.known_project_ids or []) if not _can_read(conn, user_id, pid)
        ]

        # Tag each pulled project with the caller's role so the offline client
        # can render personal/shared groups and gate permission-aware controls.
        def _proj(r: sqlite3.Row) -> dict[str, Any]:
            d = _serialize_project(r)
            d["role"] = _write_level(conn, user_id, r["id"])
            return d

        return {
            "seq": current_seq(conn),
            "projects": [_proj(r) for r in proj_rows],
            "buckets": [_serialize_bucket(r) for r in bucket_rows],
            "cards": [_serialize_card(r) for r in card_rows],
            "removed_projects": removed,
        }
