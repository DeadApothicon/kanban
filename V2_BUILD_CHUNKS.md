# Kanban PM — v2 Build Chunks

The v2 work from [`V2_PLAN.md`](V2_PLAN.md), split into small, ordered chunks. Each chunk is sized for **one Claude Code session / one PR**: a single focused goal, the files it touches, what it depends on, and a clear "done when". Hand them to Claude Code **one at a time, in order** — don't start a chunk until its dependencies are merged.

**Legend:** `Depends on` = must be merged first · `Done when` = acceptance criteria · 🟢 low risk · 🟡 moderate · 🔴 high risk.

---

## Phase 1 — Bugs & UX (independent, ship first)

### Chunk 1 — Quick UI fixes 🟢
Three tiny, unrelated fixes bundled into one PR (each is a few lines).

- **Goal:**
  1. Remove the `#` prefix from tag-filter option labels.
  2. Auto-focus the Title field when the card editor opens.
  3. Fix the Due Date input sizing/overflow.
- **Files:** `frontend/src/routes/+page.svelte` (tag option ~line 156); `frontend/src/lib/components/CardEditor.svelte` (title input ~125, date input ~144 + its CSS).
- **Depends on:** nothing.
- **Done when:** tag dropdown shows names with no `#` and still filters; opening New Card focuses Title immediately; date box matches sibling inputs' width/height and doesn't overflow on mobile (≤720px) or desktop; `npm run build` passes.

### Chunk 2 — Drag-and-drop cards between buckets 🟡
Combines the "fix drag" bug and the "add drag-and-drop" feature — there's no working DnD today, so it's one build.

- **Goal:** pointer-based drag-and-drop that works on desktop (mouse) **and** touch, reusing `moveCard`. Drop indicator/placeholder, within-bucket reordering, edge auto-scroll. Keep the card-editor bucket `<select>` as an accessible fallback.
- **Files:** `frontend/src/lib/components/CardItem.svelte`, `BucketColumn.svelte`, `Board.svelte`; `frontend/src/lib/data.ts` (`moveCard` already exists). Use a Svelte 5 runes-compatible approach (codebase uses `$state`); avoid HTML5-drag-only (no touch support).
- **Depends on:** nothing (can run in parallel with Chunk 1).
- **Done when:** a card drags between buckets on desktop and persists after reload/sync; reorder within a bucket persists; touch drag works on mobile; no card lost on drop.

> **Phase 1 ships here.** Chunks 1–2 can be deployed without any Phase 2 work.

---

## Phase 2 — Multi-user, sharing & permissions (strictly sequential)

Build in this order. **Do not deploy the backend chunks (3–7) to production until 3–6 are all in place** — partial multi-user would mis-scope data.

### Chunk 3 — Data model + migration 🔴
Foundation for everything in Phase 2. Backend only, no behavior change yet.

- **Goal:** add `users`, `invites`, `project_members` tables; add `owner_id` to `projects`; indexes on `project_members(user_id)`, `project_members(project_id)`, `invites(token_hash)`. Idempotent migration: existing `account` → admin `users` row; one `project_members` (owner) row per existing project; set `owner_id`.
- **Files:** `backend/app/db.py` (schema + migration, guarded like the existing `origin` column migration), `backend/app/models.py` (new entity models).
- **Depends on:** nothing (but is the base for 4–7).
- **Done when:** fresh install creates the new schema; running against a copy of existing prod data backfills admin + ownership correctly and is safe to run twice; new + existing backend tests pass.

### Chunk 4 — Auth, users, invites & self-service password 🟡
- **Goal:** login resolves against `users`, JWT carries `user_id` + `role`; first-run setup stamps `role='admin'`. Manual link-based invites: `POST /admin/invites` (returns one-time token/link, **no email**), `GET /auth/invite/{token}`, `POST /auth/invite/{token}/accept`. Self-service `POST /auth/change-password`. Admin user management: `GET /admin/users`, `PATCH /admin/users/{id}`, `POST /admin/users/{id}/reset-password`, `DELETE`/disable. Role-check dependency guarding admin routes.
- **Files:** `backend/app/auth.py`, `backend/app/main.py`, `backend/app/models.py`.
- **Depends on:** Chunk 3.
- **Done when:** admin can create an invite link, a second user can accept it and log in; users can change their own password (wrong current rejected); admin routes 403 for non-admins; tests cover invite accept, password change, role guards.

### Chunk 5 — Sharing API + authorization helper 🟡
- **Goal:** reusable "effective role for (user, project)" dependency (→ 403 otherwise). `GET /api/projects` returns only the user's projects, tagged personal (owner) vs shared. `POST/PATCH/DELETE /projects/{id}/shares[/{user_id}]` (owner only). Enforce role on every mutation: `read` blocks writes; `read-write` blocks project delete + structural bucket changes; `owner` full.
- **Files:** `backend/app/main.py`, `backend/app/models.py`, plus the shared auth helper from Chunk 4.
- **Depends on:** Chunks 3–4.
- **Done when:** owner can add/change/revoke members; role enforcement returns 403 in the right cases; `GET /api/projects` is correctly scoped; tests cover each role.

### Chunk 6 — Sync scoping + revocation 🔴
The highest-risk change — guard with dedicated tests.

