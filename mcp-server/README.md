# Kanban MCP server (hosted, streamable HTTP + OAuth)

Exposes the Kanban **assistant API** to AI models (Cowork, Claude Code) as MCP
tools over streamable HTTP, so you can read and update the board in conversation
instead of copy-pasting between windows.

It runs as its own container in the stack (its `mcp`/Starlette dependencies are
deliberately isolated from the FastAPI backend). AI clients connect to `/mcp` and
**authenticate with OAuth 2.1** — they sign in with your existing Kanban account.
Once signed in, the server calls the backend `/api/*` with a **service key**.

## What the AI can do

| Tool | Action |
| --- | --- |
| `list_projects` | List projects + their bucket names |
| `get_project(project, bucket?)` | Read a project's buckets and cards; filter to one bucket |
| `get_card(card_id)` | Read one card's full details |
| `create_project(name)` | Create a project *(only when explicitly asked)* |
| `create_bucket(project, name)` | Create a bucket *(only when explicitly asked)* |
| `create_card(project, bucket, title, …)` | Add a card (marked `origin='ai'`) |
| `move_card(card_id, to_bucket)` | Move **any** card between buckets |
| `edit_card(card_id, …)` | Edit content — **AI-created cards only** |
| `delete_card(card_id)` | Delete — **AI-created cards only** |

Guardrails are enforced **server-side**: the assistant may move any card, but
editing the content of or deleting a *user-created* card returns a 403.

## How auth works

OAuth gates *who* may use the MCP server; once signed in, the server calls the
backend **as that user** (reusing the JWT from the sign-in) — no service key.

1. The client hits `/mcp` with no token → `401` pointing at the OAuth metadata.
2. It discovers the authorization server, registers (dynamic client registration),
   and opens a browser to `/authorize`.
3. The server shows a **sign-in page**; you enter your Kanban username/password
   (verified against the backend's `/auth/login`, which returns a JWT).
4. The client receives an access token (PKCE, short-lived + refresh); the backend
   JWT is stashed in it and reused for `/api/*` calls.

The public URL (OAuth issuer, endpoints) is derived per-request from the reverse
proxy's forwarded headers, so no public-URL config is needed. Registered clients
and tokens persist in a SQLite file on a volume, so you don't re-authorize after
every restart.

## Setup (Docker)

The `mcp` service is part of `docker-compose.yml`. **There's nothing to configure** —
`docker compose up -d --build` (or redeploy the Portainer stack), then add the
`/mcp` + OAuth routes to your host Caddy (see `deploy/Caddyfile.snippet`). If your
proxy doesn't forward `Host`/`X-Forwarded-*`, set `MCP_PUBLIC_URL=https://your-domain`
(no `/mcp`) as an override.

### Connect a client

**Claude Code** — no header needed; it runs the OAuth sign-in:

```bash
claude mcp add --transport http kanban https://kanban.example.com/mcp
# opens a browser → sign in with your Kanban account
```

**Cowork** — **Customize → Connectors → "+" → Add custom connector**, URL
`https://kanban.example.com/mcp`, **Add**, then **Connect** and sign in.

The app's **Account → AI access** panel shows your exact connection URL + commands.

## Local development

```bash
# backend on :8000 (see ../backend), with an account created
cd mcp-server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
KANBAN_API_URL=http://localhost:8000 .venv/bin/python server.py   # /mcp + OAuth on :9000
```

Then `claude mcp add --transport http kanban http://localhost:9000/mcp`.

## Configuration

All optional — a standard deploy sets none of these.

| Env | Default | Meaning |
| --- | --- | --- |
| `KANBAN_API_URL` | `http://localhost:8000` | Backend base URL (`http://backend:8000` in compose) |
| `MCP_PUBLIC_URL` | auto-detected | Override for the public base URL; normally derived from the proxy's forwarded headers |
| `MCP_PORT` | `9000` | Port the server listens on |
| `MCP_OAUTH_DB` | `oauth.db` | SQLite file for OAuth clients/tokens (`/data/oauth.db` in compose) |

## Example

> "Use the tasks in the 'kanban' project assigned to 'queued' to draft a v2
> brief, then move each one into 'in progress' as you write it up."

The model calls `get_project("kanban", bucket="queued")`, drafts the brief, then
`move_card(...)` for each card.
