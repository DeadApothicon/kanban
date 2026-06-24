"""Assistant API: a constrained read/write surface for AI models.

Mounted under ``/api`` and guarded by :func:`require_auth` (which accepts either
the UI's JWT or a dedicated API key). Every write goes through the same
``write_transaction()`` + ``next_seq()`` machinery as ``/sync``, so changes get a
server ``seq`` and are pulled into the PWA on its next sync — no extra plumbing.

Guardrails (enforced here, server-side):
  * Cards created via this API are stamped ``origin='ai'``.
  * Any card may be *moved* between buckets (bucket change only).
  * Only ``origin='ai'`` cards may have their content edited or be deleted;
    touching a user card returns 403.
"""
from __future__ import annotations

import json
import sqlite3
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from .auth import (
    PROJECT_ROLES,
    Principal,
    _now_iso,
    accessible_project_ids,
    effective_role,
    require_auth,
)
from .db import connection, next_seq, write_transaction
from .models import (
    CreateBucketRequest,
    CreateCardRequest,
    CreateProjectRequest,
    EditCardRequest,
    MoveCardRequest,
)
from .sync import _serialize_bucket, _serialize_card, _serialize_project

router = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])


def _require_role(principal: Principal, project_id: str, minimum: str) -> None:
    """Authorize a project action. 404 (not 403) when the caller has no access,
    so non-members can't probe which projects exist. API-key callers currently
    pass everything (scoped to a user in Chunk 7)."""
    role = effective_role(principal, project_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such project")
    if PROJECT_ROLES[role] < PROJECT_ROLES[minimum]:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"This action requires '{minimum}' access to the project",
        )


# --- name / id resolution ---------------------------------------------------


def _resolve(conn: sqlite3.Connection, table: str, ref: str, *, scope_sql: str = "",
             scope_args: tuple = (), label: str = "entity") -> sqlite3.Row:
    """Resolve a reference to a single live row: exact id first, else a
    case-insensitive name match within an optional scope. Ambiguous name → 409,
    no match → 404."""
    row = conn.execute(
        f"SELECT * FROM {table} WHERE id = ? AND deleted = 0", (ref,)
    ).fetchone()
    if row is not None:
        return row
    matches = conn.execute(
        f"SELECT * FROM {table} WHERE deleted = 0 AND lower(name) = lower(?) {scope_sql}",
        (ref, *scope_args),
    ).fetchall()
    if not matches:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {label} matching {ref!r}")
    if len(matches) > 1:
        ids = [m["id"] for m in matches]
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ambiguous {label} {ref!r} matches {len(matches)} rows: {ids}. "
            "Use the id instead.",
        )
    return matches[0]


def _resolve_project(
    conn: sqlite3.Connection, ref: str, accessible: set[str] | None = None
) -> sqlite3.Row:
    """Resolve a project by id or unique name, restricted to the caller's
    `accessible` projects (None = unscoped). Ambiguity is judged within scope, so
    a name that collides with another user's project still resolves cleanly."""
    def in_scope(pid: str) -> bool:
        return accessible is None or pid in accessible

    row = conn.execute(
        "SELECT * FROM projects WHERE id = ? AND deleted = 0", (ref,)
    ).fetchone()
    if row is not None and in_scope(row["id"]):
        return row
    matches = [
        m
        for m in conn.execute(
            "SELECT * FROM projects WHERE deleted = 0 AND lower(name) = lower(?)", (ref,)
        ).fetchall()
        if in_scope(m["id"])
    ]
    if not matches:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No project matching {ref!r}")
    if len(matches) > 1:
        ids = [m["id"] for m in matches]
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ambiguous project {ref!r} matches {len(matches)} rows: {ids}. "
            "Use the id instead.",
        )
    return matches[0]


def _resolve_bucket(conn: sqlite3.Connection, project_id: str, ref: str) -> sqlite3.Row:
    return _resolve(
        conn, "buckets", ref,
        scope_sql="AND project_id = ?", scope_args=(project_id,), label="bucket",
    )


def _next_position(conn: sqlite3.Connection, table: str, scope_col: str, scope_id: str) -> int:
    row = conn.execute(
        f"SELECT COALESCE(MAX(position), -1) AS m FROM {table} "
        f"WHERE {scope_col} = ? AND deleted = 0",
        (scope_id,),
    ).fetchone()
    return int(row["m"]) + 1


def _card_by_id(conn: sqlite3.Connection, card_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM cards WHERE id = ? AND deleted = 0", (card_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No card with id {card_id!r}")
    return row


def _guard_ai_card(row: sqlite3.Row) -> None:
    if row["origin"] != "ai":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This card was created by the user; the assistant may move it but "
            "may not edit its content or delete it.",
        )


