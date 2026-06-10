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
browser ──TLS──▶ Caddy ───┼─ /mcp + OAuth paths               ─▶ 127.0.0.1:9011  mcp      (MCP server + OAuth)
   (kanban.example.com)    └─ everything else                  ─▶ 127.0.0.1:3011  frontend (static PWA)
                                                                         │
        AI client (Cowork / Claude Code) ──TLS──▶ Caddy ──▶ mcp:
            OAuth sign-in (your Kanban account) ─▶ access token ─▶ /mcp tools
            tools ──(service key)──▶ backend /api/*
```

- **backend** — the board data + API. SQLite lives in the `kanban-prod-data` volume.
- **frontend** — the static PWA shell (also handles SPA fallback). No API routing.
- **mcp** — exposes the assistant API to AI clients over streamable HTTP at `/mcp`,
  with OAuth 2.1 sign-in. Clients authenticate with your Kanban account; the server
  calls the backend with a service key. OAuth state persists in `kanban-mcp-data`.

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
**Compose path** = `docker-compose.yml`. For AI access you'll set **`MCP_PUBLIC_URL`**
and **`KANBAN_MCP_SERVICE_KEY`** in the Environment panel (covered in Steps 4–5);
`JWT_SECRET`, `BACKEND_PORT`, `FRONTEND_PORT`, `MCP_PORT` are optional overrides.
Deploying builds all three images and creates the `kanban-prod-data` and
`kanban-mcp-data` volumes.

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
- `/mcp` + the OAuth paths (`/authorize`, `/token`, `/register`, `/oauth-login`,
  `/.well-known/oauth-*`) → mcp (`:9011`)
- everything else → frontend (`:3011`)

If you changed any `*_PORT`, update the matching upstream in the snippet.

## Step 3 — Create your account

Open `https://kanban.example.com` and complete the one-time **setup screen**
(username + password). You're now signed in; create a project to get going.

## Step 4 — Configure the MCP server (service key + public URL)

AI clients sign in with your Kanban account (OAuth); the MCP server itself needs a
**service key** to call the backend, plus its **public URL** for OAuth.

1. In the app: **Account → AI access → Generate key**. Copy the `kpm_…` key (shown
   **once**, stored only as a hash; revocable from the same panel).
2. Set these on the **mcp** service (Portainer Environment panel or `.env`), then
   redeploy the stack:
   - `KANBAN_MCP_SERVICE_KEY` = the key you just copied
   - `MCP_PUBLIC_URL` = `https://kanban.example.com` (your domain, **no** `/mcp`)

> Your AI clients never use this key — it's server config. They authenticate by
> signing in. (CLI alternative to mint a key in local dev, from `backend/`:
> `.venv/bin/python -m scripts.manage_api_keys mint mcp-service`.)

## Step 5 — Connect your AI client (sign in)

**Claude Code** — no header; it runs the OAuth sign-in in your browser:

```bash
claude mcp add --transport http kanban https://kanban.example.com/mcp
# → opens a browser → sign in with your Kanban account → done
```

**Cowork** — **Customize → Connectors → "+" → Add custom connector**, enter URL
`https://kanban.example.com/mcp`, click **Add**, then **Connect** and sign in with
your Kanban account.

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
# backend  → http://localhost:8000 (create an account + mint a service key)
cd backend && .venv/bin/uvicorn app.main:app --reload

# mcp      → http://localhost:9000/mcp
cd mcp-server && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
KANBAN_API_URL=http://localhost:8000 \
KANBAN_API_KEY=kpm_your_service_key \
MCP_PUBLIC_URL=http://localhost:9000 \
.venv/bin/python server.py

# frontend → http://localhost:5173
cd frontend && npm install && npm run dev
```

Register against the local MCP server with
`claude mcp add --transport http kanban http://localhost:9000/mcp` (it'll open the
OAuth sign-in).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Client can't discover OAuth / connector won't connect | `MCP_PUBLIC_URL` not set or wrong — it must equal your public URL (no `/mcp`), and the OAuth paths must be routed to `mcp` in Caddy (Step 2). |
| `/mcp` 404 from the AI client | Caddy `/mcp` route missing or pointing at the wrong port — see Step 2. |
| Sign-in page rejects your correct password | The MCP server can't reach the backend's `/auth/login` — check `KANBAN_API_URL` (should be `http://backend:8000` inside compose). |
| Tools fail with "KANBAN_API_KEY is not configured" / 401 from backend | `KANBAN_MCP_SERVICE_KEY` unset or revoked — generate one in **Account → AI access** and set it on the `mcp` service. |
| MCP tools 403 on edit/delete | Working as designed — that card is yours (`origin='user'`); the assistant can only edit/delete cards it created. |
| Have to re-authorize after every restart | The `kanban-mcp-data` volume isn't persisting `MCP_OAUTH_DB` — check the volume mount. |
| AI access panel shows an error | Backend running older code — redeploy so `/auth/api-keys` exists. |

## Upgrading an existing install

A normal redeploy — **no overwrite, no data loss.** The backend schema changes are
additive: a `cards.origin` column (added in place via an idempotent `ALTER TABLE`;
existing cards become `origin='user'`) and a new `api_keys` table, applied
automatically on startup against the **same** `kanban-prod-data` volume. Rolling
back to the old image is safe too — the extra column/table are simply ignored.
After redeploying, do Step 2 (add the `/mcp` + OAuth Caddy routes), Step 4 (set
`MCP_PUBLIC_URL` + `KANBAN_MCP_SERVICE_KEY`), and Step 5 (sign in from your client).
