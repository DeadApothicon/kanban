<script lang="ts">
  import { login } from '../api';
  import { setSession } from '../auth';

  let username = $state('');
  let password = $state('');
  let error = $state('');
  let busy = $state(false);

  async function submit(e: Event) {
    e.preventDefault();
    error = '';
    busy = true;
    try {
      const { token, username: user } = await login(username.trim(), password);
      setSession(token, user);
    } catch (err) {
      error = err instanceof Error ? err.message : 'Login failed';
    } finally {
      busy = false;
    }
  }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit}>
    <h1>Personal Kanban</h1>
    <p class="muted">Sign in to this device.</p>
    <input
      type="text"
      bind:value={username}
      placeholder="Username"
      autocomplete="username"
      aria-label="Username"
    />
    <input
      type="password"
      bind:value={password}
      placeholder="Password"
      autocomplete="current-password"
      aria-label="Password"
    />
    {#if error}<p class="err">{error}</p>{/if}
    <button class="btn btn-primary" type="submit" disabled={busy || !username || !password}>
      {busy ? 'Signing in…' : 'Sign in'}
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
    width: min(360px, 100%);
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
  .err {
    color: var(--danger);
  }
</style>
