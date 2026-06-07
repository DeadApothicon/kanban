# Personal Kanban PM — Claude Code Build Chunks

Each chunk below is a self-contained prompt you can paste into Claude Code one at a time. They follow the brief's build order, and each ends with acceptance criteria so you can verify before moving on. Do them in order — later chunks assume earlier ones exist.

**Shared context to keep handy (paste at the top of a session if Claude loses the thread):**

> Building a self-hosted, mobile-first personal Kanban PM. Single user. Stack: SvelteKit + TypeScript + Dexie.js (IndexedDB) + Vite PWA plugin on the frontend; FastAPI + SQLite on the backend. Sync is offline-first: client owns the data, writes locally immediately, and reconciles with the server via a `POST /sync` endpoint using last-write-wins on `updated_at` and a server `seq` cursor for pulls. All entities carry a client-generated UUID, `updated_at`, and a soft-delete `deleted` flag. Deploy is Dockerised behind Caddy via a Cloudflare tunnel.

---

## Chunk 1 — Backend skeleton

**Context:** First chunk. Nothing exists yet. Stand up the FastAPI app and SQLite schema so later chunks have something to attach to.

**Do:**
- Scaffold a FastAPI project (e.g. `backend/`) with a clean layout: app entry, config (env-driven), DB module, models.
- SQLite schema for three tables — `projects`, `buckets`, `cards` — matching the data model below. Every table has: `id` (TEXT/uuid, PK), `name`/content fields, `position` (INTEGER), `created_at`, `updated_at`, `deleted` (INTEGER/bool). Buckets carry `project_id`; cards carry `bucket_id` + denormalised `project_id`, plus `title`, `notes`, `priority`, `due_date` (nullable), `tags` (TEXT holding a JSON array). Add a server-side `seq` column (monotonic) on every table — see Chunk 3.
- `GET /health` returning `{"status": "ok"}` for container checks.
- A `Dockerfile` for the backend and a `docker-compose.yml` stub (Caddy added later).
- Config via env vars (DB path, etc.).

**Acceptance:**
- `docker build` succeeds; container runs.
- `GET /health` returns 200.
- DB file is created with all three tables on first run; schema matches the data model.

---

## Chunk 2 — Auth

**Context:** Backend skeleton exists. Add the single-password auth that gates sync.

**Do:**
- One password, set via env var, hashed server-side with argon2 (or bcrypt).
- `POST /auth/login` — accepts the password, returns a long-lived signed session token (JWT or signed token) on success, 401 on failure.
- A dependency/middleware that protects sync endpoints by validating the token.
- Token should be long-lived so the PWA opens without re-auth (important for offline).

**Acceptance:**
- Correct password → token; wrong password → 401.
- A protected test endpoint rejects missing/invalid tokens (401) and accepts valid ones (200).
- Password is never stored in plaintext; only the hash is persisted/configured.

---

## Chunk 3 — Sync endpoints

**Context:** Auth and schema exist. This is the core reconciliation logic — the part that earns its complexity.

**Do:**
- Maintain a server-wide monotonically increasing `seq`, bumped on every write, written onto each upserted entity.
- `POST /sync` (token-protected) handles push **and** pull in one round trip:
  - **Push:** request carries a batch of dirty entities (projects/buckets/cards). Upsert each. On conflict, keep whichever `updated_at` is newer (entity-level last-write-wins). Honour the `deleted` flag (soft delete).
  - **Pull:** request carries `last_seen_seq`. Response returns all entities with `seq > last_seen_seq`, plus the new max `seq` for the client to store.
- Validate payloads; tolerate unknown future fields gracefully.

**Acceptance:**
- Pushing a new entity then pulling from `seq = 0` returns it.
- A later `updated_at` overwrites an earlier one; an earlier one does NOT overwrite a newer one (LWW holds both directions).
- A soft-deleted entity propagates via pull with `deleted = true`.
- `last_seen_seq` correctly returns only newer changes (no full-table resend).
- Endpoints reject unauthenticated requests.

---

## Chunk 4 — Frontend skeleton

**Context:** Backend is functional and testable via curl. Now start the client.

**Do:**
- Scaffold a SvelteKit + TypeScript app (`frontend/`), configured as an SPA/PWA-friendly build.
- Install and initialise Dexie.js with the IndexedDB schema mirroring the three entities (uuid keys, indexes on `project_id`/`bucket_id`/`position`/`updated_at`/`deleted`).
- A login screen: password field → calls `POST /auth/login` → caches the token (so the app opens offline next time).
- Basic app-shell routing and a placeholder authenticated home view.

**Acceptance:**
- App builds and runs in dev.
- Login with the real backend stores a token and routes to the home view.
- IndexedDB database + object stores are created (visible in browser devtools).
- Reloading while logged in does not force re-auth.

---

## Chunk 5 — Local data layer

**Context:** Dexie is set up and login works. Build the local-first CRUD the whole UI runs off.

**Do:**
- CRUD functions for projects, buckets, cards against IndexedDB. Every mutation: generate a UUID for new items, set `updated_at = now`, mark the entity dirty, and (for deletes) set `deleted = true` rather than removing the row.
- Integer `position` fields; renumber the affected list on insert/move.
- Reactive Svelte stores derived from Dexie (e.g. `liveQuery`) so the UI updates automatically and never blocks on the network.
- A "dirty" queue/flag the sync client (Chunk 6) will drain.

