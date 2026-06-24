"""FastAPI entrypoint: health, auth, and the sync endpoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from .assistant import router as assistant_router
from .auth import (
    AccountExistsError,
    InviteError,
    LastAdminError,
    Principal,
    accept_invite,
    change_password,
    create_account,
    create_api_key,
    create_invite,
    delete_user,
    get_invite,
    is_configured,
    issue_token,
    list_api_keys,
    list_users,
    require_admin,
    require_auth,
    require_jwt,
    revoke_api_key,
    set_user_password,
    update_user,
    verify_login,
)
from .config import settings
from .db import init_db
from .models import (
    AcceptInviteRequest,
    AdminUserUpdate,
    ApiKeyCreateRequest,
    AuthStatus,
    ChangePasswordRequest,
    InviteCreateRequest,
    InviteInfo,
    LoginRequest,
    LoginResponse,
    ResetPasswordRequest,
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
    """First-run only: create the initial admin user and return a session token."""
    try:
        user = create_account(body.username, body.password)
    except AccountExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account already exists"
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return LoginResponse(token=issue_token(user), username=user["username"], role=user["role"])


@app.post("/auth/login", response_model=LoginResponse)
def login(body: LoginRequest) -> LoginResponse:
    user = verify_login(body.username, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )
    return LoginResponse(token=issue_token(user), username=user["username"], role=user["role"])


@app.get("/auth/check")
def auth_check(_: Principal = Depends(require_auth)) -> dict[str, bool]:
    """Cheap protected endpoint to validate a token (used by tests/clients)."""
    return {"ok": True}


@app.get("/auth/me")
def auth_me(principal: Principal = Depends(require_jwt)) -> dict:
    """Identity of the signed-in user (used by the UI to render role-aware nav)."""
    return {"id": principal.user_id, "username": principal.username, "role": principal.role}


@app.post("/auth/change-password")
def auth_change_password(
    body: ChangePasswordRequest, principal: Principal = Depends(require_jwt)
) -> dict[str, bool]:
    """Self-service password change; the current password must be correct."""
    try:
        change_password(principal.user_id, body.current_password, body.new_password)
    except PermissionError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Current password is incorrect"
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return {"ok": True}


# --- invites (admin-issued links; acceptance is public) ---------------------


@app.post("/admin/invites", status_code=status.HTTP_201_CREATED)
def admin_create_invite(
    body: InviteCreateRequest, principal: Principal = Depends(require_admin)
) -> dict:
    """Mint a one-time invite link. The token is returned once; share the link
    `/invite/<token>` with the new user (no email is sent)."""
    try:
        invite = create_invite(
            role=body.role,
            created_by=principal.user_id,
            expires_in_days=body.expires_in_days,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    invite["accept_path"] = f"/invite/{invite['token']}"
    return invite


@app.get("/auth/invite/{token}", response_model=InviteInfo)
def invite_info(token: str) -> InviteInfo:
    """Public: validate an invite link before showing the accept form."""
    try:
        info = get_invite(token)
    except InviteError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    return InviteInfo(**info)


@app.post("/auth/invite/{token}/accept", response_model=LoginResponse)
def invite_accept(token: str, body: AcceptInviteRequest) -> LoginResponse:
    """Public: create the account behind an invite and sign the new user in."""
    try:
        user = accept_invite(token, body.username, body.password)
    except InviteError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return LoginResponse(token=issue_token(user), username=user["username"], role=user["role"])


# --- admin user management (installation admins only) -----------------------


@app.get("/admin/users")
def admin_list_users(_: Principal = Depends(require_admin)) -> dict:
    return {"users": list_users()}


@app.patch("/admin/users/{user_id}")
def admin_update_user(
    user_id: str, body: AdminUserUpdate, _: Principal = Depends(require_admin)
) -> dict:
    try:
        return update_user(user_id, role=body.role, disabled=body.disabled)
    except KeyError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such user")
    except LastAdminError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the last active admin",
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@app.post("/admin/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: str, body: ResetPasswordRequest, _: Principal = Depends(require_admin)
) -> dict[str, bool]:
    try:
        set_user_password(user_id, body.new_password)
    except KeyError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such user")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return {"ok": True}


@app.delete("/admin/users/{user_id}")
def admin_delete_user(user_id: str, _: Principal = Depends(require_admin)) -> dict:
    try:
        deleted = delete_user(user_id)
    except LastAdminError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the last active admin",
        )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such user")
    return {"id": user_id, "deleted": True}


@app.post("/sync", response_model=SyncResponse)
def sync(req: SyncRequest, _: Principal = Depends(require_auth)) -> SyncResponse:
    result = apply_sync(req)
    return SyncResponse(**result)


# --- API key management (JWT-only: the signed-in human, not an API key) ------


@app.get("/auth/api-keys")
def api_keys_list(_: str = Depends(require_jwt)) -> dict:
    return {"keys": list_api_keys()}


@app.post("/auth/api-keys", status_code=status.HTTP_201_CREATED)
def api_keys_create(body: ApiKeyCreateRequest, _: str = Depends(require_jwt)) -> dict:
    key_id, plaintext = create_api_key(body.name)
    # `key` is returned exactly once and never stored in plaintext.
    return {"id": key_id, "name": body.name.strip(), "key": plaintext}


@app.delete("/auth/api-keys/{key_id}")
def api_keys_revoke(key_id: str, _: str = Depends(require_jwt)) -> dict:
    if not revoke_api_key(key_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such key")
    return {"id": key_id, "revoked": True}


# AI assistant read/write API (guarded by require_auth — JWT or API key).
app.include_router(assistant_router)
