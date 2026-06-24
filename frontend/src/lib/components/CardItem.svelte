<script lang="ts">
  import type { Card } from '../types';
  import { PRIORITY_COLORS, formatDue, isOverdue } from '../util';
  import { draggable, wasDragging } from '../drag.svelte';
  import { canWrite } from '../stores';

  interface Props {
    card: Card;
    bucketId: string;
    onopen: (card: Card) => void;
  }
  let { card, bucketId, onopen }: Props = $props();

  const overdue = $derived(isOverdue(card.due_date));

  function handleClick() {
    // Swallow the click that trails a drag so we don't open the editor.
    if (wasDragging()) return;
    onopen(card);
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<button
  class="card"
  class:readonly={!$canWrite}
  use:draggable={() => ({ card, bucketId, enabled: $canWrite })}
  onclick={handleClick}
  style:border-left-color={PRIORITY_COLORS[card.priority]}
>
  <div class="title">{card.title || 'Untitled'}</div>
  {#if card.due_date || card.tags.length}
    <div class="meta">
      {#if card.due_date}
        <span class="due" class:overdue>📅 {formatDue(card.due_date)}</span>
      {/if}
      {#each card.tags as tag}
        <span class="chip">{tag}</span>
      {/each}
    </div>
  {/if}
</button>

<style>
  .card {
    display: block;
    width: 100%;
    text-align: left;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-left: 4px solid var(--text-dim);
    border-radius: 8px;
    padding: 0.6rem 0.7rem;
    transition: background 0.12s ease;
    cursor: grab;
    /* Let the press-and-hold drag detection see touch moves; we cancel native
       scrolling ourselves only once a drag actually starts. */
    touch-action: pan-y;
  }
  .card:hover {
    background: var(--bg-elev-2);
  }
  .card:active {
    cursor: grabbing;
  }
  .card.readonly {
    cursor: pointer;
  }
  .title {
    font-size: 0.92rem;
    line-height: 1.3;
    word-break: break-word;
  }
  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin-top: 0.5rem;
    align-items: center;
  }
  .due {
    font-size: 0.72rem;
    color: var(--text-dim);
  }
  .due.overdue {
    color: var(--danger);
    font-weight: 600;
  }
  .chip {
    font-size: 0.7rem;
    background: var(--bg-elev-2);
    color: var(--text);
    padding: 0.1rem 0.45rem;
    border-radius: 999px;
  }
</style>
