<script lang="ts">
  import { sync, syncStatus, type SyncStatus } from '../sync';

  const META: Record<SyncStatus, { label: string; color: string }> = {
    synced: { label: 'Synced', color: '#22c55e' },
    syncing: { label: 'Syncing…', color: '#6366f1' },
    pending: { label: 'Pending', color: '#f59e0b' },
    offline: { label: 'Offline', color: '#94a3b8' },
    error: { label: 'Sync error', color: '#ef4444' }
  };

  const meta = $derived(META[$syncStatus]);
</script>

<button class="indicator" onclick={() => sync()} title="Tap to sync now">
  <span class="dot" style:background={meta.color} class:pulse={$syncStatus === 'syncing'}></span>
  <span class="label">{meta.label}</span>
</button>

<style>
  .indicator {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    font-size: 0.8rem;
    color: var(--text-dim);
    padding: 0.25rem 0.5rem;
    border-radius: 6px;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    display: inline-block;
  }
  .pulse {
    animation: pulse 1s ease-in-out infinite;
  }
  @keyframes pulse {
    0%,
    100% {
      opacity: 1;
    }
    50% {
      opacity: 0.3;
    }
  }
  @media (max-width: 720px) {
    .label {
      display: none;
    }
  }
</style>
