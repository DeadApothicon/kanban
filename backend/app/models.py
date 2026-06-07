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


class SyncRequest(BaseModel):
    model_config = _TOLERANT
    last_seen_seq: int = 0
    projects: List[Project] = Field(default_factory=list)
    buckets: List[Bucket] = Field(default_factory=list)
    cards: List[Card] = Field(default_factory=list)


class SyncResponse(BaseModel):
    seq: int
    projects: List[dict[str, Any]]
    buckets: List[dict[str, Any]]
    cards: List[dict[str, Any]]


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
