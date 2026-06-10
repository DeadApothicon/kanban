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

OAuth gates *who* may use the MCP server; a service key is *how* it talks to the
backend.

1. The client hits `/mcp` with no token → `401` pointing at the OAuth metadata.
2. It discovers the authorization server, registers (dynamic client registration),
   and opens a browser to `/authorize`.
3. The server shows a **sign-in page**; you enter your Kanban username/password
   (verified against the backend's `/auth/login`).
4. The client receives an access token (PKCE, short-lived + refresh) and uses it
   on every `/mcp` request.
5. The tools call the backend `/api/*` with the configured **service key**.

Registered clients and tokens persist in a SQLite file on a volume, so you don't
re-authorize after every restart.

## Setup (Docker)

The `mcp` service is part of `docker-compose.yml`. Configure two env values
(in your stack's Environment panel or `.env`):

- **`MCP_PUBLIC_URL`** — the public base URL clients reach, e.g.
  `https://kanban.example.com` (no `/mcp` suffix). Required: it's the OAuth issuer
  and redirect base.
- **`KANBAN_MCP_SERVICE_KEY`** — a `kpm_` key the server uses to call the backend.
  Generate it once in the app: **Account → AI access → Generate key**.

Then `docker compose up -d --build` (or redeploy the Portainer stack), and add the
`/mcp` + OAuth routes to your host Caddy (see `deploy/Caddyfile.snippet`).

### Connect a client

**Claude Code** — no header needed; it runs the OAuth sign-in:

```bash
claude mcp add --transport http kanban https://kanban.example.com/mcp
# opens a browser → sign in with your Kanban account
```

**Cowork** — **Customize → Connectors → "+" → Add custom connector**, URL
`https://kanban.example.com/mcp`, **Add**, then **Connect** and sign in.

## Local development

```bash
# backend on :8000 (see ../backend), with an account created and a service key minted
cd mcp-server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
KANBAN_API_URL=http://localhost:8000 \
KANBAN_API_KEY=kpm_your_service_key \
MCP_PUBLIC_URL=http://localhost:9000 \
.venv/bin/python server.py      # serves /mcp + OAuth on :9000
```

Then `claude mcp add --transport http kanban http://localhost:9000/mcp`.

## Configuration

| Env | Default | Meaning |
| --- | --- | --- |
| `KANBAN_API_URL` | `http://localhost:8000` | Backend base URL (`http://backend:8000` in compose) |
| `KANBAN_API_KEY` | — | Service `kpm_` key used to call the backend (**required**) |
| `MCP_PUBLIC_URL` | `http://localhost:9000` | Public base URL = OAuth issuer + redirect base (**set for remote use**) |
| `MCP_PORT` | `9000` | Port the server listens on |
| `MCP_OAUTH_DB` | `oauth.db` | SQLite file for OAuth clients/tokens (`/data/oauth.db` in compose) |

## Example

> "Use the tasks in the 'kanban' project assigned to 'queued' to draft a v2
> brief, then move each one into 'in progress' as you write it up."

The model calls `get_project("kanban", bucket="queued")`, drafts the brief, then
`move_card(...)` for each card.
