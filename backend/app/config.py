"""Environment-driven configuration."""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Runtime config, all overridable via environment variables."""

    # Path to the SQLite database file.
    DB_PATH: str = os.environ.get("DB_PATH", "data/kanban.db")

    # The account (username + password) is created via the first-run setup flow
    # in the UI and stored in the DB — no password env var is needed.

    # Optional override for the token-signing secret. If unset, the server
    # generates one on first run and persists it in the DB, so sessions survive
    # restarts and the homelab deploy needs zero secret configuration.
    JWT_SECRET: str | None = os.environ.get("JWT_SECRET") or None
    JWT_ALG: str = "HS256"
    # Long-lived so the PWA opens without re-auth (offline-first). Default ~1 year.
    TOKEN_TTL_SECONDS: int = int(os.environ.get("TOKEN_TTL_SECONDS", str(60 * 60 * 24 * 365)))

    # CORS origins for the frontend (comma-separated). "*" allowed for dev.
    CORS_ORIGINS: list[str] = [
        o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()
    ]


settings = Settings()