- **Goal:** scope `/sync` pulls to projects the user is a member of (filter `project_id IN (...)` alongside `seq > last_seen_seq`); validate write permission on push. Handle revocation: signal access loss (explicit "revoked project" list or per-user access epoch) so the client deletes locally cached rows. Ensure newly-shared projects' existing (older-`seq`) rows still reach the new member — add a backfill/re-stamp path. Keep entity-level LWW.
- **Files:** `backend/app/sync.py`; `frontend/src/lib/sync.ts`, `frontend/src/lib/db.ts` (handle removals, not just upserts).
- **Depends on:** Chunks 3–5.
- **Done when:** user A cannot see user B's data via sync; sharing a project surfaces its existing cards to the new member; revoking removes them on next sync; LWW still resolves concurrent edits; dedicated scoping/revocation tests pass.

### Chunk 7 — MCP / assistant scoping 🟡
- **Goal:** the assistant operates only within its authenticated user's accessible projects; apply the Chunk-5 authorization helper to `/api/*`. Preserve the `origin='ai'` guardrail (AI edits/deletes only its own cards; may move/create within permissions). Name resolution stays within the user's scope (ambiguous → 409).
- **Files:** `backend/app/assistant.py`, `mcp-server/` as needed.
- **Depends on:** Chunks 3–6.
- **Done when:** an AI client only sees/edits its user's projects; existing AI guardrails still hold; MCP tools resolve names within scope.

### Chunk 8 — Frontend: auth screens, sign out & change password 🟢
First slice of the UI rework — self-contained.

- **Goal:** first-run setup wording = "create the admin account"; new invite-acceptance route/screen (username + password from link); **Sign out** button; **Change password** form wired to `POST /auth/change-password`.
- **Files:** `frontend/src/lib/components/Setup.svelte`, `Login.svelte`, `AccountSettings.svelte`, relevant route(s).
- **Depends on:** Chunk 4 (endpoints).
- **Done when:** invited user can accept and set credentials; sign out clears session; change password works end-to-end (wrong current rejected).

### Chunk 9 — Frontend: sidebar + nav controls 🟡
- **Goal:** sidebar shows personal projects, then a **"Shared"** subheading with shared projects (role/read-only badge; hide structural controls without permission). Replace the admin slider with a **padlock icon** (half nav width, open/closed = current admin-mode guard) and a **cog icon** (other half) opening admin settings — cog visible to installation admins only.
- **Files:** `frontend/src/lib/components/Sidebar.svelte`, `Board.svelte`, `frontend/src/lib/stores.ts` (admin/role state), `routes/+page.svelte`.
- **Depends on:** Chunk 5 (scoped project list + roles).
- **Done when:** projects split into personal/shared correctly; padlock reproduces the old admin-mode behavior; cog appears only for admins and opens the settings panel.

### Chunk 10 — Frontend: admin panel + sharing UI + permission-aware controls 🟡
- **Goal:** admin settings panel (list users; invite → dialog with **Copy link**; remove/disable; reset password; change role). Project sharing UI for owners (pick user, assign read / read-write / owner, edit/revoke). Disable/hide create/edit/delete + structural controls based on the user's effective role (mirror server enforcement).
- **Files:** new admin-settings + sharing components; touch `Sidebar.svelte`, `BucketColumn.svelte`, `CardEditor.svelte`, `CardItem.svelte` for permission gating.
- **Depends on:** Chunks 4, 5, 9.
- **Done when:** admin manages users and copies invite links; owner shares/edits/revokes; UI never offers an action the server would 403.

### Chunk 11 — Multi-user verification & release prep 🔴
- **Goal:** end-to-end validation before shipping Phase 2.
- **Work:** extend `backend/tests` (migration backfill, role enforcement, sync scoping isolation, invite accept, password change, admin management). Two-user manual scenario: admin invites B via link → B accepts → A shares project (read-write) → B sees it under Shared, can add cards but not delete project / edit buckets → A revokes → B's cache clears on sync. Self-service password-change scenario. Run migration against a copy of real prod data. Full pytest + `npm run build`.
- **Depends on:** Chunks 3–10.
- **Done when:** all tests green; manual scenarios pass; migration verified on real data copy.

---

## At-a-glance order & dependencies

| # | Chunk | Depends on | Risk |
|---|-------|-----------|------|
| 1 | Quick UI fixes | — | 🟢 |
| 2 | Drag-and-drop | — | 🟡 |
| 3 | Data model + migration | — | 🔴 |
| 4 | Auth / users / invites / password | 3 | 🟡 |
| 5 | Sharing API + authz helper | 3, 4 | 🟡 |
| 6 | Sync scoping + revocation | 3–5 | 🔴 |
| 7 | MCP / assistant scoping | 3–6 | 🟡 |
| 8 | FE: auth screens / sign out / password | 4 | 🟢 |
| 9 | FE: sidebar + nav controls | 5 | 🟡 |
| 10 | FE: admin panel + sharing UI | 4, 5, 9 | 🟡 |
| 11 | Multi-user verification | 3–10 | 🔴 |

Chunks 1–2 (Phase 1) and 3 can begin immediately and in parallel. Everything else follows the dependency column.
