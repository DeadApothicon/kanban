# Fresh installation guide

End-to-end setup for a brand-new deployment — the three containers, the reverse
proxy, your account, and **AI assistant access (MCP) included**. For upgrading an
existing install, see the note at the end (it's a normal redeploy; the DB migrates
in place, no data loss).

## What you're deploying

Three containers behind one host **Caddy** reverse proxy (which terminates TLS).
All containers bind to `127.0.0.1` only — nothing is exposed except through Caddy.

```
                          ┌─ /auth/*, /sync, /health, /api/*  ─▶ 127.0.0.1:8011  backend  (FastAPI + SQLite)
browser ──TLS──▶ Caddy ───┼─ /mcp, /mcp/*                     ─▶ 127.0.0.1:9011  mcp      (MCP server, HTTP)
   (kanban.example.com)    └─ everything else                  ─▶ 127.0.0.1:3011  frontend (static PWA)
                                                                         │
                          AI client (Claude Code / Cowork) ──TLS──▶ Caddy /mcp ──▶ mcp ──(key passthrough)──▶ backend /api/*
```

- **backend** — the board data + API. SQLite lives in the `kanban-prod-data` volume.
- **frontend** — the static PWA shell (also handles SPA fallback). No API routing.
- **mcp** — exposes the assistant API to AI clients over streamable HTTP at `/mcp`.
  It holds no secret: the caller's API key is passed straight through to the backend.

| Service | Container port | Host port (default) | Env override |
|---|---|---|---|
| backend | 8000 | 127.0.0.1:**8011** | `BACKEND_PORT` |
| frontend | 80 | 127.0.0.1:**3011** | `FRONTEND_PORT` |
| mcp | 9000 | 127.0.0.1:**9011** | `MCP_PORT` |

## Prerequisites

- A host with **standalone Docker** (Portainer builds from the `build:` contexts;
  Docker **Swarm** doesn't support `build:` — use pre-built images there).
- An **existing host Caddy** (or any reverse proxy) you can add a site block to.
- A DNS record pointing your domain (e.g. `kanban.example.com`) at the host.

---

## Step 1 — Deploy the stack

**Portainer (from Git):** *Stacks → Add stack → Repository*, point it at this repo,
**Compose path** = `docker-compose.yml`. No env vars are required; set
`JWT_SECRET`, `BACKEND_PORT`, `FRONTEND_PORT`, or `MCP_PORT` in the Environment
panel only to override defaults. Deploying builds all three images and creates the
`kanban-prod-data` volume.

**Manual equivalent:**

```bash
cp .env.example .env          # optional — every value has a default
docker compose up -d --build
```

Confirm all three are healthy: `docker compose ps` should show `backend`,
`frontend`, and `mcp` running.

## Step 2 — Host Caddy

Add the block from [`deploy/Caddyfile.snippet`](../deploy/Caddyfile.snippet) to your
host Caddyfile, change `kanban.example.com` to your domain, then reload
(`caddy reload` or `systemctl reload caddy`). It routes:

- `/auth/*`, `/sync`, `/health`, `/api/*` → backend (`:8011`)
- `/mcp`, `/mcp/*` → mcp (`:9011`)
- everything else → frontend (`:3011`)

If you changed any `*_PORT`, update the matching upstream in the snippet.

## Step 3 — Create your account

Open `https://kanban.example.com` and complete the one-time **setup screen**
(username + password). You're now signed in; create a project to get going.

## Step 4 — Generate an API key for AI access

In the app: **Account → AI access → Generate key**. Copy the `kpm_…` key — it's
shown **once** and stored only as a hash. You can revoke it any time from the same
panel. (Key creation is restricted to the signed-in user; an API key can't mint or
revoke keys.)

> CLI alternative (no UI), run on the backend container:
> `docker exec kanban-backend python -m scripts.manage_api_keys mint claude`
> — note: the default backend image doesn't bundle `scripts/`, so the UI is the
> supported path; use the CLI only in local dev from `backend/`.

## Step 5 — Connect your AI client

**Claude Code** — one command, no local install:

```bash
claude mcp add --transport http kanban https://kanban.example.com/mcp \
  --header "Authorization: Bearer kpm_your_key_here"
```

**Cowork** — add a remote MCP connector with the same URL
(`https://kanban.example.com/mcp`) and an `Authorization: Bearer kpm_…` header.

The AI now has these tools: `list_projects`, `get_project`, `get_card`,
`create_project`, `create_bucket`, `create_card`, `move_card`, `edit_card`,
`delete_card`.

**Guardrails (server-enforced):** the assistant may **move any card** and **create**
projects/buckets/cards, but may only **edit or delete cards it created itself**
(`origin='ai'`). It cannot edit or delete your cards, and has no tool to delete a
project or bucket.

## Step 6 — Verify

1. In the app, confirm your board loads and syncs.
2. Ask your AI client something like:
   *"List my Kanban projects, then add a card called 'Hello from AI' to the first bucket."*
3. The card appears on the board after the next sync, badged as AI-created.

---

## Local development

Run the three pieces directly (see [`../README.md`](../README.md) for backend/frontend
detail and [`../mcp-server/README.md`](../mcp-server/README.md) for the MCP server):

```bash
# backend  → http://localhost:8000
cd backend && .venv/bin/uvicorn app.main:app --reload

# mcp      → http://localhost:9000/mcp
cd mcp-server && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
KANBAN_API_URL=http://localhost:8000 .venv/bin/python server.py

# frontend → http://localhost:5173
cd frontend && npm install && npm run dev
```

Register against the local MCP server with
`claude mcp add --transport http kanban http://localhost:9000/mcp --header "Authorization: Bearer kpm_…"`.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `/mcp` 404 from the AI client | Caddy `/mcp` route missing or pointing at the wrong port — see Step 2. |
| MCP tools 401 | API key missing, mistyped, or revoked — regenerate in **Account → AI access**. |
| MCP tools 403 on edit/delete | Working as designed — that card is yours (`origin='user'`); the assistant can only edit/delete cards it created. |
| `mcp` container restarting / tools time out | It can't reach the backend — check `KANBAN_API_URL` (should be `http://backend:8000` inside compose). |
| AI keys panel shows an error | Backend running older code — redeploy so `/auth/api-keys` exists. |

## Upgrading an existing install

A normal redeploy — **no overwrite, no data loss.** The schema changes are additive:
a `cards.origin` column (added in place via an idempotent `ALTER TABLE`; existing
cards become `origin='user'`) and a new `api_keys` table. They apply automatically
on backend startup against the **same** `kanban-prod-data` volume. Rolling back to
the old image is safe too — the extra column/table are simply ignored. After
redeploying, do Steps 2 (add the `/mcp` Caddy route), 4, and 5.