# --- reads ------------------------------------------------------------------


@router.get("/projects")
def list_projects(principal: Principal = Depends(require_auth)) -> dict:
    """List the caller's projects, each tagged with their role and whether it's
    shared (someone else owns it) vs. personal (they own it)."""
    allowed = accessible_project_ids(principal)  # None => all (API key)
    with connection() as conn:
        projects = conn.execute(
            "SELECT * FROM projects WHERE deleted = 0 ORDER BY position"
        ).fetchall()
        out = []
        for p in projects:
            if allowed is not None and p["id"] not in allowed:
                continue
            buckets = conn.execute(
                "SELECT name FROM buckets WHERE project_id = ? AND deleted = 0 "
                "ORDER BY position",
                (p["id"],),
            ).fetchall()
            item = _serialize_project(p)
            item["buckets"] = [b["name"] for b in buckets]
            role = effective_role(principal, p["id"])
            item["role"] = role
            item["shared"] = role != "owner"
            out.append(item)
        return {"projects": out}


@router.get("/projects/{ref}")
def get_project(
    ref: str,
    bucket: str | None = Query(default=None),
    principal: Principal = Depends(require_auth),
) -> dict:
    """Project detail with its buckets and cards. ``?bucket=`` filters to one
    bucket — e.g. the tasks in 'queued' for building a brief."""
    with connection() as conn:
        project = _resolve_project(conn, ref, accessible_project_ids(principal))
        pid = project["id"]
        _require_role(principal, pid, "read")
        bucket_rows = conn.execute(
            "SELECT * FROM buckets WHERE project_id = ? AND deleted = 0 ORDER BY position",
            (pid,),
        ).fetchall()
        if bucket is not None:
            wanted = _resolve_bucket(conn, pid, bucket)
            bucket_rows = [b for b in bucket_rows if b["id"] == wanted["id"]]

        buckets_out = []
        for b in bucket_rows:
            cards = conn.execute(
                "SELECT * FROM cards WHERE bucket_id = ? AND deleted = 0 ORDER BY position",
                (b["id"],),
            ).fetchall()
            entry = _serialize_bucket(b)
            entry["cards"] = [_serialize_card(c) for c in cards]
            buckets_out.append(entry)

        result = _serialize_project(project)
        result["buckets"] = buckets_out
        return result


@router.get("/cards/{card_id}")
def get_card(card_id: str, principal: Principal = Depends(require_auth)) -> dict:
    with connection() as conn:
        card = _card_by_id(conn, card_id)
        _require_role(principal, card["project_id"], "read")
        out = _serialize_card(card)
        bucket = conn.execute(
            "SELECT name FROM buckets WHERE id = ?", (card["bucket_id"],)
        ).fetchone()
        project = conn.execute(
            "SELECT name FROM projects WHERE id = ?", (card["project_id"],)
        ).fetchone()
        out["bucket_name"] = bucket["name"] if bucket else None
        out["project_name"] = project["name"] if project else None
        return out


# --- writes -----------------------------------------------------------------


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    body: CreateProjectRequest, principal: Principal = Depends(require_auth)
) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Project name is required")
    # JWT callers own what they create; API-key callers leave it unowned for now.
    owner_id = principal.user_id
    with write_transaction() as conn:
        ts = _now_iso()
        pid = str(uuid.uuid4())
        # Projects have no parent scope, so compute the trailing position directly.
        row = conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS m FROM projects WHERE deleted = 0"
        ).fetchone()
        position = int(row["m"]) + 1
        conn.execute(
            "INSERT INTO projects (id, name, position, owner_id, created_at, updated_at, "
            "deleted, seq) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (pid, name, position, owner_id, ts, ts, next_seq(conn)),
        )
        if owner_id:
            conn.execute(
                "INSERT INTO project_members (project_id, user_id, role, created_at, "
                "updated_at) VALUES (?, ?, 'owner', ?, ?)",
                (pid, owner_id, ts, ts),
            )
        return _serialize_project(conn.execute(
            "SELECT * FROM projects WHERE id = ?", (pid,)
        ).fetchone())


