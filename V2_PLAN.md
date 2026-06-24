# Kanban PM — v2 Implementation Plan

A phased, implementation-ready plan for v2, derived from the **Queued** bucket. Written to be handed to Claude Code: each item names the files to touch, the root cause / data-model changes, and acceptance criteria.

## Context (current state)

- **Stack:** SvelteKit + TypeScript + Dexie (IndexedDB) PWA on the frontend; FastAPI + SQLite on the backend; a separate MCP container (OAuth 2.1) for AI access. Two/three Docker containers behind host Caddy.
- **Single-user today:** one `account` row (CHECK id = 1), argon2 hash, long-lived JWT in `localStorage`. No ownership on data.
- **Sync:** every local mutation writes to IndexedDB, stamps `updated_at`, marks row `dirty`; `POST /sync` upserts with entity-level last-write-wins and a server-wide monotonic `seq`; pulls return all rows with `seq > last_seen_seq` (no per-user scoping).
- **Moving cards today:** there is **no drag-and-drop**. Cards move via a `<select>` bucket picker inside the card editor (`CardEditor.svelte`); buckets reorder via ◀ ▶ arrow buttons. This is why "fix drag" and "add drag-and-drop" are effectively the same deliverable.

## Decisions locked in for this plan

- **Phasing:** Phase 1 = bugs + small UX wins (ship fast). Phase 2 = multi-user + sharing (larger rework).
- **Migration:** on upgrade, the existing single account becomes the **admin** user; all existing projects are assigned to that user as **owner**. Fully backward-compatible.
- **Invites are manual, link-based — no email.** The admin generates a one-time invite link/token and hands it to the new user out-of-band (chat, in person, etc.). No mail infrastructure is added. Email-based invites can be layered on later.
- **Users can change their own password** (self-service), in addition to admin-initiated resets.
- **Depth:** detailed, file-level spec with acceptance criteria.

---

# Phase 1 — Bugs & UX (small, ship first)

Low risk, no schema or sync changes. Can all land in one PR.

## 1.1 Fix tags showing hashtag (Bug, low)

**Root cause:** `frontend/src/routes/+page.svelte` line ~156 hardcodes a `#` in the tag-filter option label:

```svelte
<option value={tag}>#{tag}</option>
```

**Fix:** render the tag name without the prefix — `<option value={tag}>{tag}</option>`. Keep `value={tag}` unchanged so filtering still works.

**Acceptance:** the tag-filter dropdown lists tag names with no leading `#`; selecting one still filters cards correctly; "All tags" still clears the filter.

## 1.2 Auto-focus the card title (Feature)

**Root cause:** in `frontend/src/lib/components/CardEditor.svelte` the title `<input>` (line ~125) is not focused when the editor opens.

**Fix:** focus the title input on mount. Use a Svelte action or `onMount` to call `inputEl.focus()` (and optionally `.select()` when editing an existing card). Ensure it works in both the desktop modal and the mobile sheet, and after the open transition so focus isn't stolen.

**Acceptance:** opening **New Card** places the cursor in the Title field immediately; typing goes straight into the title with no extra click.

## 1.3 Fix 'Due Date' sizing (Bug, low)

**Root cause:** `CardEditor.svelte` line ~144, `<input type="date">` sits in the two-column `.row` (with Priority) but renders wider/thicker than sibling inputs and overflows the sheet on mobile — native date inputs don't inherit `width`/`box-sizing` the way text inputs do.

**Fix (CSS in `CardEditor.svelte`):** give the date input `width: 100%; box-sizing: border-box;` and match the padding/height/border of the other inputs (the Priority `<select>` and text inputs). Verify the `.row` flex children share equal width and nothing overflows at the 720px mobile breakpoint.

**Acceptance:** the date box matches the height and width of the Priority and Title inputs and stays within the sheet on mobile and desktop.

## 1.4 Drag-and-drop cards between buckets (Bug + Feature — combined)

> Combines "Fix drag between buckets on desktop" (medium) and "Add drag and drop functionality of cards between buckets". There is no working DnD today, so this is one build, not a fix.

**Current files:**
- `CardItem.svelte` — a `<button>` per card (no `draggable`).
- `BucketColumn.svelte` — filters/renders cards for a bucket; imports `moveCard`.
- `Board.svelte` — lays out bucket columns.
- `data.ts` — `moveCard(cardId, toBucketId, position)` already exists and is the write path.

**Approach:** implement pointer-based drag-and-drop that works on **both desktop (mouse) and touch**, reusing `moveCard`.
- Make each card draggable; on drop over a target bucket (and position within it), call `moveCard(card.id, targetBucketId, newPosition)`.
- Show a drop indicator / placeholder where the card will land; auto-scroll columns near edges on long boards.
- Recompute `position` for affected cards so ordering persists through sync (positions are synced fields).
- Keep the existing bucket `<select>` in the card editor as an accessible fallback.
- Prefer a small, well-maintained Svelte DnD approach (e.g. a pointer-event handler or a library compatible with Svelte 5 runes — the codebase uses `$state`). Avoid native HTML5 drag events alone, since they don't work on touch.

