# Personal Kanban PM

A self-hosted, mobile-first, offline-first personal Kanban project manager for a
single user. The client owns the data (writes locally and immediately), and
reconciles with the server through one `POST /sync` endpoint using last-write-wins
on `updated_at` and a server `seq` cursor for pulls.

**Stack:** SvelteKit + TypeScript + Dexie.js (IndexedDB) + Vite PWA on the
frontend; FastAPI + SQLite on the backend. Deployed as two Docker containers
(managed by Portainer) behind a host Caddy reverse proxy.

## Layout

```
backend/             FastAPI app, SQLite schema, auth, sync + assistant API, tests
frontend/            SvelteKit PWA (Dexie data layer, sync client, board UI)
mcp-server/          Hosted MCP server (streamable HTTP) for AI assistant access
docs/INSTALL.md      Step-by-step fresh installation guide (stack + Caddy + MCP)
docker-compose.yml   backend + frontend + mcp containers (127.0.0.1-bound)
deploy/Caddyfile.snippet   host Caddy block to front the three containers
```

## Data model

| Entity  | Fields |
|---------|--------|
| Project | `id`, `name`, `position`, `created_at`, `updated_at`, `deleted` |
| Bucket  | + `project_id` |
| Card    | + `bucket_id`, `project_id`, `title`, `notes`, `priority` (none/low/medium/high), `due_date?`, `tags[]` |

Every table also carries a server-side monotonic `seq`. Deletes are soft
(`deleted = true`).

## Local development

### Backend

```bash
cd backend
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload
```

`GET http://localhost:8000/health` → `{"status":"ok"}`. No env vars are required —
the account is created via the first-run setup screen in the UI.

Run the test suite (health, first-run setup, login, sync LWW + seq cursor):

```bash
.venv/bin/pip install pytest httpx
.venv/bin/python -m pytest tests/ -q
```

### Frontend

```bash
cd frontend
npm install
npm run dev   # http://localhost:5173 (proxies /auth, /sync to :8000)
```

On first launch the app shows a one-time **setup screen** to create your username
and password; after that you sign in normally. Data is stored in IndexedDB and
syncs automatically (on open, on reconnect, and on a light interval).

## Production deploy

> **New here? Follow the step-by-step [fresh installation guide](docs/INSTALL.md)**
> (stack + Caddy + account + AI/MCP access). The summary below is the topology.

Topology: **Portainer** manages the `backend`, `frontend`, and `mcp` containers; an
**existing host Caddy** reverse-proxies to them and terminates TLS. All three
containers bind to `127.0.0.1` only, so nothing is exposed except through Caddy.

```
browser ──TLS──▶ host Caddy (kanban.example.com)
                  ├─ /auth/*, /sync, /health, /api/* ─▶ 127.0.0.1:8011  backend  (FastAPI)
                  ├─ /mcp, /mcp/*                     ─▶ 127.0.0.1:9011  mcp      (AI access)
                  └─ everything else                  ─▶ 127.0.0.1:3011  frontend (static PWA)
```

