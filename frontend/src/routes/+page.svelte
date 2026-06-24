<script lang="ts">
  import { me, token } from '$lib/auth';
  import { getAuthStatus, getMe } from '$lib/api';
  import Login from '$lib/components/Login.svelte';
  import Setup from '$lib/components/Setup.svelte';
  import Board from '$lib/components/Board.svelte';
  import Sidebar from '$lib/components/Sidebar.svelte';
  import CardEditor from '$lib/components/CardEditor.svelte';
  import AccountSettings from '$lib/components/AccountSettings.svelte';
  import AdminPanel from '$lib/components/AdminPanel.svelte';
  import ShareDialog from '$lib/components/ShareDialog.svelte';
  import SyncIndicator from '$lib/components/SyncIndicator.svelte';
  import { activeTagFilter, cards, projectBuckets, projects, selectedProjectId } from '$lib/stores';
  import { startSync } from '$lib/sync';
  import type { Card } from '$lib/types';

  // Start the sync loop once authenticated; tear it down on logout. Keyed on
  // the token so it also fires right after a fresh login (not just app open).
  $effect(() => {
    if (!$token) return;
    const stop = startSync();
    return stop;
  });

  // Load the signed-in user's identity + installation role for role-aware nav.
  $effect(() => {
    if (!$token) {
      me.set(null);
      return;
    }
    let cancelled = false;
    getMe()
      .then((u) => !cancelled && me.set(u))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  });

  // When unauthenticated, ask the server whether first-run setup is needed.
  // null = still checking; true = show Setup; false = show Login. Re-runs on
  // every auth change, so after sign-out it re-checks (and shows Login, since
  // the account now exists) rather than reusing the stale pre-setup answer.
  let needsSetup = $state<boolean | null>(null);
  $effect(() => {
    if ($token) {
      needsSetup = null;
      return;
    }
    let cancelled = false;
    getAuthStatus()
      .then((s) => !cancelled && (needsSetup = !s.configured))
      // Offline / unreachable: fall back to the login screen.
      .catch(() => !cancelled && (needsSetup = false));
    return () => {
      cancelled = true;
    };
  });

  // Ensure a project is always selected when possible.
  $effect(() => {
    if ($projects.length && !$projects.some((p) => p.id === $selectedProjectId)) {
      selectedProjectId.set($projects[0].id);
    }
  });

  const currentProject = $derived($projects.find((p) => p.id === $selectedProjectId) ?? null);

  // Distinct tags across the visible project, for the filter.
  const projectTags = $derived(
    Array.from(
      new Set($cards.filter((c) => c.project_id === $selectedProjectId).flatMap((c) => c.tags))
    ).sort()
  );

  // --- mobile header paging state ---
  let pageInfo = $state({ index: 0, total: 0, name: '' });

  // --- slide-out sidebar drawer (mobile) ---
  let sidebarOpen = $state(false);

  // --- account placeholder modal ---
  let accountOpen = $state(false);
  let adminOpen = $state(false);
  let shareTarget = $state<{ id: string; name: string } | null>(null);

  // --- swipe-left on the drawer to close it (mobile) ---
  let drawerStartX = 0;
  let drawerStartY = 0;
  let drawerTracking = false;

  function onDrawerTouchStart(e: TouchEvent) {
    if (e.touches.length !== 1) {
      drawerTracking = false;
      return;
    }
    drawerTracking = true;
    drawerStartX = e.touches[0].clientX;
    drawerStartY = e.touches[0].clientY;
  }

  function onDrawerTouchEnd(e: TouchEvent) {
    if (!drawerTracking) return;
    drawerTracking = false;
    const t = e.changedTouches[0];
    const dx = t.clientX - drawerStartX;
    const dy = t.clientY - drawerStartY;
    // Clear leftward swipe (horizontal, not a vertical project-list scroll).
    if (dx < -55 && Math.abs(dx) > Math.abs(dy) * 1.3) sidebarOpen = false;
  }

  // --- card editor state ---
  let editorOpen = $state(false);
  let editingCard = $state<Card | null>(null);
  let editorBucketId = $state('');

  function openCard(card: Card | null, bucketId: string) {
    editingCard = card;
    editorBucketId = bucketId;
    editorOpen = true;
  }
  function closeEditor() {
    editorOpen = false;
    editingCard = null;
  }
</script>

