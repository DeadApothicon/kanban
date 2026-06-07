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
backend/             FastAPI app, SQLite schema, auth, sync endpoint, tests
frontend/            SvelteKit PWA (Dexie data layer, sync client, board UI)
docker-compose.yml   backend + static-frontend containers (127.0.0.1-bound)
deploy/Caddyfile.snippet   host Caddy block to front the two containers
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

Topology: **Portainer** manages the `backend` and `frontend` containers; an
**existing host Caddy** reverse-proxies to them and terminates TLS. Both
containers bind to `127.0.0.1` only, so nothing is exposed except through Caddy.

```
browser ──TLS──▶ host Caddy (kanban.example.com)
                  ├─ /auth/*, /sync, /health ─▶ 127.0.0.1:8011  backend (FastAPI)
                  └─ everything else          ─▶ 127.0.0.1:3011  frontend (static PWA)
```

The app is **same-origin**: the browser calls `/auth` and `/sync` on the same host,
and Caddy routes those to the backend. The frontend container only serves the
static PWA shell (with SPA fallback); it does no API routing.

### 1. Portainer (deploy from Git)

**Stacks → Add stack → Repository**, point it at this repo, **Compose path** =
`docker-compose.yml`. No env vars are required (set `JWT_SECRET`, `BACKEND_PORT`,
or `FRONTEND_PORT` in the Environment panel only to override defaults). The stack
builds the `backend` + `frontend` images and persists data in the `kanban-prod-data`
named volume.

- Needs a **standalone Docker** environment (Portainer builds from the `build:`
  contexts). Docker **Swarm** doesn't support `build:` — there you'd use pre-built
  images from a registry instead.
- Updates: push to Git → **Pull and redeploy** (or a Portainer webhook). The named
  volume keeps your data across redeploys.

(Manual equivalent: `cp .env.example .env && docker compose up -d --build`.)

### 2. Host Caddy

Add the block from [`deploy/Caddyfile.snippet`](deploy/Caddyfile.snippet) to your
host Caddyfile — change `kanban.example.com` to your domain — then `caddy reload`
(or `systemctl reload caddy`). Caddy provisions TLS automatically. If you change
`BACKEND_PORT` / `FRONTEND_PORT`, update the upstream ports in the snippet to match.

### 3. First run

Open the site and complete the **first-run setup** (username + password). Done.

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
