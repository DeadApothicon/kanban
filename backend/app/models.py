"""Pydantic models for sync payloads.

`model_config` allows unknown fields so the server tolerates future client
fields gracefully (per Chunk 3). Entity models mirror the data model; all
sync-relevant fields are optional on input because the client is the source of
truth and may send partial-but-valid rows.
"""
from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field

_TOLERANT = ConfigDict(extra="ignore")


class Project(BaseModel):
    model_config = _TOLERANT
    id: str
    name: str = ""
    position: int = 0
    created_at: str
    updated_at: str
    deleted: bool = False


class Bucket(BaseModel):
    model_config = _TOLERANT
    id: str
    project_id: str
    name: str = ""
    position: int = 0
    created_at: str
    updated_at: str
    deleted: bool = False


class Card(BaseModel):
    model_config = _TOLERANT
    id: str
    bucket_id: str
    project_id: str
    position: int = 0
    title: str = ""
    notes: str = ""
    priority: str = "none"
    due_date: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    created_at: str
    updated_at: str
    deleted: bool = False


# --- multi-user entities (Phase 2) -----------------------------------------


class User(BaseModel):
    """A user account. `password_hash` is intentionally never exposed here."""

    model_config = _TOLERANT
    id: str
    username: str
    role: str = "user"  # 'admin' | 'user'
    disabled: bool = False
    created_at: str
    updated_at: str


class Invite(BaseModel):
    model_config = _TOLERANT
    id: str
    role: str = "user"
    created_by: Optional[str] = None
    created_at: str
    expires_at: Optional[str] = None
    accepted_at: Optional[str] = None
    accepted_by: Optional[str] = None


class ProjectMember(BaseModel):
    model_config = _TOLERANT
    project_id: str
    user_id: str
    role: str = "read"  # 'owner' | 'read-write' | 'read'
    created_at: str
    updated_at: str


class SyncRequest(BaseModel):
    model_config = _TOLERANT
    last_seen_seq: int = 0
    projects: List[Project] = Field(default_factory=list)
    buckets: List[Bucket] = Field(default_factory=list)
    cards: List[Card] = Field(default_factory=list)
    # Project ids the client currently has cached, so the server can report
    # which are no longer accessible (revoked/unshared) for local cleanup.
    known_project_ids: List[str] = Field(default_factory=list)


class SyncResponse(BaseModel):
    seq: int
    projects: List[dict[str, Any]]
    buckets: List[dict[str, Any]]
    cards: List[dict[str, Any]]
    # Projects the client should drop from its local cache (access lost).
    removed_projects: List[str] = Field(default_factory=list)


# --- assistant API (AI read/write) -----------------------------------------


class CreateProjectRequest(BaseModel):
    name: str


class CreateBucketRequest(BaseModel):
    project: str  # id or name
    name: str
    position: Optional[int] = None


class CreateCardRequest(BaseModel):
    project: str  # id or name
    bucket: str   # id or name
    title: str
    notes: str = ""
    priority: str = "none"
    due_date: Optional[str] = None
    tags: List[str] = Field(default_factory=list)


class MoveCardRequest(BaseModel):
    to_bucket: str  # id or name (resolved within the card's project)


class EditCardRequest(BaseModel):
    """All fields optional — only provided fields are changed."""

    title: Optional[str] = None
    notes: Optional[str] = None
    priority: Optional[str] = None
    due_date: Optional[str] = None
    tags: Optional[List[str]] = None


class ApiKeyCreateRequest(BaseModel):
    name: str = "AI assistant"


class AuthStatus(BaseModel):
    configured: bool


class SetupRequest(BaseModel):
    username: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    username: str
    role: str = "user"


# --- Phase 2 auth: invites, password, admin user management -----------------


class InviteCreateRequest(BaseModel):
    role: str = "user"  # 'admin' | 'user'
    expires_in_days: Optional[int] = None


class InviteInfo(BaseModel):
    """Public view of a pending invite (no token echoed back)."""

    id: str
    role: str
    expires_at: Optional[str] = None


class AcceptInviteRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class AdminUserUpdate(BaseModel):
    """Admin edit of another user. Only provided fields change."""

    role: Optional[str] = None
    disabled: Optional[bool] = None


class ResetPasswordRequest(BaseModel):
    new_password: str


# --- project sharing (Phase 2) ---------------------------------------------


class ShareCreateRequest(BaseModel):
    user_id: str
    role: str = "read"  # 'owner' | 'read-write' | 'read'


class ShareUpdateRequest(BaseModel):
    role: str