The app is **same-origin**: the browser calls `/auth` and `/sync` on the same host,
and Caddy routes those to the backend. The frontend container only serves the
static PWA shell (with SPA fallback); it does no API routing. The `mcp` container
exposes the assistant API to AI clients (see [AI assistant access](#ai-assistant-access)).

### 1. Portainer (deploy from Git)

**Stacks → Add stack → Repository**, point it at this repo, **Compose path** =
`docker-compose.yml`. No env vars are required (set `JWT_SECRET`, `BACKEND_PORT`,
`FRONTEND_PORT`, or `MCP_PORT` in the Environment panel only to override defaults).
The stack builds the `backend`, `frontend`, and `mcp` images and persists data in
the `kanban-prod-data` named volume.

- Needs a **standalone Docker** environment (Portainer builds from the `build:`
  contexts). Docker **Swarm** doesn't support `build:` — there you'd use pre-built
  images from a registry instead.
- Updates: push to Git → **Pull and redeploy** (or a Portainer webhook). The named
  volume keeps your data across redeploys.

(Manual equivalent: `cp .env.example .env && docker compose up -d --build`.)

### 2. Host Caddy

Add the block from [`deploy/Caddyfile.snippet`](deploy/Caddyfile.snippet) to your
host Caddyfile — change `kanban.example.com` to your domain — then `caddy reload`
(or `systemctl reload caddy`). Caddy provisions TLS automatically. The snippet routes
`/auth/*`, `/sync`, `/health`, `/api/*` to the backend and `/mcp` to the MCP server;
if you change any `*_PORT`, update the matching upstream ports in the snippet.

### 3. First run

Open the site and complete the **first-run setup** (username + password). To enable
AI access, generate a key under **Account → AI access** and register it with your AI
client — full walkthrough in the [fresh installation guide](docs/INSTALL.md#step-5--connect-your-ai-client).

## How sync works

- Every local mutation writes to IndexedDB immediately, stamps `updated_at`, and
  marks the row `dirty`.
- The sync client batches dirty rows into `POST /sync` along with `last_seen_seq`.
- The server upserts each row (entity-level last-write-wins on `updated_at`),
  assigns a fresh `seq`, and returns everything with `seq > last_seen_seq`.
- The client merges the response (LWW again), clears dirty flags for unchanged
  rows, and advances its cursor.

This makes two devices converge: a change on device A appears on device B after
each side syncs, and conflicting edits resolve deterministically by timestamp.

## Auth

A single account (username + password) is created via the first-run setup flow
and stored in the database; the password is hashed server-side with argon2. The
client calls `GET /auth/status` to decide between the setup and login screens.
Login/setup return a long-lived signed JWT cached in `localStorage` so the PWA
opens offline without re-authenticating. The signing secret comes from
`JWT_SECRET` if set, otherwise it's generated once and persisted in the DB so
tokens stay valid across restarts.

Admin mode is a separate per-device `localStorage` toggle (a fat-finger guard for
structural edits — not a security boundary).

## AI assistant access

AI models (Claude Code, Cowork) can read and update the board directly — pull the
tasks in a bucket to draft a brief, then move cards forward and add new ones — so
you don't copy-paste between windows. Two pieces ship for this:

- a constrained REST surface under `/api/*` on the backend, and
- a hosted **MCP server** (the `mcp` container) that exposes those as native tools
  over streamable HTTP at `/mcp`.

Both share the same write machinery as `/sync`, so AI changes get a `seq` and sync
to the PWA on its next pull. **Clients authenticate via OAuth 2.1** — they sign in
with your Kanban account; the MCP server then calls the backend with a service key.

**Setup** (full walkthrough in the [installation guide](docs/INSTALL.md#step-4--configure-the-mcp-server-service-key--public-url)):

1. In the app, **Account → AI access → Generate key** — copy the `kpm_…` key
   (shown once, stored hashed). Set it as the `mcp` service's
   `KANBAN_MCP_SERVICE_KEY`, and set `MCP_PUBLIC_URL` to your domain.
2. Connect a client by **signing in** (no key in the client):

   ```bash
   # Claude Code — opens a browser to sign in:
   claude mcp add --transport http kanban https://<your-host>/mcp
   ```

   **Cowork:** Customize → Connectors → Add custom connector → URL
   `https://<your-host>/mcp` → Connect → sign in.

**Guardrails** (enforced server-side) — cards created via the API are stamped
`origin='ai'`. The assistant may **move any card** between buckets and **create**
projects/buckets/cards, but may only **edit content of / delete cards it created**;
touching a user card returns `403`.

**Endpoints** — `GET /api/projects`, `GET /api/projects/{name|id}?bucket=…`,
`GET /api/cards/{id}`, `POST /api/projects`, `POST /api/buckets`, `POST /api/cards`,
`POST /api/cards/{id}/move`, `PATCH /api/cards/{id}`, `DELETE /api/cards/{id}`.
Projects and buckets resolve by id or case-insensitive name (ambiguous name → 409).

The Caddy snippet routes `/api/*` to the backend and `/mcp` + the OAuth paths to
the MCP container. See [mcp-server/README.md](mcp-server/README.md) for the OAuth
flow and client registration details.
