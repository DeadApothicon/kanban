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


def apply_sync(req: SyncRequest) -> dict[str, Any]:
    """Run push then pull in a single serialised transaction."""
    with write_transaction() as conn:
        # --- PUSH ---
        for p in req.projects:
            _upsert(conn, "projects", _PROJECT_COLS, _project_to_row(p))
        for b in req.buckets:
            _upsert(conn, "buckets", _BUCKET_COLS, _bucket_to_row(b))
        for c in req.cards:
            _upsert(conn, "cards", _CARD_COLS, _card_to_row(c))

        # --- PULL --- everything strictly newer than the client's cursor.
        since = req.last_seen_seq
        projects = [
            _serialize_project(r)
            for r in conn.execute(
                "SELECT * FROM projects WHERE seq > ? ORDER BY seq", (since,)
            )
        ]
        buckets = [
            _serialize_bucket(r)
            for r in conn.execute(
                "SELECT * FROM buckets WHERE seq > ? ORDER BY seq", (since,)
            )
        ]
        cards = [
            _serialize_card(r)
            for r in conn.execute(
                "SELECT * FROM cards WHERE seq > ? ORDER BY seq", (since,)
            )
        ]

        return {
            "seq": current_seq(conn),
            "projects": projects,
            "buckets": buckets,
            "cards": cards,
        }
