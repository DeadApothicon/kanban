"""Hosted MCP server for the Kanban assistant API (streamable HTTP transport).

Runs as its own small service (its `mcp`/Starlette deps are deliberately kept out
of the FastAPI backend, whose pinned Starlette is older). Caddy routes ``/mcp`` to
it; AI clients connect with::

    claude mcp add --transport http kanban https://<host>/mcp \
        --header "Authorization: Bearer kpm_..."

Auth is **passed through**: the caller's API key (from the Authorization header)
is forwarded to the backend ``/api/*`` endpoints, which validate it. This server
holds no secret of its own and is fully stateless.

Config via environment:
    KANBAN_API_URL   backend base URL (default http://localhost:8000;
                     http://backend:8000 inside the docker network)
    MCP_PORT         port to listen on (default 9000)
"""
from __future__ import annotations

import contextvars
import os

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

API_URL = os.environ.get("KANBAN_API_URL", "http://localhost:8000").rstrip("/")
MCP_PORT = int(os.environ.get("MCP_PORT", "9000"))
API_KEY_PREFIX = "kpm_"

# Per-request API key, set by the auth middleware and read by the tools.
_current_key: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kanban_api_key", default=None
)

mcp = FastMCP("kanban", stateless_http=True, json_response=True)


def _backend(method: str, path: str, **kwargs) -> dict | list:
    key = _current_key.get()
    if not key:
        raise RuntimeError("No API key in request context.")
    with httpx.Client(
        base_url=API_URL, headers={"Authorization": f"Bearer {key}"}, timeout=15.0
    ) as client:
        resp = client.request(method, path, **kwargs)
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = resp.text
        raise RuntimeError(f"{resp.status_code}: {detail}")
    return resp.json()


# --- reads ------------------------------------------------------------------


@mcp.tool()
def list_projects() -> dict:
    """List all Kanban projects with their bucket names. Start here to discover
    what projects and buckets exist before reading or writing."""
    return _backend("GET", "/api/projects")


@mcp.tool()
def get_project(project: str, bucket: str | None = None) -> dict:
    """Read a project by name or id, including its buckets and the cards in each.
    Pass `bucket` (name or id) to return only that bucket's cards — e.g. the
    tasks in 'queued' when building a brief."""
    params = {"bucket": bucket} if bucket else None
    return _backend("GET", f"/api/projects/{project}", params=params)


@mcp.tool()
def get_card(card_id: str) -> dict:
    """Read a single card's full details (title, notes, priority, due date, tags,
    bucket, project, origin) by its id."""
    return _backend("GET", f"/api/cards/{card_id}")


# --- writes -----------------------------------------------------------------


@mcp.tool()
def create_project(name: str) -> dict:
    """Create a new project. Only call this when the user explicitly asks to
    create a project."""
    return _backend("POST", "/api/projects", json={"name": name})


@mcp.tool()
def create_bucket(project: str, name: str, position: int | None = None) -> dict:
    """Create a new bucket (column) in a project. Only call this when the user
    explicitly asks to create a bucket."""
    body: dict = {"project": project, "name": name}
    if position is not None:
        body["position"] = position
    return _backend("POST", "/api/buckets", json=body)


@mcp.tool()
def create_card(
    project: str,
    bucket: str,
    title: str,
    notes: str = "",
    priority: str = "none",
    due_date: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Create a new card in a project's bucket. The card is marked as
    assistant-created (origin='ai'), so it can later be edited or deleted by the
    assistant. `priority` is one of none|low|medium|high."""
    body = {
        "project": project, "bucket": bucket, "title": title, "notes": notes,
        "priority": priority, "due_date": due_date, "tags": tags or [],
    }
    return _backend("POST", "/api/cards", json=body)


@mcp.tool()
def move_card(card_id: str, to_bucket: str) -> dict:
    """Move a card to a different bucket within its project (by bucket name or
    id). Allowed for any card, including user-created ones — e.g. moving a
    'queued' task to 'in progress' once it's been handled."""
    return _backend("POST", f"/api/cards/{card_id}/move", json={"to_bucket": to_bucket})


@mcp.tool()
def edit_card(
    card_id: str,
    title: str | None = None,
    notes: str | None = None,
    priority: str | None = None,
    due_date: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Edit the content of an assistant-created card. Only fields you pass are
    changed. NOTE: this only works on cards the assistant created (origin='ai');
    editing a user-created card returns a 403 error."""
    body: dict = {}
    if title is not None:
        body["title"] = title
    if notes is not None:
        body["notes"] = notes
    if priority is not None:
        body["priority"] = priority
    if due_date is not None:
        body["due_date"] = due_date
    if tags is not None:
        body["tags"] = tags
    return _backend("PATCH", f"/api/cards/{card_id}", json=body)


@mcp.tool()
def delete_card(card_id: str) -> dict:
    """Delete an assistant-created card. NOTE: only works on cards the assistant
    created (origin='ai'); deleting a user-created card returns a 403 error."""
    return _backend("DELETE", f"/api/cards/{card_id}")


# --- auth passthrough middleware -------------------------------------------


class ApiKeyMiddleware:
    """Pure-ASGI middleware: require a `kpm_` bearer key and stash it in a
    contextvar for the tools. Pure ASGI (not BaseHTTPMiddleware) so the
    contextvar reliably propagates into the request handler."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        auth = headers.get(b"authorization", b"").decode()
        token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        if not token.startswith(API_KEY_PREFIX):
            await JSONResponse(
                {"error": "Missing or invalid API key. Provide an "
                          "'Authorization: Bearer kpm_...' header."},
                status_code=401,
            )(scope, receive, send)
            return
        reset = _current_key.set(token)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_key.reset(reset)


# streamable_http_app() carries the session-manager lifespan; wrapping it in a
# pure-ASGI middleware preserves that lifespan (non-http scopes pass straight
# through).
app = ApiKeyMiddleware(mcp.streamable_http_app())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=MCP_PORT)
