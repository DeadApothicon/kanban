<script lang="ts">
  import { createProject, deleteProject, renameProject } from '../data';
  import {
    adminMode,
    personalProjects,
    projects,
    selectedProjectId,
    sharedProjects
  } from '../stores';
  import { me, username } from '../auth';
  import { markPending, sync } from '../sync';
  import type { Project } from '../types';

  interface Props {
    /** Called when the user picks a project — lets the parent close the mobile drawer. */
    onnavigate?: () => void;
    /** Called when the account row is tapped. */
    onaccount?: () => void;
    /** Open the installation admin settings panel (admins only). */
    onadmin?: () => void;
    /** Open the sharing dialog for a project the user owns. */
    onshare?: (projectId: string, name: string) => void;
  }
  let { onnavigate, onaccount, onadmin, onshare }: Props = $props();

  let renamingId = $state<string | null>(null);
  let nameDraft = $state('');

  const isAdmin = $derived($me?.role === 'admin');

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

  function roleLabel(p: Project): string {
    return p.role === 'read' ? 'Read only' : p.role === 'read-write' ? 'Can edit' : '';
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
    {#each $personalProjects as project (project.id)}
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
          <button class="name" onclick={() => select(project.id)}>{project.name}</button>
          {#if $adminMode}
            <div class="row-controls">
              <button class="btn-icon" title="Share" onclick={() => onshare?.(project.id, project.name)}>👥</button>
              <button class="btn-icon" title="Rename" onclick={() => { nameDraft = project.name; renamingId = project.id; }}>✎</button>
              <button class="btn-icon danger" title="Delete" onclick={() => remove(project.id, project.name)}>🗑</button>
            </div>
          {/if}
        {/if}
      </div>
    {/each}

    {#if $sharedProjects.length}
      <div class="subhead">Shared with you</div>
      {#each $sharedProjects as project (project.id)}
        <div class="item" class:active={project.id === $selectedProjectId}>
          <button class="name" onclick={() => select(project.id)}>
            {project.name}
            <span class="role-badge" class:ro={project.role === 'read'}>{roleLabel(project)}</span>
          </button>
        </div>
      {/each}
    {/if}

    {#if $projects.length === 0}
      <p class="empty muted">
        {#if $adminMode}Use ＋ to create your first project.{:else}No projects yet. Tap the lock below to start editing, then add one.{/if}
      </p>
    {/if}
  </nav>

  <footer class="foot">
    <div class="nav-actions">
      <button
        class="navbtn lock"
        class:on={$adminMode}
        onclick={() => ($adminMode = !$adminMode)}
        title="Toggle structural editing (per device)"
        aria-pressed={$adminMode}
      >
        <span class="ico" aria-hidden="true">{$adminMode ? '🔓' : '🔒'}</span>
        <span class="lbl">{$adminMode ? 'Editing' : 'Edit layout'}</span>
      </button>
      {#if isAdmin}
        <button class="navbtn cog" onclick={() => onadmin?.()} title="Admin settings">
          <span class="ico" aria-hidden="true">⚙️</span>
          <span class="lbl">Admin</span>
        </button>
      {/if}
    </div>

    <button class="foot-item account" onclick={() => onaccount?.()}>
      <span class="ico" aria-hidden="true">👤</span>
      <span class="lbl">{$username ?? 'Account'}</span>
      <span class="hint muted">Account</span>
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
  .subhead {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-dim);
    padding: 0.75rem 0.6rem 0.3rem;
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
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .role-badge {
    font-size: 0.62rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--text-dim);
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 0.05rem 0.4rem;
    flex: 0 0 auto;
  }
  .role-badge.ro {
    color: var(--text-dim);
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

  .foot {
    flex: 0 0 auto;
    border-top: 1px solid var(--border);
    padding: 0.4rem;
    padding-bottom: calc(0.4rem + env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
  }
  .nav-actions {
    display: flex;
    gap: 0.3rem;
  }
  .navbtn {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.4rem;
    padding: 0.55rem 0.5rem;
    border-radius: 8px;
    font-size: 0.85rem;
    cursor: pointer;
    color: inherit;
    border: 1px solid var(--border);
    background: var(--bg);
  }
  .navbtn:hover {
    background: var(--bg-elev-2);
  }
  .navbtn.lock.on {
    border-color: var(--accent);
    color: var(--accent);
  }
  .navbtn .ico {
    font-size: 1rem;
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
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .foot-item .hint {
    font-size: 0.75rem;
  }
</style>