@router.post("/buckets", status_code=status.HTTP_201_CREATED)
def create_bucket(
    body: CreateBucketRequest, principal: Principal = Depends(require_auth)
) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Bucket name is required")
    accessible = accessible_project_ids(principal)
    with write_transaction() as conn:
        project = _resolve_project(conn, body.project, accessible)
        # Creating/altering buckets is a structural change — owner only.
        _require_role(principal, project["id"], "owner")
        ts = _now_iso()
        bid = str(uuid.uuid4())
        position = (
            body.position
            if body.position is not None
            else _next_position(conn, "buckets", "project_id", project["id"])
        )
        conn.execute(
            "INSERT INTO buckets (id, project_id, name, position, created_at, updated_at, "
            "deleted, seq) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (bid, project["id"], name, position, ts, ts, next_seq(conn)),
        )
        return _serialize_bucket(conn.execute(
            "SELECT * FROM buckets WHERE id = ?", (bid,)
        ).fetchone())


@router.post("/cards", status_code=status.HTTP_201_CREATED)
def create_card(
    body: CreateCardRequest, principal: Principal = Depends(require_auth)
) -> dict:
    title = body.title.strip()
    if not title:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Card title is required")
    accessible = accessible_project_ids(principal)
    with write_transaction() as conn:
        project = _resolve_project(conn, body.project, accessible)
        _require_role(principal, project["id"], "read-write")
        bucket = _resolve_bucket(conn, project["id"], body.bucket)
        ts = _now_iso()
        cid = str(uuid.uuid4())
        position = _next_position(conn, "cards", "bucket_id", bucket["id"])
        conn.execute(
            "INSERT INTO cards (id, bucket_id, project_id, position, title, notes, priority, "
            "due_date, tags, origin, created_at, updated_at, deleted, seq) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', ?, ?, 0, ?)",
            (
                cid, bucket["id"], project["id"], position, title, body.notes,
                body.priority, body.due_date, json.dumps(body.tags or []),
                ts, ts, next_seq(conn),
            ),
        )
        return _serialize_card(conn.execute(
            "SELECT * FROM cards WHERE id = ?", (cid,)
        ).fetchone())


@router.post("/cards/{card_id}/move")
def move_card(
    card_id: str, body: MoveCardRequest, principal: Principal = Depends(require_auth)
) -> dict:
    """Move a card to another bucket (within its project). Allowed on any card."""
    with write_transaction() as conn:
        card = _card_by_id(conn, card_id)
        _require_role(principal, card["project_id"], "read-write")
        bucket = _resolve_bucket(conn, card["project_id"], body.to_bucket)
        if bucket["id"] == card["bucket_id"]:
            return _serialize_card(card)  # no-op, avoid a spurious seq bump
        position = _next_position(conn, "cards", "bucket_id", bucket["id"])
        conn.execute(
            "UPDATE cards SET bucket_id = ?, position = ?, updated_at = ?, seq = ? "
            "WHERE id = ?",
            (bucket["id"], position, _now_iso(), next_seq(conn), card_id),
        )
        return _serialize_card(conn.execute(
            "SELECT * FROM cards WHERE id = ?", (card_id,)
        ).fetchone())


@router.patch("/cards/{card_id}")
def edit_card(
    card_id: str, body: EditCardRequest, principal: Principal = Depends(require_auth)
) -> dict:
    """Edit card content. Only permitted on assistant-created cards (403 otherwise)."""
    with write_transaction() as conn:
        card = _card_by_id(conn, card_id)
        _require_role(principal, card["project_id"], "read-write")
        _guard_ai_card(card)
        updates: list[str] = []
        params: list = []
        if body.title is not None:
            updates.append("title = ?")
            params.append(body.title)
        if body.notes is not None:
            updates.append("notes = ?")
            params.append(body.notes)
        if body.priority is not None:
            updates.append("priority = ?")
            params.append(body.priority)
        if body.due_date is not None:
            updates.append("due_date = ?")
            params.append(body.due_date)
        if body.tags is not None:
            updates.append("tags = ?")
            params.append(json.dumps(body.tags))
        if not updates:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No fields to update")
        updates += ["updated_at = ?", "seq = ?"]
        params += [_now_iso(), next_seq(conn), card_id]
        conn.execute(f"UPDATE cards SET {', '.join(updates)} WHERE id = ?", params)
        return _serialize_card(conn.execute(
            "SELECT * FROM cards WHERE id = ?", (card_id,)
        ).fetchone())


@router.delete("/cards/{card_id}")
def delete_card(card_id: str, principal: Principal = Depends(require_auth)) -> dict:
    """Soft-delete a card. Only permitted on assistant-created cards (403 otherwise)."""
    with write_transaction() as conn:
        card = _card_by_id(conn, card_id)
        _require_role(principal, card["project_id"], "read-write")
        _guard_ai_card(card)
        conn.execute(
            "UPDATE cards SET deleted = 1, updated_at = ?, seq = ? WHERE id = ?",
            (_now_iso(), next_seq(conn), card_id),
        )
        return {"id": card_id, "deleted": True}
