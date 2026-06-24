<script lang="ts">
  import { deleteBucket, moveBucket, renameBucket, reorderCard } from '../data';
  import { adminMode, cards as allCards, activeTagFilter, canWrite, canStructural } from '../stores';
  import { markPending, sync } from '../sync';
  import type { Bucket, Card } from '../types';
  import CardItem from './CardItem.svelte';
  import { drag } from '../drag.svelte';

  interface Props {
    bucket: Bucket;
    index: number;
    count: number;
    onopenCard: (card: Card | null, bucketId: string) => void;
  }
  let { bucket, index, count, onopenCard }: Props = $props();

  const isOver = $derived(drag.active && drag.overBucket === bucket.id);

  let renaming = $state(false);
  let nameDraft = $state(bucket.name);

  const cards = $derived(
    $allCards
      .filter((c) => c.bucket_id === bucket.id)
      .filter((c) => !$activeTagFilter || c.tags.includes($activeTagFilter))
      .sort((a, b) => a.position - b.position)
  );

  async function commitRename() {
    if (nameDraft.trim() && nameDraft !== bucket.name) {
      await renameBucket(bucket.id, nameDraft);
      await markPending();
      void sync();
    }
    renaming = false;
  }

  async function remove() {
    if (confirm(`Delete bucket "${bucket.name}" and its cards?`)) {
      await deleteBucket(bucket.id);
      await markPending();
      void sync();
    }
  }

  async function move(dir: -1 | 1) {
    await moveBucket(bucket.project_id, bucket.id, dir);
    await markPending();
    void sync();
  }

  async function shiftCard(card: Card, dir: -1 | 1) {
    await reorderCard(bucket.id, card.id, dir);
    await markPending();
    void sync();
  }
</script>

<section class="bucket" class:drop-target={isOver} data-bucket-id={bucket.id}>
  <header class="bucket-head">
    {#if renaming}
      <!-- svelte-ignore a11y_autofocus -->
      <input
        bind:value={nameDraft}
        onblur={commitRename}
        onkeydown={(e) => e.key === 'Enter' && commitRename()}
        autofocus
      />
    {:else}
      <h3 title={bucket.name}>{bucket.name}</h3>
      <span class="badge">{cards.length}</span>
    {/if}

    {#if $adminMode && $canStructural && !renaming}
      <div class="admin-controls">
        <button class="btn-icon" title="Move left" disabled={index === 0} onclick={() => move(-1)}>◀</button>
        <button class="btn-icon" title="Move right" disabled={index === count - 1} onclick={() => move(1)}>▶</button>
        <button class="btn-icon" title="Rename" onclick={() => { nameDraft = bucket.name; renaming = true; }}>✎</button>
        <button class="btn-icon danger" title="Delete" onclick={remove}>🗑</button>
      </div>
    {/if}
  </header>

  <div class="cards" data-bucket-cards={bucket.id}>
    {#each cards as card, i (card.id)}
      {#if isOver && drag.overCardId === card.id}
        <div class="drop-line"></div>
      {/if}
      <div class="card-row" class:dragging={drag.active && drag.cardId === card.id} data-card-id={card.id}>
        <CardItem {card} bucketId={bucket.id} onopen={(c) => onopenCard(c, bucket.id)} />
        {#if $canWrite}
          <div class="reorder">
            <button class="btn-icon" title="Up" disabled={i === 0} onclick={() => shiftCard(card, -1)}>▲</button>
            <button class="btn-icon" title="Down" disabled={i === cards.length - 1} onclick={() => shiftCard(card, 1)}>▼</button>
          </div>
        {/if}
      </div>
    {/each}

    {#if isOver && drag.overCardId === null}
      <div class="drop-line"></div>
    {/if}

    {#if cards.length === 0}
      <p class="empty muted">No cards yet</p>
    {/if}
  </div>

  {#if $canWrite}
    <button class="add-card" onclick={() => onopenCard(null, bucket.id)}>+ Add card</button>
  {/if}
</section>

<style>
  .bucket {
    display: flex;
    flex-direction: column;
    background: rgba(15, 23, 42, 0.4);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    min-height: 0;
    height: 100%;
  }
  .bucket-head {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.6rem 0.7rem;
    border-bottom: 1px solid var(--border);
  }
  .bucket-head h3 {
    margin: 0;
    font-size: 0.95rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    flex: 1;
  }
  .badge {
    font-size: 0.72rem;
    color: var(--text-dim);
    background: var(--bg-elev-2);
    border-radius: 999px;
    padding: 0.05rem 0.45rem;
  }
  .admin-controls {
    display: flex;
    gap: 0.1rem;
    margin-left: auto;
  }
  .admin-controls .danger {
    color: var(--danger);
  }
  .cards {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    padding: 0.6rem;
    overflow-y: auto;
    flex: 1;
    min-height: 0;
  }
  .card-row {
    display: flex;
    align-items: stretch;
    gap: 0.3rem;
  }
  /* The card currently being dragged stays in place but fades out. */
  .card-row.dragging {
    opacity: 0.4;
  }
  /* Insertion indicator shown at the drop position. */
  .drop-line {
    height: 2px;
    margin: -0.1rem 0;
    border-radius: 2px;
    background: var(--accent);
    box-shadow: 0 0 0 1px var(--accent);
  }
  .bucket.drop-target {
    border-color: var(--accent);
  }
  .card-row :global(.card) {
    flex: 1;
  }
  .reorder {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 0.15rem;
  }
  .reorder .btn-icon {
    font-size: 0.65rem;
    padding: 0.15rem 0.3rem;
    color: var(--text-dim);
  }
  .empty {
    text-align: center;
    font-size: 0.82rem;
    padding: 1rem 0;
  }
  .add-card {
    margin: 0.5rem;
    padding: 0.5rem;
    border-radius: 8px;
    border: 1px dashed var(--border);
    color: var(--text-dim);
    font-size: 0.85rem;
  }
  .add-card:hover {
    background: var(--bg-elev);
    color: var(--text);
  }
</style>