{#if !$token}
  {#if needsSetup === null}
    <div class="boot"><span class="muted">Loading…</span></div>
  {:else if needsSetup}
    <Setup />
  {:else}
    <Login />
  {/if}
{:else}
  <div class="app">
    <header class="topbar">
      <!-- Menu button: opens the slide-out sidebar on mobile -->
      <button class="menu-btn" onclick={() => (sidebarOpen = !sidebarOpen)} aria-label="Toggle menu">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <line x1="3" y1="6" x2="21" y2="6" />
          <line x1="3" y1="12" x2="21" y2="12" />
          <line x1="3" y1="18" x2="21" y2="18" />
        </svg>
      </button>

      <!-- Current project + (mobile) bucket position indicator -->
      <div class="context">
        <span class="pname">{currentProject?.name ?? 'No project'}</span>
        {#if pageInfo.total > 0}
          <span class="bucket-pos">
            <span class="bname">{pageInfo.name}</span>
            {#if pageInfo.total > 1}
              <span class="count muted">· {pageInfo.index + 1} / {pageInfo.total}</span>
            {/if}
          </span>
        {/if}
      </div>

      <div class="spacer"></div>

      {#if projectTags.length}
        <select
          class="tag-filter"
          value={$activeTagFilter ?? ''}
          onchange={(e) => {
            const v = (e.currentTarget as HTMLSelectElement).value;
            activeTagFilter.set(v || null);
          }}
          title="Filter by tag"
        >
          <option value="">All tags</option>
          {#each projectTags as tag}
            <option value={tag}>{tag}</option>
          {/each}
        </select>
      {/if}

      <SyncIndicator />
    </header>

    <div class="body">
      <!-- Backdrop only shows when the drawer is open on mobile -->
      {#if sidebarOpen}
        <!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
        <div
          class="scrim"
          onclick={() => (sidebarOpen = false)}
          ontouchstart={onDrawerTouchStart}
          ontouchend={onDrawerTouchEnd}
        ></div>
      {/if}

      <div
        class="sidebar-wrap"
        class:open={sidebarOpen}
        ontouchstart={onDrawerTouchStart}
        ontouchend={onDrawerTouchEnd}
      >
        <Sidebar
          onnavigate={() => (sidebarOpen = false)}
          onaccount={() => (accountOpen = true)}
          onadmin={() => (adminOpen = true)}
          onshare={(id, name) => (shareTarget = { id, name })}
        />
      </div>

      <main class="main">
        {#if currentProject}
          {#key currentProject.id}
            <Board
              projectId={currentProject.id}
              onpage={(index, total, name) => (pageInfo = { index, total, name })}
              onopenmenu={() => (sidebarOpen = true)}
              onopenCard={openCard}
            />
          {/key}
        {:else}
          <div class="no-project">
            <p class="muted">
              {#if $projects.length === 0}
                No projects yet. Open the menu, enable <strong>Admin</strong> mode, and create one
                to get started.
              {:else}
                Select a project from the menu to begin.
              {/if}
            </p>
          </div>
        {/if}
      </main>
    </div>
  </div>

  {#if editorOpen}
    <CardEditor
      card={editingCard}
      bucketId={editorBucketId}
      projectId={$selectedProjectId ?? ''}
      buckets={$projectBuckets}
      onclose={closeEditor}
    />
  {/if}

  {#if accountOpen}
    <AccountSettings onclose={() => (accountOpen = false)} />
  {/if}

  {#if adminOpen}
    <AdminPanel onclose={() => (adminOpen = false)} />
  {/if}

  {#if shareTarget}
    <ShareDialog
      projectId={shareTarget.id}
      projectName={shareTarget.name}
      onclose={() => (shareTarget = null)}
    />
  {/if}
{/if}

<style>
  .boot {
    display: grid;
    place-items: center;
    height: 100vh;
    height: 100dvh;
  }
  .app {
    display: flex;
    flex-direction: column;
    /* Match the *visible* viewport. dvh tracks the area as mobile browser UI
       (address bar) shows/hides, so the layout always fits exactly — no page
       scroll. vh is the fallback for browsers without dvh. */
    height: 100vh;
    height: 100dvh;
    overflow: hidden;
  }
  .topbar {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    height: var(--header-h);
    padding: 0 0.75rem;
    border-bottom: 1px solid var(--border);
    background: var(--bg-elev);
    position: sticky;
    top: 0;
    z-index: 10;
  }
  .spacer {
    flex: 1;
  }
  .menu-btn {
    display: grid;
    place-items: center;
    padding: 0.35rem;
    border-radius: 8px;
    color: var(--text);
  }
  .menu-btn:hover {
    background: var(--bg-elev-2);
  }

  .context {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    min-width: 0;
  }
  .pname {
    font-weight: 600;
    font-size: 0.95rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .bucket-pos {
    display: none;
    align-items: baseline;
    gap: 0.3rem;
    white-space: nowrap;
  }
  .bname {
    font-size: 0.85rem;
    color: var(--text-dim);
  }
  .count {
    font-size: 0.75rem;
  }

  .tag-filter {
    width: auto;
    max-width: 130px;
    padding: 0.35rem 0.5rem;
  }

  .body {
    flex: 1;
    display: flex;
    min-height: 0;
    position: relative;
  }
  .sidebar-wrap {
    flex: 0 0 var(--sidebar-w);
    width: var(--sidebar-w);
    border-right: 1px solid var(--border);
    min-height: 0;
  }
  .main {
    flex: 1;
    min-width: 0;
    min-height: 0;
  }
  .no-project {
    display: grid;
    place-items: center;
    height: 100%;
    padding: 2rem;
    text-align: center;
  }
  .scrim {
    display: none;
  }

  /* Desktop: persistent sidebar, no menu button, single-line context. */
  @media (min-width: 721px) {
    .menu-btn {
      display: none;
    }
    .bucket-pos {
      display: none;
    }
  }

  /* Mobile: sidebar becomes an off-canvas drawer revealed by the menu button. */
  @media (max-width: 720px) {
    .bucket-pos {
      display: flex;
    }
    /* Keep the bottom of buckets / dots clear of the phone's rounded corners
       and home indicator (requires viewport-fit=cover, set in app.html). */
    .main {
      padding-bottom: env(safe-area-inset-bottom);
    }
    .sidebar-wrap {
      position: fixed;
      top: var(--header-h);
      left: 0;
      /* Height tied to the visible viewport so the footer (Admin/Account)
         stays on screen above any mobile browser chrome. */
      height: calc(100vh - var(--header-h));
      height: calc(100dvh - var(--header-h));
      z-index: 30;
      transform: translateX(-100%);
      transition: transform 0.22s ease;
      box-shadow: 2px 0 14px rgba(0, 0, 0, 0.5);
    }
    .sidebar-wrap.open {
      transform: translateX(0);
    }
    .scrim {
      display: block;
      position: fixed;
      top: var(--header-h);
      left: 0;
      right: 0;
      height: calc(100vh - var(--header-h));
      height: calc(100dvh - var(--header-h));
      background: rgba(0, 0, 0, 0.5);
      z-index: 25;
    }
  }
</style>