**Acceptance:**
- Create/edit/move/soft-delete a card (and project/bucket) updates the store and the UI reactively, fully offline.
- New items get stable UUIDs; `updated_at` advances on every change.
- Soft-deleted items disappear from the UI but remain in IndexedDB flagged.
- Reordering renumbers `position` correctly within the affected list.

---

## Chunk 6 — Sync client

**Context:** Local CRUD + dirty tracking exist; the server `POST /sync` is live. Wire them together.

**Do:**
- A sync routine: collect dirty entities → `POST /sync` with `last_seen_seq` → on success, clear dirty flags, merge returned entities into IndexedDB using LWW by `updated_at`, and store the new `seq`.
- Triggers: on app open, on regaining connectivity (`online` event), and on a light interval while the app is active.
- A small status indicator: synced / pending / offline.

**Acceptance:**
- Edits made offline push to the server once back online; remote edits pull down and merge.
- Two-device scenario: a change on device A appears on device B after sync.
- LWW resolves a conflicting edit deterministically (newer `updated_at` wins).
- Status indicator reflects offline / pending / synced correctly.

---

## Chunk 7 — Board UI

**Context:** Data + sync work. Now make it usable.

**Do:**
- Project switcher and rendering of the selected project's buckets as a board.
- Card rendering showing title, priority colour cue, due date if set, and tag chips.
- Card CRUD + a card editor (title, notes, priority none/low/medium/high, optional due date, freeform tags as a JSON array). `created_at` set automatically.
- Always-available card create/edit/move/delete (no admin gate on cards).

**Acceptance:**
- Can create a project, see its buckets, and add/edit/move/delete cards.
- The card editor round-trips all fields, including tags and priority.
- Changes persist locally and sync.
- Cards display priority colour, due date, and tag chips correctly.

---

## Chunk 8 — Responsive layout

**Context:** Board works functionally; make it feel right on phone and desktop.

**Do:**
- **Mobile:** one bucket fills the viewport; horizontal swipe between buckets with CSS scroll-snap; a position indicator (dots or "2 / 5") and current bucket name in a sticky header; project switching via a header dropdown/menu.
- **Desktop:** persistent left-hand sidebar listing all projects (the switcher); board fills remaining width; buckets in a fixed-width horizontal row; horizontal scroll for overflow with edge arrow buttons that appear only when there's more to scroll.
- **Opening a card** — desktop: modal/side panel. Mobile: bottom sheet filling most of the screen, scrollable when content overflows, dismissed by X, backdrop tap, or a deliberate swipe-down **only when the sheet is scrolled to the top**.

**Acceptance:**
- Mobile: clean paged swiping between buckets; sticky header tracks position; card opens as a bottom sheet with the swipe-down-only-at-top rule working.
- Desktop: sidebar switches projects; bucket overflow scrolls with edge arrows appearing/hiding correctly; card opens as a modal/panel.
- Layout switches cleanly across the breakpoint.

---

## Chunk 9 — Admin mode

**Context:** Boards render and cards work. Add the structural-edit guard.

**Do:**
- A UI toggle persisted in `localStorage` **per device**, defaulting to **off**. It's a fat-finger guard, not a security boundary.
- **Off:** structural controls hidden (cards still fully editable).
- **On:** reveal create/rename/delete for projects and buckets, plus reorder via up/down arrows (no drag). Reordering updates `position` and syncs.

**Acceptance:**
- Toggle persists per device across reloads; defaults off.
- With admin off, no project/bucket structural controls are visible but cards work.
- With admin on, can create/rename/delete/reorder projects and buckets; up/down arrows reorder correctly and persist.

---

## Chunk 10 — PWA

**Context:** App is feature-complete; make it installable and offline-launchable.

**Do:**
- `manifest.json`: name, icons, `display: standalone`, theme colour.
- Service worker via the Vite PWA plugin caching the app shell so it launches offline, working alongside the IndexedDB data layer.
- Verify the install-to-homescreen flow.

**Acceptance:**
- App is installable to the homescreen on mobile.
- Launches and is fully usable offline (reads/writes local data; syncs when back online).
- Service worker caches the shell without breaking the data layer.

---

## Chunk 11 — Polish

**Context:** Final pass. Everything functions; refine the details.

**Do:**
- Priority colour-coding consistent across cards and editor.
- Client-side tag filtering.
- Due-date display formatting (and any overdue cue you want).
- Empty states for no projects / no buckets / no cards.

**Acceptance:**
- Priority colours are consistent and legible.
- Tag filter narrows visible cards correctly, client-side.
- Due dates render clearly; empty states appear where appropriate and read well.

---

## Reference — data model (keep in sync with the brief)

**Project:** `id` (uuid), `name`, `position`, `created_at`, `updated_at`, `deleted`

**Bucket:** `id` (uuid), `project_id`, `name`, `position`, `created_at`, `updated_at`, `deleted`

**Card:** `id` (uuid), `bucket_id`, `project_id` (denormalised), `position`, `title`, `notes`, `priority` (none|low|medium|high), `due_date` (nullable), `tags` (JSON array of strings), `created_at`, `updated_at`, `deleted`

**Out of scope for V1:** attachments/images, subtasks/checklists, activity history, search, multi-user/sharing, recurring cards, calendar view, notifications, field-level merge/CRDTs.
