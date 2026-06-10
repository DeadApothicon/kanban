"""Hosted MCP server for the Kanban assistant API (streamable HTTP + OAuth).

AI clients (Cowork, Claude Code) connect to ``/mcp`` and authenticate via OAuth
2.1 — they sign in with the existing Kanban account (see oauth_provider.py). The
MCP SDK supplies the OAuth endpoints, metadata, PKCE, and bearer-token validation;
this module wires them up and exposes the board tools.

Once a request is authenticated, the tools call the backend ``/api/*`` using a
single **service API key** (KANBAN_API_KEY) — OAuth gates *who* may use the MCP
server; the service key is *how* it talks to the backend.

Config via environment:
    KANBAN_API_URL   backend base URL (http://backend:8000 inside the compose network)
    KANBAN_API_KEY   a kpm_ service key (mint once in the app: Account -> AI access)
    MCP_PUBLIC_URL   public base URL the clients reach, e.g. https://kanban.example.com
                     (no /mcp suffix). Default http://localhost:9000 for local dev.
    MCP_PORT         port to listen on (default 9000)
    MCP_OAUTH_DB     path to the OAuth state SQLite file (default oauth.db)
"""
from __future__ import annotations

import os

import httpx
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.fastmcp import FastMCP

from oauth_provider import KanbanOAuthProvider, make_login_routes

API_URL = os.environ.get("KANBAN_API_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.environ.get("KANBAN_API_KEY", "")
PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", "http://localhost:9000").rstrip("/")
MCP_PORT = int(os.environ.get("MCP_PORT", "9000"))
OAUTH_DB = os.environ.get("MCP_OAUTH_DB", "oauth.db")

provider = KanbanOAuthProvider(db_path=OAUTH_DB, public_url=PUBLIC_URL, backend_url=API_URL)

mcp = FastMCP(
    "kanban",
    stateless_http=True,
    json_response=True,
    auth_server_provider=provider,
    auth=AuthSettings(
        issuer_url=PUBLIC_URL,
        resource_server_url=f"{PUBLIC_URL}/mcp",
        client_registration_options=ClientRegistrationOptions(enabled=True),
    ),
)


def _backend(method: str, path: str, **kwargs) -> dict | list:
    if not API_KEY:
        raise RuntimeError("KANBAN_API_KEY is not configured on the MCP server.")
    with httpx.Client(
        base_url=API_URL, headers={"Authorization": f"Bearer {API_KEY}"}, timeout=15.0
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


# streamable_http_app() carries the OAuth routes + session-manager lifespan; we
# add the interactive login page used by the authorize step.
app = mcp.streamable_http_app()
for route in make_login_routes(provider):
    app.router.routes.append(route)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=MCP_PORT)
