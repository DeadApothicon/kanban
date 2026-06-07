<script lang="ts">
  import { clearToken, username } from '../auth';

  interface Props {
    onclose: () => void;
  }
  let { onclose }: Props = $props();

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') onclose();
  }

  function signOut() {
    if (confirm('Sign out of this device? Local data stays cached.')) {
      clearToken();
      onclose();
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
<div class="backdrop" onclick={onclose}>
  <section class="modal" onclick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
    <header>
      <h2>Account</h2>
      <button class="btn-icon" onclick={onclose} aria-label="Close">✕</button>
    </header>

    <div class="body">
      <div class="avatar" aria-hidden="true">👤</div>
      <p class="who">{$username ?? 'Signed in'}</p>
      <p class="muted note">
        Profile, password changes, and shared boards will live here. For now this
        is your single account on this device.
      </p>

      <ul class="soon">
        <li><span class="dot"></span> Sign in / sign up</li>
        <li><span class="dot"></span> Profile &amp; avatar</li>
        <li><span class="dot"></span> Shared boards</li>
      </ul>
    </div>

    <footer>
      <button class="btn btn-danger" onclick={signOut}>Sign out</button>
      <span class="spacer"></span>
      <button class="btn" onclick={onclose}>Close</button>
    </footer>
  </section>
</div>

<style>
  .backdrop {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    height: 100vh;
    height: 100dvh;
    background: rgba(0, 0, 0, 0.55);
    z-index: 60;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1.5rem;
  }
  .modal {
    width: min(420px, 100%);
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
    padding: 1.5rem 1.25rem;
    text-align: center;
  }
  .avatar {
    font-size: 2.4rem;
    width: 64px;
    height: 64px;
    margin: 0 auto 0.5rem;
    display: grid;
    place-items: center;
    background: var(--bg-elev-2);
    border-radius: 50%;
  }
  .who {
    margin: 0 0 0.4rem;
    font-weight: 600;
  }
  .note {
    margin: 0 auto;
    max-width: 32ch;
    font-size: 0.85rem;
    line-height: 1.4;
  }
  .soon {
    list-style: none;
    padding: 0;
    margin: 1.1rem auto 0;
    display: inline-flex;
    flex-direction: column;
    gap: 0.45rem;
    text-align: left;
    color: var(--text-dim);
    font-size: 0.85rem;
  }
  .soon .dot {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--border);
    margin-right: 0.5rem;
  }
  footer {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.75rem 1rem;
    border-top: 1px solid var(--border);
  }
  .spacer {
    flex: 1;
  }
</style>
