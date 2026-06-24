<script lang="ts">
  import { setupAccount } from '../api';
  import { setSession } from '../auth';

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

  async function submit(e: Event) {
    e.preventDefault();
    if (!valid) return;
    error = '';
    busy = true;
    try {
      const { token, username: user } = await setupAccount(username.trim(), password);
      setSession(token, user);
    } catch (err) {
      error = err instanceof Error ? err.message : 'Setup failed';
    } finally {
      busy = false;
    }
  }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit}>
    <h1>Welcome 👋</h1>
    <p class="muted">
      Create the <strong>admin account</strong> to get started. This is a one-time
      setup — the admin can later invite other people to the board.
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
      {busy ? 'Creating account…' : 'Create account'}
    </button>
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
</style>
