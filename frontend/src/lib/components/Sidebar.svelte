<script lang="ts">
  import { createProject, deleteProject, moveProject, renameProject } from '../data';
  import { adminMode, projects, selectedProjectId } from '../stores';
  import { markPending, sync } from '../sync';

  interface Props {
    /** Called when the user picks a project — lets the parent close the mobile drawer. */
    onnavigate?: () => void;
    /** Called when the account placeholder is tapped. */
    onaccount?: () => void;
  }
  let { onnavigate, onaccount }: Props = $props();

  let renamingId = $state<string | null>(null);
  let nameDraft = $state('');

  async function add() {
    const name = prompt('New project name:');
    if (name && name.trim()) {
      const p = await createProject(name.trim());
      selectedProjectId.set(p.id);
      await markPending();
      void sync();
    }
  }

  function select(id: string) {
    selectedProjectId.set(id);
    onnavigate?.();
  }

  async function commitRename(id: string) {
    if (nameDraft.trim()) {
      await renameProject(id, nameDraft.trim());
      await markPending();
      void sync();
    }
    renamingId = null;
  }

  async function remove(id: string, name: string) {
    if (confirm(`Delete project "${name}" and everything in it?`)) {
      await deleteProject(id);
      if ($selectedProjectId === id) selectedProjectId.set(null);
      await markPending();
      void sync();
    }
  }

  async function move(id: string, dir: -1 | 1) {
    await moveProject(id, dir);
    await markPending();
    void sync();
  }
</script>

<aside class="sidebar">
  <div class="head">
    <span class="title">Projects</span>
    {#if $adminMode}
      <button class="btn-icon" title="New project" onclick={add}>＋</button>
    {/if}
  </div>

  <nav>
    {#each $projects as project, i (project.id)}
      <div class="item" class:active={project.id === $selectedProjectId}>
        {#if renamingId === project.id}
          <!-- svelte-ignore a11y_autofocus -->
          <input
            bind:value={nameDraft}
            onblur={() => commitRename(project.id)}
            onkeydown={(e) => e.key === 'Enter' && commitRename(project.id)}
            autofocus
          />
        {:else}
          <button class="name" onclick={() => select(project.id)}>
            {project.name}
          </button>
          {#if $adminMode}
            <div class="row-controls">
              <button class="btn-icon" title="Up" disabled={i === 0} onclick={() => move(project.id, -1)}>▲</button>
              <button class="btn-icon" title="Down" disabled={i === $projects.length - 1} onclick={() => move(project.id, 1)}>▼</button>
              <button class="btn-icon" title="Rename" onclick={() => { nameDraft = project.name; renamingId = project.id; }}>✎</button>
              <button class="btn-icon danger" title="Delete" onclick={() => remove(project.id, project.name)}>🗑</button>
            </div>
          {/if}
        {/if}
      </div>
    {/each}

    {#if $projects.length === 0}
      <p class="empty muted">
        {#if $adminMode}Use ＋ to create your first project.{:else}No projects. Enable Admin mode below to add one.{/if}
      </p>
    {/if}
  </nav>

  <footer class="foot">
    <label class="foot-item admin" title="Reveal structural edit controls (per device)">
      <span class="ico" aria-hidden="true">🛡️</span>
      <span class="lbl">Admin mode</span>
      <span class="switch">
        <input type="checkbox" bind:checked={$adminMode} aria-label="Admin mode" />
        <span class="track"></span>
      </span>
    </label>

    <button class="foot-item account" onclick={() => onaccount?.()}>
      <span class="ico" aria-hidden="true">👤</span>
      <span class="lbl">Account</span>
      <span class="hint muted">Sign in</span>
    </button>
  </footer>
</aside>

<style>
  .sidebar {
    width: 100%;
    height: 100%;
    background: var(--bg-elev);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.85rem 1rem;
    border-bottom: 1px solid var(--border);
    flex: 0 0 auto;
  }
  .title {
    font-weight: 600;
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-dim);
  }
  nav {
    padding: 0.4rem;
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
    overflow-y: auto;
    flex: 1 1 auto;
    min-height: 0;
  }
  .item {
    display: flex;
    align-items: center;
    border-radius: 8px;
    padding: 0.15rem 0.25rem;
  }
  .item.active {
    background: var(--bg-elev-2);
  }
  .name {
    flex: 1;
    text-align: left;
    padding: 0.45rem 0.5rem;
    border-radius: 6px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-controls {
    display: flex;
    gap: 0.05rem;
  }
  .row-controls .btn-icon {
    font-size: 0.7rem;
    padding: 0.2rem 0.3rem;
    color: var(--text-dim);
  }
  .row-controls .danger {
    color: var(--danger);
  }
  .empty {
    font-size: 0.82rem;
    padding: 0.75rem;
  }

  /* --- footer: admin toggle + account placeholder --- */
  .foot {
    flex: 0 0 auto;
    border-top: 1px solid var(--border);
    padding: 0.4rem;
    /* Lift the Account/Admin rows clear of the home indicator / rounded corner. */
    padding-bottom: calc(0.4rem + env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
  }
  .foot-item {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    width: 100%;
    padding: 0.6rem 0.6rem;
    border-radius: 8px;
    font-size: 0.9rem;
    text-align: left;
    cursor: pointer;
  }
  .foot-item:hover {
    background: var(--bg-elev-2);
  }
  .foot-item .ico {
    font-size: 1rem;
    width: 1.2rem;
    text-align: center;
  }
  .foot-item .lbl {
    flex: 1;
  }
  .foot-item .hint {
    font-size: 0.75rem;
  }

  /* iOS-style switch for admin mode */
  .switch {
    position: relative;
    width: 38px;
    height: 22px;
    flex: 0 0 auto;
  }
  .switch input {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    margin: 0;
    opacity: 0;
    cursor: pointer;
    z-index: 1;
  }
  .switch .track {
    position: absolute;
    inset: 0;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 999px;
    transition: background 0.15s ease;
  }
  .switch .track::after {
    content: '';
    position: absolute;
    top: 2px;
    left: 2px;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    background: var(--text-dim);
    transition: transform 0.15s ease, background 0.15s ease;
  }
  .switch input:checked + .track {
    background: var(--accent);
    border-color: var(--accent);
  }
  .switch input:checked + .track::after {
    transform: translateX(16px);
    background: #fff;
  }
</style>