**Acceptance:**
- A card can be dragged from one bucket to another on desktop (mouse) and persists after reload/sync.
- A card can be reordered within a bucket and the order persists.
- Touch drag works on mobile.
- Concurrent edits still resolve via existing LWW sync; no card is lost on drop.

**Phase-1 verification step:** manual pass on desktop + mobile viewport; reload to confirm persistence; run frontend build (`npm run build`) and existing backend tests.

---

# Phase 2 — Multi-user, sharing & permissions

The large item. Touches data model, auth, sync scoping, MCP/OAuth, and a sizable frontend rework. Build in the sub-phase order below — each is independently testable.

## 2.0 Concepts & roles

- **Installation admin:** created on first run; can manage all users.
- **Standard user:** normal account; owns their own projects.
- **Per-project roles:** `owner`, `read-write`, `read`.
  - `read` — view only.
  - `read-write` — create/edit cards; **cannot** delete the project or change board structure (add/remove/rename/reorder buckets).
  - `owner` — full control, including sharing, structure, and deletion.

## 2.1 Data model (backend — `db.py`, `models.py`)

New / changed tables:

- **`users`** — replaces the single-row `account`. Fields: `id` (uuid), `username` (unique), `password_hash`, `role` (`admin` | `standard`), `created_at`, `updated_at`, `disabled` (bool). Keep argon2 hashing.
- **`invites`** — `id`, `label` (optional note, e.g. intended person's name — not used to send anything), `token_hash`, `role`, `created_by`, `created_at`, `expires_at`, `accepted_at?`. Backs the manual link-based invite flow (no email).
- **`project_members`** (sharing/ACL) — `project_id`, `user_id`, `role` (`owner` | `read-write` | `read`), `created_at`. Composite PK (`project_id`, `user_id`). The creator is inserted as `owner`.
- **`projects`** — add `owner_id` (denormalized convenience; canonical access is via `project_members`).
- Buckets/cards inherit access from their project (no per-row owner needed beyond existing `origin`).

Add indexes: `project_members(user_id)`, `project_members(project_id)`, `invites(token_hash)`.

**Schema migration (in `init_db` / migration step):**
1. Create new tables.
2. If an `account` row exists: insert it into `users` with a generated uuid and `role='admin'`; carry over `username`, `password_hash`, timestamps.
3. Insert one `project_members` row per existing project: (`project_id`, admin `user_id`, `owner`); set `projects.owner_id` = admin id.
4. Keep the old `account` table readable during transition or drop after backfill (idempotent, guarded like the existing `origin` column migration).

## 2.2 Auth & account lifecycle (`auth.py`, `main.py`, `models.py`)

- **First-run setup** still creates one account, but now stamps `role='admin'` in `users`. `GET /auth/status` returns `{configured}` as before (configured = any user exists).
- **Login** resolves against `users` by username; JWT payload carries `user_id` and `role` (not just username). Keep the persisted `JWT_SECRET` behavior.
- **Invite flow (manual, no email):**
  - `POST /admin/invites` (admin only) → creates an invite and **returns a one-time link/token in the response** for the admin to copy and hand over manually. The server never sends mail.
  - `GET /auth/invite/{token}` → validates the token (exists, unexpired, unaccepted); `POST /auth/invite/{token}/accept` with username + password → creates a `standard` user and consumes the invite.
- **Self-service password change:** `POST /auth/change-password` (authenticated) with current + new password → verifies the current password (argon2) and updates the hash for the logged-in user. New password subject to the same min-length rule as setup.
- **Admin user management** (admin only): `GET /admin/users`, `PATCH /admin/users/{id}` (change role, disable/enable), `POST /admin/users/{id}/reset-password` (admin-initiated reset, distinct from the self-service change above), `DELETE /admin/users/{id}` (or disable). Guard every admin route with a role check dependency.
- **Authorization helper:** a dependency that, given the current `user_id` and a `project_id`, returns the user's effective role (or 403). Reuse it across sync, the assistant API, and admin routes.

## 2.3 Sharing API (`main.py`, `models.py`)

- `GET /api/projects` returns only projects the user is a member of, split or tagged as **personal** (owner) vs **shared**.
- `POST /projects/{id}/shares` (owner only) — add a member by username with a role.
- `PATCH /projects/{id}/shares/{user_id}` — change a member's role.
- `DELETE /projects/{id}/shares/{user_id}` — revoke access.
- Enforce role on every mutation: `read` blocks all writes; `read-write` blocks project delete + structural bucket changes (create/delete/rename/reorder buckets) → 403; `owner` allowed.

## 2.4 Sync scoping (`sync.py`) — **highest-risk change**

Today pulls return **all** rows with `seq > last_seen_seq`. With multiple users this would leak every user's data. Required changes:

- Scope pulls to projects the requesting user can access: for `projects`, `buckets`, `cards`, filter by membership (`project_id IN (SELECT project_id FROM project_members WHERE user_id = ?)`), still ordered by `seq` and gated by `last_seen_seq`.
- On push, validate the user may write each row's project/role before upsert; reject (or skip + report) rows they can't write.
- **Revocation/membership-change handling:** when a project is unshared, the client should drop those rows. Simplest correct approach: include an explicit "access revoked for project X" signal in the sync response (or a per-user access epoch) so the client deletes locally cached rows it can no longer see. Document this so the Dexie layer (`frontend/src/lib/sync.ts`, `db.ts`) handles removals, not just upserts.
- Keep entity-level LWW on `updated_at`.

> Note: `seq` is server-wide and monotonic. Per-user pulls filtering by `seq` still work because the cursor only advances past rows the user received; verify a newly-shared project's existing rows (older `seq`) are delivered — may need a membership-change to re-stamp `seq` or a separate "backfill on new share" path. Call this out and test it explicitly.

## 2.5 MCP / assistant API (`mcp-server/`, `backend/app/assistant.py`)

- OAuth already authenticates as a specific Kanban user, so the assistant should now operate within **that user's** accessible projects only. Apply the same authorization helper to `/api/*`.
- Keep the existing guardrail: AI-origin cards (`origin='ai'`) editable/deletable only by the assistant; AI may move any card it can access and create projects/buckets/cards within its permissions.
- Verify the registry/MCP tools still resolve projects by name within the user's scope (ambiguous name → 409).

## 2.6 Frontend rework

**Setup / onboarding (`Setup.svelte`, `Login.svelte`):**
- First-run setup wording: "create the admin account."
- New **invite acceptance** route/screen for invited users (username + password from an invite link).

**Sidebar (`Sidebar.svelte`):**
- Two sections: personal projects at top, then a **"Shared"** subheading with shared projects underneath.
- Indicate role on shared projects (e.g. read-only badge) and hide structural controls when the user lacks permission.

**Bottom-right controls (replacing the current admin slider):**
- Replace the admin slider with a **padlock icon** (open/closed) occupying half the nav width — closed = current "admin mode off" behavior (structural-edit guard). Note: the existing admin toggle is a per-device fat-finger guard, not a security boundary; keep that meaning, just restyle as a padlock.
- Other half: a **cog icon** opening **admin settings** — visible only to installation admins.
- **Account area:** add a **Sign out** button (clears JWT + local session) and a **Change password** control (current + new password) calling `POST /auth/change-password`. The existing `AccountSettings.svelte` is the natural home for the change-password form.

**Admin settings panel (new component):**
- List users; **invite user** → generates a one-time link shown in a dialog with a **Copy link** button (admin sends it manually — no email); remove/disable access; reset password; change role (standard/admin).

**Sharing UI (on a project, owner only):**
- Pick from a list of users; assign `read` / `read-write` / `owner`; edit or revoke existing members.

**Permission-aware UI:** disable/hide create/edit/delete and structural controls based on the user's effective project role (mirror server enforcement so the UI never offers a blocked action).

## 2.7 Phase 2 verification

- Backend tests: extend `backend/tests` for multi-user — migration backfill, role enforcement (read/read-write/owner), sync scoping (user A cannot see user B's data), invite accept, admin user management.
- A two-user manual scenario: admin generates an invite link, B accepts it and sets a username/password; A shares a project with B (read-write); B sees it under "Shared", can add cards, cannot delete the project or edit buckets; A revokes; B's cached copy disappears on next sync.
- Self-service password change: B changes their own password (wrong current password rejected), is able to log in with the new one, and the old one no longer works.
- Confirm the single-account → admin migration on a copy of existing prod data before release.
- Run frontend build and full backend pytest suite.

---

# Suggested sequencing

1. **Phase 1** (1.1–1.4) — one PR, ships immediately.
2. **Phase 2** in order: 2.1 data model + migration → 2.2 auth/invites → 2.3 sharing API → 2.4 sync scoping → 2.5 MCP → 2.6 frontend → 2.7 verification. Each sub-phase is independently testable; do **not** deploy 2.4 without 2.1–2.3 in place.

# Open risks to watch

- **Sync scoping + revocation** (2.4) is the riskiest change and the most likely source of data-leak or stale-cache bugs — give it dedicated tests.
- **Newly-shared existing rows** with old `seq` values must still reach the new member; verify the backfill path.
- **Migration** must be idempotent and tested against real existing data before release.
