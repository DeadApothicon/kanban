"""OAuth 2.1 authorization server for the Kanban MCP server.

Implements the MCP SDK's ``OAuthAuthorizationServerProvider`` protocol so AI
clients (Cowork, Claude Code) authenticate by signing in with the user's existing
Kanban account — the same single account used by the web app. The SDK supplies
the metadata / register / authorize / token / revoke endpoints, PKCE checks, and
bearer-token middleware; this module supplies the storage, token issuance, and the
login page.

Design notes (single-user, self-hosted):
  * State (registered clients, pending authorizations, codes, tokens) lives in a
    small SQLite file on a volume, so clients survive container restarts.
  * Tokens/codes are opaque random strings; only their SHA-256 hashes are stored.
  * The login step verifies credentials against the backend's existing
    ``POST /auth/login`` — no separate user store here. A successful sign-in is
    also the consent step.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time

import httpx
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

AUTH_CODE_TTL = 300          # 5 minutes
ACCESS_TOKEN_TTL = 3600      # 1 hour
REFRESH_TOKEN_TTL = 60 * 60 * 24 * 30  # 30 days
PENDING_TTL = 600            # 10 minutes to complete the login


def _now() -> int:
    return int(time.time())


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class _Store:
    """Tiny SQLite-backed store. A single lock keeps writes simple/serialised."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS clients (client_id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pending (txn TEXT PRIMARY KEY, params TEXT NOT NULL,
                    client_id TEXT NOT NULL, expires_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS codes (h TEXT PRIMARY KEY, data TEXT NOT NULL, expires_at INTEGER NOT NULL, jwt TEXT);
                CREATE TABLE IF NOT EXISTS access_tokens (h TEXT PRIMARY KEY, data TEXT NOT NULL, expires_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS refresh_tokens (h TEXT PRIMARY KEY, data TEXT NOT NULL, expires_at INTEGER NOT NULL, jwt TEXT);
                """
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def put(self, table: str, key_col: str, key: str, **cols) -> None:
        cols[key_col] = key
        names = ", ".join(cols)
        placeholders = ", ".join(["?"] * len(cols))
        updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c != key_col)
        with self._lock, self._conn() as c:
            c.execute(
                f"INSERT INTO {table} ({names}) VALUES ({placeholders}) "
                f"ON CONFLICT({key_col}) DO UPDATE SET {updates}",
                list(cols.values()),
            )

    def get(self, table: str, key_col: str, key: str) -> sqlite3.Row | None:
        with self._lock, self._conn() as c:
            return c.execute(f"SELECT * FROM {table} WHERE {key_col} = ?", (key,)).fetchone()

    def delete(self, table: str, key_col: str, key: str) -> None:
        with self._lock, self._conn() as c:
            c.execute(f"DELETE FROM {table} WHERE {key_col} = ?", (key,))


class KanbanOAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    def __init__(self, db_path: str, public_url: str, backend_url: str) -> None:
        self._store = _Store(db_path)
        self._public_url = public_url.rstrip("/")
        self._backend_url = backend_url.rstrip("/")
        self._resource = f"{self._public_url}/mcp"

    # --- clients (dynamic client registration) ------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        row = self._store.get("clients", "client_id", client_id)
        return OAuthClientInformationFull.model_validate_json(row["data"]) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self._store.put(
            "clients", "client_id", client_info.client_id, data=client_info.model_dump_json()
        )

    # --- authorization: hand off to our login page --------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Stash the request and redirect the browser to the Kanban login page."""
        txn = secrets.token_urlsafe(24)
        self._store.put(
            "pending", "txn", txn,
            params=params.model_dump_json(),
            client_id=client.client_id,
            expires_at=_now() + PENDING_TTL,
        )
        # Relative redirect — resolves against the public host the browser used,
        # so the server needs no knowledge of its own public URL.
        return f"/oauth-login?txn={txn}"

    # Called by the login route after the user authenticates successfully.
    # `backend_jwt` is the token from /auth/login; it's carried through to the
    # access token so tools call the backend as the signed-in user (no service key).
    def complete_login(self, txn: str, subject: str, backend_jwt: str) -> str:
        row = self._store.get("pending", "txn", txn)
        if row is None or row["expires_at"] < _now():
            raise ValueError("This sign-in request has expired. Start again from your AI client.")
        params = AuthorizationParams.model_validate_json(row["params"])
        self._store.delete("pending", "txn", txn)

        code = secrets.token_urlsafe(32)
        auth_code = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=_now() + AUTH_CODE_TTL,
            client_id=row["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=subject,
        )
        self._store.put(
            "codes", "h", _hash(code),
            data=auth_code.model_dump_json(), expires_at=auth_code.expires_at,
            jwt=backend_jwt,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def verify_credentials(self, username: str, password: str) -> str | None:
        """Return the backend JWT if the credentials are valid, else None."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self._backend_url}/auth/login",
                json={"username": username, "password": password},
            )
        return resp.json().get("token") if resp.status_code == 200 else None

    # --- authorization codes ------------------------------------------------

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        row = self._store.get("codes", "h", _hash(authorization_code))
        if row is None or row["expires_at"] < _now():
            return None
        code = AuthorizationCode.model_validate_json(row["data"])
        return code if code.client_id == client.client_id else None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        # Recover the backend JWT stored with the code, then consume the code.
        row = self._store.get("codes", "h", _hash(authorization_code.code))
        backend_jwt = row["jwt"] if row else None
        self._store.delete("codes", "h", _hash(authorization_code.code))
        return self._issue_tokens(
            client_id=client.client_id,
            scopes=authorization_code.scopes,
            resource=authorization_code.resource,
            subject=authorization_code.subject,
            backend_jwt=backend_jwt,
        )

    # --- tokens -------------------------------------------------------------

    def _issue_tokens(
        self, *, client_id: str, scopes: list[str], resource, subject, backend_jwt
    ) -> OAuthToken:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        access_rec = AccessToken(
            token=access, client_id=client_id, scopes=scopes,
            expires_at=_now() + ACCESS_TOKEN_TTL, resource=resource, subject=subject,
            # The signed-in user's backend JWT — read by the tools to call /api.
            claims={"backend_jwt": backend_jwt} if backend_jwt else {},
        )
        refresh_rec = RefreshToken(
            token=refresh, client_id=client_id, scopes=scopes,
            expires_at=_now() + REFRESH_TOKEN_TTL, subject=subject,
        )
        # Store without the raw secret (re-injected from the lookup key on load).
        self._store.put(
            "access_tokens", "h", _hash(access),
            data=access_rec.model_dump_json(), expires_at=access_rec.expires_at,
        )
        self._store.put(
            "refresh_tokens", "h", _hash(refresh),
            data=refresh_rec.model_dump_json(), expires_at=refresh_rec.expires_at,
            jwt=backend_jwt,
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_TTL,
            scope=" ".join(scopes) if scopes else None,
            refresh_token=refresh,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = self._store.get("access_tokens", "h", _hash(token))
        if row is None or row["expires_at"] < _now():
            return None
        return AccessToken.model_validate_json(row["data"])

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        row = self._store.get("refresh_tokens", "h", _hash(refresh_token))
        if row is None or row["expires_at"] < _now():
            return None
        rec = RefreshToken.model_validate_json(row["data"])
        return rec if rec.client_id == client.client_id else None

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        # Carry the backend JWT forward, then rotate the refresh token (OAuth 2.1
        # requirement for public clients).
        row = self._store.get("refresh_tokens", "h", _hash(refresh_token.token))
        backend_jwt = row["jwt"] if row else None
        self._store.delete("refresh_tokens", "h", _hash(refresh_token.token))
        return self._issue_tokens(
            client_id=client.client_id,
            scopes=scopes or refresh_token.scopes,
            resource=None,
            subject=refresh_token.subject,
            backend_jwt=backend_jwt,
        )

    async def revoke_token(self, token) -> None:
        raw = getattr(token, "token", None)
        if raw:
            self._store.delete("access_tokens", "h", _hash(raw))
            self._store.delete("refresh_tokens", "h", _hash(raw))


# --- login page -------------------------------------------------------------

from starlette.requests import Request  # noqa: E402
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402
from starlette.types import ASGIApp, Receive, Scope, Send  # noqa: E402

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in — Kanban</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ font-family: system-ui, sans-serif; background: #0f1116; color: #e6e8ee;
    display: grid; place-items: center; min-height: 100vh; margin: 0; }}
  .card {{ width: min(360px, 92vw); background: #171a22; border: 1px solid #262b36;
    border-radius: 14px; padding: 1.6rem 1.5rem; }}
  h1 {{ font-size: 1.15rem; margin: 0 0 .3rem; }}
  p.sub {{ margin: 0 0 1.2rem; color: #9aa3b2; font-size: .88rem; line-height: 1.4; }}
  label {{ display: block; font-size: .8rem; color: #9aa3b2; margin: .7rem 0 .25rem; }}
  input {{ width: 100%; box-sizing: border-box; padding: .55rem .65rem; border-radius: 9px;
    border: 1px solid #2c3240; background: #0f1116; color: inherit; font-size: .95rem; }}
  button {{ width: 100%; margin-top: 1.1rem; padding: .6rem; border: 0; border-radius: 9px;
    background: #5b6dfa; color: #fff; font-weight: 600; font-size: .95rem; cursor: pointer; }}
  .err {{ color: #ff7a7a; font-size: .82rem; margin-top: .8rem; }}
  .who {{ color: #9aa3b2; font-size: .78rem; margin-top: 1rem; word-break: break-all; }}
</style></head>
<body><form class="card" method="post" action="/oauth-login">
  <h1>Connect to your Kanban board</h1>
  <p class="sub">Sign in with your Kanban account to let
    <strong>{client}</strong> read and update your board.</p>
  <input type="hidden" name="txn" value="{txn}">
  <label for="u">Username</label>
  <input id="u" name="username" autocomplete="username" autofocus required>
  <label for="p">Password</label>
  <input id="p" name="password" type="password" autocomplete="current-password" required>
  <button type="submit">Sign in &amp; allow</button>
  {error}
</form></body></html>"""


def make_login_routes(provider: KanbanOAuthProvider) -> list[Route]:
    """Starlette routes for the interactive sign-in step of the authorize flow."""

    def render(txn: str, client: str = "an AI assistant", error: str = "") -> HTMLResponse:
        err_html = f'<p class="err">{error}</p>' if error else ""
        return HTMLResponse(_PAGE.format(txn=txn, client=client, error=err_html))

    async def login_get(request: Request) -> HTMLResponse:
        txn = request.query_params.get("txn", "")
        if not txn:
            return HTMLResponse("Missing sign-in request.", status_code=400)
        return render(txn)

    async def login_post(request: Request) -> HTMLResponse | RedirectResponse:
        form = await request.form()
        txn = str(form.get("txn", ""))
        username = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        if not txn:
            return HTMLResponse("Missing sign-in request.", status_code=400)
        backend_jwt = await provider.verify_credentials(username, password)
        if not backend_jwt:
            return render(txn, error="Invalid username or password.")
        try:
            redirect_url = provider.complete_login(txn, subject=username, backend_jwt=backend_jwt)
        except ValueError as e:
            return render(txn, error=str(e))
        return RedirectResponse(redirect_url, status_code=302)

    return [Route("/oauth-login", login_get, methods=["GET"]),
            Route("/oauth-login", login_post, methods=["POST"])]


# --- public-URL auto-detection + OAuth metadata -----------------------------

# Paths whose (static) SDK metadata handlers we replace with request-derived ones.
METADATA_PATHS = {
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
}


def _public_base(get_header, override: str | None) -> str:
    """Derive the public base URL (scheme://host, no path). An explicit override
    wins; otherwise use the reverse proxy's forwarded headers (Caddy sets these),
    falling back to the Host header."""
    if override:
        return override.rstrip("/")
    proto = get_header("x-forwarded-proto")
    host = get_header("x-forwarded-host") or get_header("host")
    if host:
        proto = (proto.split(",")[0].strip() if proto else "http")
        host = host.split(",")[0].strip()
        return f"{proto}://{host}"
    return "http://localhost:9000"


def make_metadata_routes(override: str | None = None) -> list[Route]:
    """OAuth metadata documents, built per-request from the public base URL so
    the deployment needs no configured public URL."""

    async def as_metadata(request: Request) -> JSONResponse:
        base = _public_base(request.headers.get, override)
        return JSONResponse({
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
            "scopes_supported": [],
        })

    async def pr_metadata(request: Request) -> JSONResponse:
        base = _public_base(request.headers.get, override)
        return JSONResponse({
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
        })

    return [
        Route("/.well-known/oauth-authorization-server", as_metadata, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource", pr_metadata, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource/mcp", pr_metadata, methods=["GET"]),
    ]


class ResourceMetadataMiddleware:
    """Rewrite the `WWW-Authenticate` header on 401s so its `resource_metadata`
    points at the request-derived public URL (the SDK would use a static one)."""

    def __init__(self, app: ASGIApp, override: str | None = None) -> None:
        self.app = app
        self.override = override

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers") or []}
        base = _public_base(headers.get, self.override)
        rm = f"{base}/.well-known/oauth-protected-resource/mcp"

        async def send_wrap(message) -> None:
            if message["type"] == "http.response.start" and message["status"] == 401:
                hdrs = [
                    (k, v) for k, v in message.get("headers", [])
                    if k.lower() != b"www-authenticate"
                ]
                hdrs.append((
                    b"www-authenticate",
                    f'Bearer error="invalid_token", '
                    f'error_description="Authentication required", '
                    f'resource_metadata="{rm}"'.encode(),
                ))
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_wrap)
