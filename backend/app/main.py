"""FastAPI entrypoint: health, auth, and the sync endpoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from .auth import (
    AccountExistsError,
    create_account,
    is_configured,
    issue_token,
    require_auth,
    verify_login,
)
from .config import settings
from .db import init_db
from .models import (
    AuthStatus,
    LoginRequest,
    LoginResponse,
    SetupRequest,
    SyncRequest,
    SyncResponse,
)
from .sync import apply_sync


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Personal Kanban PM", version="1.0.0", lifespan=lifespan)

# Ensure the schema exists even when the app is imported without the lifespan
# being driven (e.g. some test harnesses). init_db is idempotent.
init_db()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/auth/status", response_model=AuthStatus)
def auth_status() -> AuthStatus:
    """Tells the client whether first-run setup is still needed."""
    return AuthStatus(configured=is_configured())


@app.post("/auth/setup", response_model=LoginResponse)
def setup(body: SetupRequest) -> LoginResponse:
    """First-run only: create the single account and return a session token."""
    try:
        create_account(body.username, body.password)
    except AccountExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account already exists"
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return LoginResponse(token=issue_token(body.username.strip()), username=body.username.strip())


@app.post("/auth/login", response_model=LoginResponse)
def login(body: LoginRequest) -> LoginResponse:
    if not verify_login(body.username, body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )
    return LoginResponse(token=issue_token(body.username.strip()), username=body.username.strip())


@app.get("/auth/check")
def auth_check(_: str = Depends(require_auth)) -> dict[str, bool]:
    """Cheap protected endpoint to validate a token (used by tests/clients)."""
    return {"ok": True}


@app.post("/sync", response_model=SyncResponse)
def sync(req: SyncRequest, _: str = Depends(require_auth)) -> SyncResponse:
    result = apply_sync(req)
    return SyncResponse(**result)
