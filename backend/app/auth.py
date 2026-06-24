"""Single-user account auth: first-run setup, argon2 hashing, JWT sessions.

The account (username + password hash) lives in the DB and is created once via
the setup flow. The token-signing secret is taken from JWT_SECRET if provided,
otherwise generated and persisted in `settings` so sessions survive restarts.
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import connection, next_seq, write_transaction

_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


class AccountExistsError(Exception):
    """Raised when setup is attempted but an account already exists."""


class LastAdminError(Exception):
    """Raised when an action would remove the final active (enabled) admin."""


class InviteError(Exception):
    """Raised when an invite is missing, already used, or expired."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- users / accounts ------------------------------------------------------
#
# Phase 2 makes `users` the source of truth for auth (the legacy single-user
# `account` row was migrated into it as an 'admin' in Chunk 3). Login, setup and
# sessions all resolve against `users` from here on.

VALID_ROLES = {"admin", "user"}


def _user_public(row: sqlite3.Row) -> dict:
    """User dict safe to return over the API — never includes the password hash."""
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "disabled": bool(row["disabled"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def is_configured() -> bool:
    """Configured once at least one user exists (i.e. first-run setup is done)."""
    with connection() as conn:
        return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def get_user_by_username(username: str) -> sqlite3.Row | None:
    with connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE username = ?", (username.strip(),)
        ).fetchone()


def get_user_by_id(user_id: str) -> sqlite3.Row | None:
    with connection() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def list_users() -> list[dict]:
    with connection() as conn:
        return [
            _user_public(r)
            for r in conn.execute("SELECT * FROM users ORDER BY created_at")
        ]


def _validate_credentials(username: str, password: str) -> str:
    username = username.strip()
    if not username:
        raise ValueError("Username is required")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    return username


def _insert_user(conn: sqlite3.Connection, username: str, password: str, role: str) -> dict:
    """Insert a user inside an existing transaction. Caller validates inputs."""
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise ValueError("Username already taken")
    uid = str(uuid.uuid4())
    ts = _now_iso()
    conn.execute(
        "INSERT INTO users (id, username, password_hash, role, disabled, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
        (uid, username, _ph.hash(password), role, ts, ts),
    )
    return _user_public(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())


def create_user(username: str, password: str, role: str = "user") -> dict:
    username = _validate_credentials(username, password)
    if role not in VALID_ROLES:
        raise ValueError("Invalid role")
    with write_transaction() as conn:
        return _insert_user(conn, username, password, role)


def create_account(username: str, password: str) -> dict:
    """First-run setup: create the initial admin user. Fails if any user exists."""
    if is_configured():
        raise AccountExistsError()
    return create_user(username, password, role="admin")


def verify_login(username: str, password: str) -> sqlite3.Row | None:
    """Return the user row on success, else None. Disabled users cannot log in."""
    row = get_user_by_username(username)
    if row is None or row["disabled"]:
        return None
    try:
        _ph.verify(row["password_hash"], password)
    except VerifyMismatchError:
        return None
    return row


# --- password management ---------------------------------------------------


def set_user_password(user_id: str, password: str) -> None:
    """Admin reset / unconditional set of a user's password."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    with write_transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
            raise KeyError(user_id)
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (_ph.hash(password), _now_iso(), user_id),
        )


def change_password(user_id: str, current_password: str, new_password: str) -> None:
    """Self-service change: the current password must match."""
    if len(new_password) < 8:
        raise ValueError("Password must be at least 8 characters")
    row = get_user_by_id(user_id)
    if row is None:
        raise KeyError(user_id)
    try:
        _ph.verify(row["password_hash"], current_password)
    except VerifyMismatchError:
        raise PermissionError("Current password is incorrect")
    set_user_password(user_id, new_password)


# --- admin user management -------------------------------------------------


def _active_admin_count(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND disabled = 0"
    ).fetchone()["c"]


def update_user(
    user_id: str, *, role: str | None = None, disabled: bool | None = None
) -> dict:
    if role is not None and role not in VALID_ROLES:
        raise ValueError("Invalid role")
    with write_transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise KeyError(user_id)
        new_role = role if role is not None else row["role"]
        new_disabled = int(disabled) if disabled is not None else row["disabled"]
        was_active_admin = row["role"] == "admin" and not row["disabled"]
        will_be_active_admin = new_role == "admin" and not new_disabled
        if was_active_admin and not will_be_active_admin and _active_admin_count(conn) <= 1:
            raise LastAdminError()
        conn.execute(
            "UPDATE users SET role = ?, disabled = ?, updated_at = ? WHERE id = ?",
            (new_role, new_disabled, _now_iso(), user_id),
        )
        return _user_public(
            conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        )


def delete_user(user_id: str) -> bool:
    """Hard-delete a user (and their memberships). Owned projects' owner_id is
    left dangling — ownership transfer is handled by the Chunk 5 sharing work."""
    with write_transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return False
        if row["role"] == "admin" and not row["disabled"] and _active_admin_count(conn) <= 1:
            raise LastAdminError()
        conn.execute("DELETE FROM project_members WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return True


# --- invites (link-based, no email) ----------------------------------------


def create_invite(
    role: str = "user",
    created_by: str | None = None,
    expires_in_days: int | None = None,
) -> dict:
    """Mint a one-time invite. Returns the plaintext token once; only its hash
    is stored. The caller builds the user-facing link from the token."""
    if role not in VALID_ROLES:
        raise ValueError("Invalid role")
    token = secrets.token_urlsafe(32)
    invite_id = str(uuid.uuid4())
    expires_at = None
    if expires_in_days is not None:
        expires_at = (
            datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        ).isoformat()
    with write_transaction() as conn:
        conn.execute(
            "INSERT INTO invites (id, token_hash, role, created_by, created_at, "
            "expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (invite_id, _hash_key(token), role, created_by, _now_iso(), expires_at),
        )
    return {"id": invite_id, "token": token, "role": role, "expires_at": expires_at}


def _invite_row(conn: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM invites WHERE token_hash = ?", (_hash_key(token),)
    ).fetchone()


def _check_invite_valid(row: sqlite3.Row | None) -> None:
    if row is None:
        raise InviteError("Invalid invite")
    if row["accepted_at"]:
        raise InviteError("Invite already used")
    if row["expires_at"] and row["expires_at"] < _now_iso():
        raise InviteError("Invite expired")


def get_invite(token: str) -> dict:
    """Return public invite info if the token is valid, else raise InviteError."""
    with connection() as conn:
        row = _invite_row(conn, token)
        _check_invite_valid(row)
        return {"id": row["id"], "role": row["role"], "expires_at": row["expires_at"]}


def accept_invite(token: str, username: str, password: str) -> dict:
    """Atomically create a user from a valid invite and mark it consumed."""
    username = _validate_credentials(username, password)
    with write_transaction() as conn:
        row = _invite_row(conn, token)
        _check_invite_valid(row)
        user = _insert_user(conn, username, password, row["role"])
        conn.execute(
            "UPDATE invites SET accepted_at = ?, accepted_by = ? WHERE id = ?",
            (_now_iso(), user["id"], row["id"]),
        )
        return user


# --- API keys (machine / AI access) ----------------------------------------

# Plaintext keys carry this prefix so require_auth can route a credential to the
# API-key path vs. the JWT path without a decode attempt.
API_KEY_PREFIX = "kpm_"


def _hash_key(plaintext: str) -> str:
    """Keys are high-entropy random tokens, so a fast SHA-256 is sufficient
    (and avoids argon2's deliberate cost on every authenticated request)."""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def create_api_key(name: str, user_id: str | None = None) -> tuple[str, str]:
    """Mint a new API key owned by `user_id`. Returns (id, plaintext). The
    plaintext is shown once and never recoverable — only its hash is stored.
    A key with no user_id is unscoped (legacy / CLI use)."""
    key_id = str(uuid.uuid4())
    plaintext = API_KEY_PREFIX + secrets.token_urlsafe(32)
    with write_transaction() as conn:
        conn.execute(
            "INSERT INTO api_keys (id, name, key_hash, user_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (key_id, name.strip(), _hash_key(plaintext), user_id, _now_iso()),
        )
    return key_id, plaintext


def verify_api_key(plaintext: str) -> tuple[str, str | None] | None:
    """Return (name, user_id) if the plaintext matches a live key, else None.
    `user_id` is None for an unscoped key. Stamps last_used_at for observability."""
    if not plaintext.startswith(API_KEY_PREFIX):
        return None
    key_hash = _hash_key(plaintext)
    with write_transaction() as conn:
        row = conn.execute(
            "SELECT id, name, user_id, revoked FROM api_keys WHERE key_hash = ?", (key_hash,)
        ).fetchone()
        if row is None or row["revoked"]:
            return None
        conn.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE id = ?", (_now_iso(), row["id"])
        )
        return (row["name"] or "api-key", row["user_id"])


def list_api_keys() -> list[dict]:
    with connection() as conn:
        return [
            {
                "id": r["id"], "name": r["name"], "created_at": r["created_at"],
                "last_used_at": r["last_used_at"], "revoked": bool(r["revoked"]),
            }
            for r in conn.execute(
                "SELECT id, name, created_at, last_used_at, revoked FROM api_keys "
                "ORDER BY created_at"
            )
        ]


def revoke_api_key(key_id: str) -> bool:
    with write_transaction() as conn:
        cur = conn.execute("UPDATE api_keys SET revoked = 1 WHERE id = ?", (key_id,))
        return cur.rowcount > 0


# --- project authorization & sharing ---------------------------------------
#
# Per-project roles, ordered by power. `read` < `read-write` < `owner`.
PROJECT_ROLES = {"read": 0, "read-write": 1, "owner": 2}


def effective_role(principal: "Principal", project_id: str) -> str | None:
    """The caller's effective role on a project, or None if they have no access.

    An API key scoped to a user resolves exactly like that user. A key with no
    owning user (legacy / CLI) stays unscoped with full access. The project's
    `owner_id` is authoritative for ownership; `project_members` carries shares."""
    if principal.is_api_key and principal.user_id is None:
        return "owner"
    if principal.user_id is None:
        return None
    with connection() as conn:
        proj = conn.execute(
            "SELECT owner_id FROM projects WHERE id = ? AND deleted = 0", (project_id,)
        ).fetchone()
        if proj is None:
            return None
        if proj["owner_id"] == principal.user_id:
            return "owner"
        row = conn.execute(
            "SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
            (project_id, principal.user_id),
        ).fetchone()
        return row["role"] if row else None


def has_project_role(principal: "Principal", project_id: str, minimum: str) -> bool:
    role = effective_role(principal, project_id)
    return role is not None and PROJECT_ROLES[role] >= PROJECT_ROLES[minimum]


def accessible_project_ids(principal: "Principal") -> set[str] | None:
    """Ids of projects the caller can access, or None meaning 'all' (an unscoped
    legacy API key)."""
    if principal.is_api_key and principal.user_id is None:
        return None
    if principal.user_id is None:
        return set()
    with connection() as conn:
        ids = {
            r["id"]
            for r in conn.execute(
                "SELECT id FROM projects WHERE owner_id = ? AND deleted = 0",
                (principal.user_id,),
            )
        }
        ids |= {
            r["project_id"]
            for r in conn.execute(
                "SELECT project_id FROM project_members WHERE user_id = ?",
                (principal.user_id,),
            )
        }
    return ids


def list_project_members(project_id: str) -> list[dict]:
    with connection() as conn:
        proj = conn.execute(
            "SELECT owner_id FROM projects WHERE id = ? AND deleted = 0", (project_id,)
        ).fetchone()
        if proj is None:
            raise KeyError(project_id)
        rows = conn.execute(
            "SELECT pm.user_id, pm.role, u.username FROM project_members pm "
            "JOIN users u ON u.id = pm.user_id WHERE pm.project_id = ? "
            "ORDER BY u.username",
            (project_id,),
        ).fetchall()
        return [
            {
                "user_id": r["user_id"],
                "username": r["username"],
                "role": r["role"],
                "is_owner": r["user_id"] == proj["owner_id"],
            }
            for r in rows
        ]


def set_project_member(project_id: str, user_id: str, role: str) -> dict:
    """Add or change a member's role. Raises KeyError (no project), LookupError
    (no user) or ValueError (bad role / targeting the owner)."""
    if role not in PROJECT_ROLES:
        raise ValueError("Invalid role")
    with write_transaction() as conn:
        proj = conn.execute(
            "SELECT owner_id FROM projects WHERE id = ? AND deleted = 0", (project_id,)
        ).fetchone()
        if proj is None:
            raise KeyError(project_id)
        user = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise LookupError(user_id)
        if user_id == proj["owner_id"]:
            raise ValueError("The project owner's role cannot be changed")
        ts = _now_iso()
        if conn.execute(
            "SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone():
            conn.execute(
                "UPDATE project_members SET role = ?, updated_at = ? "
                "WHERE project_id = ? AND user_id = ?",
                (role, ts, project_id, user_id),
            )
        else:
            conn.execute(
                "INSERT INTO project_members (project_id, user_id, role, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?)",
                (project_id, user_id, role, ts, ts),
            )
        # Re-stamp the project so members re-pull it: a new member's cursor is
        # already past the old seq, and a role change must reach the member whose
        # per-project `role` is computed server-side at pull time.
        _restamp_project_rows(conn, project_id)
        return {
            "user_id": user_id,
            "username": user["username"],
            "role": role,
            "is_owner": False,
        }


def _restamp_project_rows(conn: sqlite3.Connection, project_id: str) -> None:
    """Assign fresh seq values to a project and all its buckets/cards so members
    with an older cursor re-pull them. Runs inside the caller's write txn."""
    for table, col in (("projects", "id"), ("buckets", "project_id"), ("cards", "project_id")):
        ids = [r["id"] for r in conn.execute(
            f"SELECT id FROM {table} WHERE {col} = ?", (project_id,)
        ).fetchall()]
        for row_id in ids:
            conn.execute(f"UPDATE {table} SET seq = ? WHERE id = ?", (next_seq(conn), row_id))


def remove_project_member(project_id: str, user_id: str) -> bool:
    """Revoke a member. Raises KeyError (no project) / ValueError (owner)."""
    with write_transaction() as conn:
        proj = conn.execute(
            "SELECT owner_id FROM projects WHERE id = ? AND deleted = 0", (project_id,)
        ).fetchone()
        if proj is None:
            raise KeyError(project_id)
        if user_id == proj["owner_id"]:
            raise ValueError("The project owner cannot be removed")
        cur = conn.execute(
            "DELETE FROM project_members WHERE project_id = ? AND user_id = ?",
            (project_id, user_id),
        )
        return cur.rowcount > 0


# --- token signing ---------------------------------------------------------

_jwt_secret_cache: str | None = None


def _get_jwt_secret() -> str:
    """Return the signing secret: env override, else a persisted generated one."""
    global _jwt_secret_cache
    if _jwt_secret_cache:
        return _jwt_secret_cache
    if settings.JWT_SECRET:
        _jwt_secret_cache = settings.JWT_SECRET
        return _jwt_secret_cache
    with write_transaction() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'jwt_secret'").fetchone()
        if row:
            _jwt_secret_cache = row["value"]
        else:
            _jwt_secret_cache = secrets.token_hex(32)
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('jwt_secret', ?)",
                (_jwt_secret_cache,),
            )
    return _jwt_secret_cache


@dataclass
class Principal:
    """The authenticated caller. JWT callers carry a user_id + role; API-key
    callers (assistant/MCP) have no user yet and role 'api' until Chunk 7."""

    user_id: str | None
    username: str
    role: str
    is_api_key: bool = False


def issue_token(user: dict | sqlite3.Row) -> str:
    """Sign a session token carrying the user's id + role."""
    now = int(time.time())
    payload = {
        "sub": user["id"],
        "uid": user["id"],
        "username": user["username"],
        "role": user["role"],
        "iat": now,
        "exp": now + settings.TOKEN_TTL_SECONDS,
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=settings.JWT_ALG)


def _decode(token: str) -> dict:
    return jwt.decode(token, _get_jwt_secret(), algorithms=[settings.JWT_ALG])


def _jwt_principal(token: str) -> Principal:
    """Decode a session token and re-check the user, so disabling or deleting a
    user takes effect immediately rather than waiting for token expiry."""
    payload = _decode(token)
    uid = payload.get("uid") or payload.get("sub")
    row = get_user_by_id(uid) if uid else None
    if row is None or row["disabled"]:
        raise jwt.InvalidTokenError("User no longer valid")
    return Principal(
        user_id=row["id"], username=row["username"], role=row["role"], is_api_key=False
    )


def _missing() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing bearer token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _invalid() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_auth(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    """FastAPI dependency guarding protected routes. Accepts a JWT or API key."""
    if creds is None or not creds.credentials:
        raise _missing()
    # API keys (used by the assistant API / MCP server) are routed by prefix.
    if creds.credentials.startswith(API_KEY_PREFIX):
        verified = verify_api_key(creds.credentials)
        if verified is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        name, key_user_id = verified
        role = "api"
        if key_user_id is not None:
            # A user-scoped key inherits that user's role and dies with them.
            user = get_user_by_id(key_user_id)
            if user is None or user["disabled"]:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="The user behind this API key is disabled or removed",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            role = user["role"]
        return Principal(user_id=key_user_id, username=name, role=role, is_api_key=True)
    try:
        return _jwt_principal(creds.credentials)
    except jwt.PyJWTError:
        raise _invalid()


def require_jwt(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    """Like require_auth but rejects API keys — for endpoints only the logged-in
    human (UI) may use, e.g. minting API keys or managing users. Prevents an
    assistant API key from escalating."""
    if creds is None or not creds.credentials:
        raise _missing()
    if creds.credentials.startswith(API_KEY_PREFIX):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API keys cannot be used here. Use the web UI (signed in).",
        )
    try:
        return _jwt_principal(creds.credentials)
    except jwt.PyJWTError:
        raise _invalid()


def require_admin(principal: Principal = Depends(require_jwt)) -> Principal:
    """Guard installation-admin-only routes (user management, invites)."""
    if principal.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required"
        )
    return principal
