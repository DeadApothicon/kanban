<script lang="ts">
  import { clearToken, username } from '../auth';
  import {
    listApiKeys,
    createApiKey,
    revokeApiKey,
    changePassword,
    type ApiKeyInfo
  } from '../api';

  interface Props {
    onclose: () => void;
  }
  let { onclose }: Props = $props();

  // The MCP connection URL is this app's own origin + /mcp (same domain).
  const connectUrl =
    typeof location !== 'undefined' ? `${location.origin}/mcp` : '/mcp';
  const claudeCmd = `claude mcp add --transport http kanban ${connectUrl}`;

  let copiedField = $state<string | null>(null);
  async function copy(text: string, field: string) {
    try {
      await navigator.clipboard.writeText(text);
      copiedField = field;
      setTimeout(() => {
        if (copiedField === field) copiedField = null;
      }, 1500);
    } catch {
      /* clipboard blocked — ignore */
    }
  }

  // --- Advanced: direct REST API keys (optional; AI clients don't need these) ---
  let showKeys = $state(false);
  let keys = $state<ApiKeyInfo[]>([]);
  let keysError = $state<string | null>(null);
  let busy = $state(false);
  let newKeyName = $state('API key');
  let freshKey = $state<string | null>(null);

  async function loadKeys() {
    try {
      keys = await listApiKeys();
      keysError = null;
    } catch (e) {
      keysError = e instanceof Error ? e.message : 'Failed to load keys';
    }
  }

  function toggleKeys() {
    showKeys = !showKeys;
    if (showKeys && keys.length === 0) loadKeys();
  }

  async function generate() {
    busy = true;
    try {
      const res = await createApiKey(newKeyName.trim() || 'API key');
      freshKey = res.key;
      await loadKeys();
    } catch (e) {
      keysError = e instanceof Error ? e.message : 'Failed to create key';
    } finally {
      busy = false;
    }
  }

  async function revoke(id: string, name: string) {
    if (!confirm(`Revoke key "${name}"? Anything using it will stop working.`)) return;
    busy = true;
    try {
      await revokeApiKey(id);
      await loadKeys();
    } catch (e) {
      keysError = e instanceof Error ? e.message : 'Failed to revoke key';
    } finally {
      busy = false;
    }
  }

  // --- Change password -------------------------------------------------------
  let showPw = $state(false);
  let curPw = $state('');
  let newPw = $state('');
  let confirmPw = $state('');
  let pwBusy = $state(false);
  let pwError = $state<string | null>(null);
  let pwDone = $state(false);

  const pwValid = $derived(curPw.length > 0 && newPw.length >= 8 && newPw === confirmPw);

  async function submitPassword() {
    if (!pwValid) return;
    pwBusy = true;
    pwError = null;
    pwDone = false;
    try {
      await changePassword(curPw, newPw);
      pwDone = true;
      curPw = newPw = confirmPw = '';
      setTimeout(() => (pwDone = false), 2500);
    } catch (e) {
      pwError = e instanceof Error ? e.message : 'Failed to change password';
    } finally {
      pwBusy = false;
    }
  }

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

      <div class="section">
        <button class="btn-disclose" onclick={() => (showPw = !showPw)}>
          {showPw ? '▾' : '▸'} Change password
        </button>
        {#if showPw}
          <div class="pw">
            <label>
              <span>Current password</span>
              <input type="password" bind:value={curPw} autocomplete="current-password" />
            </label>
            <label>
              <span>New password</span>
              <input
                type="password"
                bind:value={newPw}
                placeholder="At least 8 characters"
                autocomplete="new-password"
              />
            </label>
            <label>
              <span>Confirm new password</span>
              <input type="password" bind:value={confirmPw} autocomplete="new-password" />
            </label>
            {#if pwError}<p class="err">{pwError}</p>{/if}
            {#if pwDone}<p class="ok" role="status">Password updated ✓</p>{/if}
            <button class="btn btn-primary" onclick={submitPassword} disabled={pwBusy || !pwValid}>
              {pwBusy ? 'Saving…' : 'Update password'}
            </button>
          </div>
        {/if}
      </div>

      <div class="ai-access">
        <h3>AI access</h3>
        <p class="muted note">
          Connect Claude Code or Cowork to this board. Your AI client
          <strong>signs in with this account</strong> — nothing to configure. It
          can move cards and add new ones, but can't edit or delete cards you
          created.
        </p>

        <span class="field-label">Connection URL</span>
        <div class="copyrow">
          <code class="mono">{connectUrl}</code>
          <button class="btn" onclick={() => copy(connectUrl, 'url')}>
            {copiedField === 'url' ? 'Copied ✓' : 'Copy'}
          </button>
        </div>

        <p class="step"><strong>Claude Code</strong> — run this (it opens a browser to sign in):</p>
        <div class="copyrow">
          <code class="mono">{claudeCmd}</code>
          <button class="btn" onclick={() => copy(claudeCmd, 'cmd')}>
            {copiedField === 'cmd' ? 'Copied ✓' : 'Copy'}
          </button>
        </div>

        <p class="step">
          <strong>Cowork</strong> — Customize → Connectors → <em>Add custom
          connector</em>, paste the Connection URL, click Add, then Connect and
          sign in.
        </p>

        <button class="btn-disclose" onclick={toggleKeys}>
          {showKeys ? '▾' : '▸'} Direct API access (advanced)
        </button>

        {#if showKeys}
          <div class="advanced">
            <p class="muted small">
              API keys are only for calling the REST API (<code class="inline">/api</code>)
              directly from scripts or other tools. AI assistants don't need one —
              they sign in.
            </p>

            {#if freshKey}
              <div class="fresh" role="status">
                <p class="fresh-label">Your key — copy it now, it won't be shown again:</p>
                <code class="key">{freshKey}</code>
                <div class="fresh-actions">
                  <button class="btn btn-primary" onclick={() => copy(freshKey ?? '', 'fresh')}>
                    {copiedField === 'fresh' ? 'Copied ✓' : 'Copy key'}
                  </button>
                  <button class="btn" onclick={() => (freshKey = null)}>Done</button>
                </div>
                <p class="muted hint">
                  Use it as a bearer token:
                  <code class="cmd">Authorization: Bearer {freshKey}</code>
                </p>
              </div>
            {/if}

            <div class="keygen">
              <input
                type="text"
                bind:value={newKeyName}
                placeholder="Key name (e.g. script)"
                aria-label="API key name"
                disabled={busy}
              />
              <button class="btn btn-primary" onclick={generate} disabled={busy}>
                Generate key
              </button>
            </div>

            {#if keysError}
              <p class="err">{keysError}</p>
            {/if}

            {#if keys.length > 0}
              <ul class="keys">
                {#each keys as k (k.id)}
                  <li class:revoked={k.revoked}>
                    <div class="keymeta">
                      <span class="keyname">{k.name || 'Unnamed key'}</span>
                      <span class="muted small">
                        {k.revoked ? 'revoked' : k.last_used_at ? 'last used ' + k.last_used_at.slice(0, 10) : 'never used'}
                      </span>
                    </div>
                    {#if !k.revoked}
                      <button class="btn-link" onclick={() => revoke(k.id, k.name)} disabled={busy}>
                        Revoke
                      </button>
                    {/if}
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
        {/if}
      </div>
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
  .section {
    margin-top: 1.25rem;
    padding-top: 1rem;
    border-top: 1px solid var(--border);
    text-align: left;
  }
  .pw {
    margin-top: 0.6rem;
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  .pw label {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    font-size: 0.85rem;
  }
  .pw label > span {
    color: var(--text-dim);
  }
  .pw input {
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: inherit;
    font-size: 0.85rem;
  }
  .ok {
    color: var(--accent, #4ade80);
    font-size: 0.8rem;
    margin: 0;
  }
  .ai-access {
    margin-top: 1.25rem;
    padding-top: 1rem;
    border-top: 1px solid var(--border);
    text-align: left;
  }
  .ai-access h3 {
    margin: 0 0 0.4rem;
    font-size: 0.95rem;
  }
  .ai-access .note {
    max-width: none;
    margin: 0 0 0.85rem;
  }
  .field-label {
    display: block;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-dim);
    margin-bottom: 0.3rem;
  }
  .copyrow {
    display: flex;
    align-items: stretch;
    gap: 0.4rem;
    margin-bottom: 0.4rem;
  }
  .copyrow .mono {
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
  .copyrow .btn {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .step {
    margin: 0.85rem 0 0.35rem;
    font-size: 0.85rem;
  }
  .btn-disclose {
    margin-top: 1rem;
    background: none;
    border: none;
    color: var(--text-dim);
    cursor: pointer;
    font-size: 0.82rem;
    padding: 0.2rem 0;
  }
  .advanced {
    margin-top: 0.5rem;
    padding-left: 0.5rem;
    border-left: 2px solid var(--border);
  }
  .keygen {
    display: flex;
    gap: 0.5rem;
  }
  .keygen input {
    flex: 1;
    min-width: 0;
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: inherit;
    font-size: 0.85rem;
  }
  .err {
    color: var(--danger, #e5534b);
    font-size: 0.8rem;
    margin: 0.5rem 0 0;
  }
  .keys {
    list-style: none;
    padding: 0;
    margin: 0.85rem 0 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .keys li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    padding: 0.45rem 0.6rem;
    background: var(--bg-elev-2);
    border-radius: var(--radius);
  }
  .keys li.revoked {
    opacity: 0.5;
  }
  .keymeta {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .keyname {
    font-weight: 600;
    font-size: 0.85rem;
  }
  .small {
    font-size: 0.75rem;
  }
  .btn-link {
    background: none;
    border: none;
    color: var(--danger, #e5534b);
    cursor: pointer;
    font-size: 0.8rem;
    padding: 0.2rem 0.3rem;
  }
  .fresh {
    margin: 0 0 0.85rem;
    padding: 0.75rem;
    background: var(--bg-elev-2);
    border: 1px solid var(--accent, var(--border));
    border-radius: var(--radius);
  }
  .fresh-label {
    margin: 0 0 0.4rem;
    font-size: 0.8rem;
    font-weight: 600;
  }
  .key {
    display: block;
    word-break: break-all;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.8rem;
    padding: 0.4rem 0.5rem;
    background: var(--bg);
    border-radius: var(--radius);
  }
  .fresh-actions {
    display: flex;
    gap: 0.5rem;
    margin-top: 0.5rem;
  }
  .hint {
    margin: 0.5rem 0 0;
    font-size: 0.75rem;
  }
  .cmd {
    display: block;
    word-break: break-all;
    margin-top: 0.3rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.72rem;
    color: var(--text-dim);
  }
  code.inline {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.85em;
    background: var(--bg-elev-2);
    padding: 0.05rem 0.3rem;
    border-radius: 5px;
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
