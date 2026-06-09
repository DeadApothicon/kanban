# Kanban MCP server (hosted, streamable HTTP)

Exposes the Kanban **assistant API** to AI models (Claude Code, Cowork) as MCP
tools over streamable HTTP, so you can read and update the board in conversation
instead of copy-pasting between windows.

It runs as its own small service in the stack (its `mcp`/Starlette dependencies
are deliberately isolated from the FastAPI backend). Caddy routes `/mcp` to it.
It holds **no secret of its own** — the caller's API key (sent in the
`Authorization` header) is passed straight through to the backend, which
validates it.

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

## Setup (Docker — the normal path)

The `mcp` service is part of `docker-compose.yml`; `docker compose up -d --build`
(or the Portainer stack) starts it alongside the backend and frontend. Then:

1. **Generate an API key in the app** — open **Account → AI access → Generate key**
   and copy the `kpm_…` key (shown once).

2. **Register the server with your AI client** — no local install, just a URL:

   ```bash
   claude mcp add --transport http kanban https://<your-kanban-host>/mcp \
     --header "Authorization: Bearer kpm_your_key_here"
   ```

   For **Cowork**, add a remote MCP connector with the same URL and
   `Authorization: Bearer kpm_…` header.

That's it — identical on every machine, no Python venv, no file paths.

## Local development

```bash
# backend on :8000 (see ../backend), then:
cd mcp-server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
KANBAN_API_URL=http://localhost:8000 .venv/bin/python server.py   # serves /mcp on :9000
```

Then `claude mcp add --transport http kanban http://localhost:9000/mcp --header "Authorization: Bearer kpm_…"`.

## Configuration

| Env | Default | Meaning |
| --- | --- | --- |
| `KANBAN_API_URL` | `http://localhost:8000` | Backend base URL (`http://backend:8000` inside the compose network) |
| `MCP_PORT` | `9000` | Port the server listens on |

## Example

> "Use the tasks in the 'kanban' project assigned to 'queued' to draft a v2
> brief, then move each one into 'in progress' as you write it up."

The model calls `get_project("kanban", bucket="queued")`, drafts the brief, then
`move_card(...)` for each card.
