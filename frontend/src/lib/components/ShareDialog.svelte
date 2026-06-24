<script lang="ts">
  import {
    listShares,
    listUsersBasic,
    addShare,
    updateShare,
    removeShare,
    type ProjectMember,
    type BasicUser
  } from '../api';

  interface Props {
    projectId: string;
    projectName: string;
    onclose: () => void;
  }
  let { projectId, projectName, onclose }: Props = $props();

  let members = $state<ProjectMember[]>([]);
  let allUsers = $state<BasicUser[]>([]);
  let error = $state<string | null>(null);
  let busy = $state(false);

  let addUserId = $state('');
  let addRole = $state('read');

  // Users not already members — candidates to add.
  const candidates = $derived(
    allUsers.filter((u) => !members.some((m) => m.user_id === u.id))
  );

  async function load() {
    try {
      [members, allUsers] = await Promise.all([listShares(projectId), listUsersBasic()]);
      error = null;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Failed to load sharing';
    }
  }

  $effect(() => {
    load();
  });

  async function act(fn: () => Promise<unknown>) {
    busy = true;
    error = null;
    try {
      await fn();
      await load();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Action failed';
    } finally {
      busy = false;
    }
  }

  async function add() {
    if (!addUserId) return;
    const uid = addUserId;
    addUserId = '';
    await act(() => addShare(projectId, uid, addRole));
  }

  async function changeRole(m: ProjectMember, role: string) {
    if (role === m.role) return;
    await act(() => updateShare(projectId, m.user_id, role));
  }

  async function revoke(m: ProjectMember) {
    if (!confirm(`Remove ${m.username} from "${projectName}"?`)) return;
    await act(() => removeShare(projectId, m.user_id));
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
      <h2>Share “{projectName}”</h2>
      <button class="btn-icon" onclick={onclose} aria-label="Close">✕</button>
    </header>

    <div class="body">
      {#if error}<p class="err">{error}</p>{/if}

      <ul class="members">
        {#each members as m (m.user_id)}
          <li>
            <span class="name">{m.username}</span>
            {#if m.is_owner}
              <span class="owner-badge">Owner</span>
            {:else}
              <select
                value={m.role}
                onchange={(e) => changeRole(m, (e.currentTarget as HTMLSelectElement).value)}
                disabled={busy}
                aria-label="Role for {m.username}"
              >
                <option value="read">Read</option>
                <option value="read-write">Read/write</option>
                <option value="owner">Owner</option>
              </select>
              <button class="btn-link danger" onclick={() => revoke(m)} disabled={busy}>
                Remove
              </button>
            {/if}
          </li>
        {/each}
      </ul>

      <div class="add">
        {#if candidates.length === 0}
          <p class="muted small">No other users to add. Invite people from Admin settings.</p>
        {:else}
          <select bind:value={addUserId} aria-label="User to add" disabled={busy}>
            <option value="">Add a person…</option>
            {#each candidates as u (u.id)}
              <option value={u.id}>{u.username}</option>
            {/each}
          </select>
          <select bind:value={addRole} aria-label="Role" disabled={busy}>
            <option value="read">Read</option>
            <option value="read-write">Read/write</option>
            <option value="owner">Owner</option>
          </select>
          <button class="btn btn-primary" onclick={add} disabled={busy || !addUserId}>Add</button>
        {/if}
      </div>
    </div>

    <footer>
      <span class="spacer"></span>
      <button class="btn" onclick={onclose}>Done</button>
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
    width: min(460px, 100%);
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
  }
  .members {
    list-style: none;
    padding: 0;
    margin: 0 0 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .members li {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border-radius: var(--radius);
  }
  .members .name {
    flex: 1;
    font-size: 0.88rem;
    font-weight: 600;
  }
  .owner-badge {
    font-size: 0.7rem;
    color: var(--text-dim);
  }
  select {
    padding: 0.4rem 0.5rem;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: inherit;
    font-size: 0.82rem;
  }
  .add {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    border-top: 1px solid var(--border);
    padding-top: 0.85rem;
  }
  .add select {
    background: var(--bg-elev-2);
  }
  .btn-link {
    background: none;
    border: none;
    color: var(--accent, #6366f1);
    cursor: pointer;
    font-size: 0.8rem;
    padding: 0.2rem;
  }
  .btn-link.danger {
    color: var(--danger);
  }
  .err {
    color: var(--danger);
    font-size: 0.82rem;
  }
  .small {
    font-size: 0.78rem;
    margin: 0;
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
