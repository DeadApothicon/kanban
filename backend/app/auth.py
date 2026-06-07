"""Single-user account auth: first-run setup, argon2 hashing, JWT sessions.

The account (username + password hash) lives in the DB and is created once via
the setup flow. The token-signing secret is taken from JWT_SECRET if provided,
otherwise generated and persisted in `settings` so sessions survive restarts.
"""
from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import connection, write_transaction

_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


class AccountExistsError(Exception):
    """Raised when setup is attempted but an account already exists."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- account management ----------------------------------------------------


def is_configured() -> bool:
    with connection() as conn:
        return conn.execute("SELECT 1 FROM account WHERE id = 1").fetchone() is not None


def get_username() -> str | None:
    with connection() as conn:
        row = conn.execute("SELECT username FROM account WHERE id = 1").fetchone()
        return row["username"] if row else None


def create_account(username: str, password: str) -> None:
    """Create the single account. Fails if one already exists (first-run only)."""
    username = username.strip()
    if not username:
        raise ValueError("Username is required")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")

    with write_transaction() as conn:
        if conn.execute("SELECT 1 FROM account WHERE id = 1").fetchone():
            raise AccountExistsError()
        ts = _now_iso()
        conn.execute(
            "INSERT INTO account (id, username, password_hash, created_at, updated_at) "
            "VALUES (1, ?, ?, ?, ?)",
            (username, _ph.hash(password), ts, ts),
        )


def verify_login(username: str, password: str) -> bool:
    with connection() as conn:
        row = conn.execute(
            "SELECT username, password_hash FROM account WHERE id = 1"
        ).fetchone()
    if not row or row["username"] != username.strip():
        return False
    try:
        return _ph.verify(row["password_hash"], password)
    except VerifyMismatchError:
        return False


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


def issue_token(username: str) -> str:
    now = int(time.time())
    payload = {"sub": username, "iat": now, "exp": now + settings.TOKEN_TTL_SECONDS}
    return jwt.encode(payload, _get_jwt_secret(), algorithm=settings.JWT_ALG)


def _decode(token: str) -> dict:
    return jwt.decode(token, _get_jwt_secret(), algorithms=[settings.JWT_ALG])


def require_auth(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """FastAPI dependency guarding protected routes."""
    if creds is None or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = _decode(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload.get("sub", "owner")
