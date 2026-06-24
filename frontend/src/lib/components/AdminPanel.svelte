<script lang="ts">
  import {
    adminListUsers,
    adminCreateInvite,
    adminUpdateUser,
    adminResetPassword,
    adminDeleteUser,
    type AdminUser
  } from '../api';
  import { me } from '../auth';

  interface Props {
    onclose: () => void;
  }
  let { onclose }: Props = $props();

  let users = $state<AdminUser[]>([]);
  let error = $state<string | null>(null);
  let busy = $state(false);

  // Invite
  let inviteRole = $state('user');
  let inviteLink = $state<string | null>(null);
  let copied = $state(false);

  async function load() {
    try {
      users = await adminListUsers();
      error = null;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Failed to load users';
    }
  }

  $effect(() => {
    load();
  });

  async function createInvite() {
    busy = true;
    error = null;
    try {
      const inv = await adminCreateInvite(inviteRole);
      inviteLink = `${location.origin}${inv.accept_path}`;
      copied = false;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Failed to create invite';
    } finally {
      busy = false;
    }
  }

  async function copyLink() {
    if (!inviteLink) return;
    try {
      await navigator.clipboard.writeText(inviteLink);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      /* clipboard blocked */
    }
  }

  async function setRole(u: AdminUser, role: string) {
    if (role === u.role) return;
    await act(() => adminUpdateUser(u.id, { role }));
  }

  async function toggleDisabled(u: AdminUser) {
    await act(() => adminUpdateUser(u.id, { disabled: !u.disabled }));
  }

  async function resetPassword(u: AdminUser) {
    const pw = prompt(`New password for "${u.username}" (min 8 characters):`);
    if (!pw) return;
    if (pw.length < 8) {
      error = 'Password must be at least 8 characters.';
      return;
    }
    await act(() => adminResetPassword(u.id, pw), `Password reset for ${u.username}.`);
  }

  async function remove(u: AdminUser) {
    if (!confirm(`Delete user "${u.username}"? This cannot be undone.`)) return;
    await act(() => adminDeleteUser(u.id));
  }

  let notice = $state<string | null>(null);
  async function act(fn: () => Promise<unknown>, ok?: string) {
    busy = true;
    error = null;
    try {
      await fn();
      await load();
      if (ok) {
        notice = ok;
        setTimeout(() => (notice = null), 2000);
      }
    } catch (e) {
      error = e instanceof Error ? e.message : 'Action failed';
    } finally {
      busy = false;
    }
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') onclose();
  }
</script>

<svelte:window onkeydown={onKey} />

<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
<div class="backdrop" onclick={onclose}>
  <section class="modal" onclick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
    <header>
      <h2>Admin settings</h2>
      <button class="btn-icon" onclick={onclose} aria-label="Close">✕</button>
    </header>

    <div class="body">
      {#if error}<p class="err">{error}</p>{/if}
      {#if notice}<p class="ok" role="status">{notice}</p>{/if}

      <section class="block">
        <h3>Invite someone</h3>
        <div class="inviterow">
          <select bind:value={inviteRole} aria-label="Invite role">
            <option value="user">User</option>
            <option value="admin">Admin</option>
          </select>
          <button class="btn btn-primary" onclick={createInvite} disabled={busy}>
            Create invite link
          </button>
        </div>
        {#if inviteLink}
          <div class="copyrow">
            <code class="mono">{inviteLink}</code>
            <button class="btn" onclick={copyLink}>{copied ? 'Copied ✓' : 'Copy link'}</button>
          </div>
          <p class="muted small">Share this one-time link. It expires once used.</p>
        {/if}
      </section>

      <section class="block">
        <h3>Users</h3>
        <ul class="users">
          {#each users as u (u.id)}
            <li class:disabled={u.disabled}>
              <div class="umeta">
                <span class="uname">
                  {u.username}
                  {#if $me && u.id === $me.id}<span class="you">you</span>{/if}
                  {#if u.disabled}<span class="badge">disabled</span>{/if}
                </span>
              </div>
              <div class="uactions">
                <select
                  value={u.role}
                  onchange={(e) => setRole(u, (e.currentTarget as HTMLSelectElement).value)}
                  disabled={busy}
                  aria-label="Role for {u.username}"
                >
                  <option value="user">User</option>
                  <option value="admin">Admin</option>
                </select>
                <button class="btn-link" onclick={() => toggleDisabled(u)} disabled={busy}>
                  {u.disabled ? 'Enable' : 'Disable'}
                </button>
                <button class="btn-link" onclick={() => resetPassword(u)} disabled={busy}>
                  Reset password
                </button>
                <button class="btn-link danger" onclick={() => remove(u)} disabled={busy}>
                  Delete
                </button>
              </div>
            </li>
          {/each}
        </ul>
      </section>
    </div>

    <footer>
      <span class="spacer"></span>
      <button class="btn" onclick={onclose}>Close</button>
    </footer>
  </section>
</div>

<style>
  .backdrop {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    z-index: 60;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1.5rem;
  }
  .modal {
    width: min(560px, 100%);
    max-height: 88vh;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.75rem 1rem;
    border-bottom: 1px solid var(--border);
  }
  header h2 {
    margin: 0;
    font-size: 1.05rem;
  }
  .body {
    padding: 1rem 1.25rem;
    overflow-y: auto;
  }
  .block {
    margin-bottom: 1.5rem;
  }
  .block h3 {
    margin: 0 0 0.6rem;
    font-size: 0.95rem;
  }
  .inviterow {
    display: flex;
    gap: 0.5rem;
  }
  select {
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: inherit;
    font-size: 0.85rem;
  }
  .copyrow {
    display: flex;
    gap: 0.4rem;
    margin-top: 0.5rem;
  }
  .mono {
    flex: 1;
    min-width: 0;
    overflow-x: auto;
    white-space: nowrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.78rem;
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border-radius: var(--radius);
  }
  .users {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .users li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    flex-wrap: wrap;
    padding: 0.5rem 0.6rem;
    background: var(--bg-elev-2);
    border-radius: var(--radius);
  }
  .users li.disabled {
    opacity: 0.55;
  }
  .uname {
    font-weight: 600;
    font-size: 0.88rem;
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
  }
  .you,
  .badge {
    font-size: 0.65rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-dim);
    background: var(--bg);
    border-radius: 999px;
    padding: 0.05rem 0.4rem;
  }
  .uactions {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .btn-link {
    background: none;
    border: none;
    color: var(--accent, #6366f1);
    cursor: pointer;
    font-size: 0.8rem;
    padding: 0.2rem 0.2rem;
  }
  .btn-link.danger {
    color: var(--danger);
  }
  .small {
    font-size: 0.75rem;
    margin: 0.4rem 0 0;
  }
  .err {
    color: var(--danger);
    font-size: 0.82rem;
  }
  .ok {
    color: var(--accent, #4ade80);
    font-size: 0.82rem;
  }
  footer {
    display: flex;
    align-items: center;
    padding: 0.75rem 1rem;
    border-top: 1px solid var(--border);
  }
  .spacer {
    flex: 1;
  }
</style>
