<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { acceptInvite, getInviteInfo, type InviteInfo } from '$lib/api';
  import { setSession } from '$lib/auth';

  const inviteToken = $derived($page.params.token);

  let info = $state<InviteInfo | null>(null);
  let loadError = $state('');
  let checking = $state(true);

  let username = $state('');
  let password = $state('');
  let confirm = $state('');
  let error = $state('');
  let busy = $state(false);

  const tooShort = $derived(password.length > 0 && password.length < 8);
  const mismatch = $derived(confirm.length > 0 && confirm !== password);
  const valid = $derived(
    username.trim().length > 0 && password.length >= 8 && confirm === password
  );

  // Validate the link as soon as we have the token.
  $effect(() => {
    const t = inviteToken;
    if (!t) return;
    checking = true;
    loadError = '';
    let cancelled = false;
    getInviteInfo(t)
      .then((i) => !cancelled && (info = i))
      .catch((e) => !cancelled && (loadError = e instanceof Error ? e.message : 'Invalid invite'))
      .finally(() => !cancelled && (checking = false));
    return () => {
      cancelled = true;
    };
  });

  async function submit(e: Event) {
    e.preventDefault();
    if (!valid || !inviteToken) return;
    error = '';
    busy = true;
    try {
      const { token, username: user } = await acceptInvite(inviteToken, username.trim(), password);
      setSession(token, user);
      await goto('/');
    } catch (err) {
      error = err instanceof Error ? err.message : 'Could not accept the invite';
    } finally {
      busy = false;
    }
  }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit}>
    <h1>You're invited 🎉</h1>

    {#if checking}
      <p class="muted">Checking your invite…</p>
    {:else if loadError}
      <p class="err">{loadError}</p>
      <a class="btn" href="/">Go to sign in</a>
    {:else}
      <p class="muted">
        Create your account to join the board{#if info?.role === 'admin'}{' '}as an
          <strong>admin</strong>{/if}.
      </p>

      <label>
        <span>Username</span>
        <input
          type="text"
          bind:value={username}
          placeholder="Choose a username"
          autocomplete="username"
        />
      </label>

      <label>
        <span>Password</span>
        <input
          type="password"
          bind:value={password}
          placeholder="At least 8 characters"
          autocomplete="new-password"
        />
        {#if tooShort}<small class="hint err">Must be at least 8 characters.</small>{/if}
      </label>

      <label>
        <span>Confirm password</span>
        <input
          type="password"
          bind:value={confirm}
          placeholder="Re-enter password"
          autocomplete="new-password"
        />
        {#if mismatch}<small class="hint err">Passwords don’t match.</small>{/if}
      </label>

      {#if error}<p class="err">{error}</p>{/if}

      <button class="btn btn-primary" type="submit" disabled={busy || !valid}>
        {busy ? 'Creating account…' : 'Accept invite'}
      </button>
    {/if}
  </form>
</div>

<style>
  .wrap {
    display: grid;
    place-items: center;
    height: 100vh;
    height: 100dvh;
    padding: 1rem;
  }
  .card {
    width: min(380px, 100%);
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1.75rem;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  h1 {
    margin: 0;
    font-size: 1.4rem;
  }
  p {
    margin: 0;
    font-size: 0.9rem;
  }
  label {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    font-size: 0.85rem;
  }
  label > span {
    color: var(--text-dim);
  }
  .hint {
    font-size: 0.78rem;
  }
  .err {
    color: var(--danger);
  }
  a.btn {
    text-align: center;
    text-decoration: none;
  }
</style>
