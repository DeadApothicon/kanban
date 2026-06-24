<script lang="ts">
  import { createCard, deleteCard, moveCard, updateCard } from '../data';
  import { markPending, sync } from '../sync';
  import type { Bucket, Card, Priority } from '../types';
  import { PRIORITIES, PRIORITY_LABELS } from '../util';
  import { canWrite } from '../stores';

  interface Props {
    /** Existing card to edit, or null when creating. */
    card: Card | null;
    /** Target bucket + project when creating. */
    bucketId: string;
    projectId: string;
    /** Buckets of the current project, for the move-to selector. */
    buckets: Bucket[];
    onclose: () => void;
  }
  let { card, bucketId, projectId, buckets, onclose }: Props = $props();

  const isNew = card === null;
  // Read-only members can open a card to view it but not change it.
  const readOnly = $derived(!$canWrite);

  let title = $state(card?.title ?? '');
  let notes = $state(card?.notes ?? '');
  let priority = $state<Priority>(card?.priority ?? 'none');
  let due = $state(card?.due_date ?? '');
  let tagsText = $state((card?.tags ?? []).join(', '));
  let targetBucket = $state(card?.bucket_id ?? bucketId);

  // --- bottom-sheet swipe-to-dismiss (mobile only) ---
  let sheetEl = $state<HTMLElement | null>(null);
  let bodyEl = $state<HTMLElement | null>(null);
  let dragY = $state(0);
  let dragging = $state(false);
  let startY = 0;

  function onTouchStart(e: TouchEvent) {
    // Only arm the swipe-to-dismiss when the scrollable body is at the top.
    if (bodyEl && bodyEl.scrollTop > 0) {
      dragging = false;
      return;
    }
    dragging = true;
    startY = e.touches[0].clientY;
  }
  function onTouchMove(e: TouchEvent) {
    if (!dragging) return;
    const delta = e.touches[0].clientY - startY;
    // Downward only; re-block if the user scrolled mid-gesture.
    if (delta > 0 && (!bodyEl || bodyEl.scrollTop <= 0)) {
      dragY = delta;
    } else {
      dragY = 0;
    }
  }
  function onTouchEnd() {
    if (dragging && dragY > 110) {
      onclose();
    }
    dragging = false;
    dragY = 0;
  }

  function parseTags(s: string): string[] {
    return Array.from(new Set(s.split(',').map((t) => t.trim()).filter(Boolean)));
  }

  async function save() {
    const payload = {
      title: title.trim() || 'Untitled',
      notes,
      priority,
      due_date: due ? due : null,
      tags: parseTags(tagsText)
    };
    if (isNew) {
      await createCard(projectId, targetBucket, payload);
    } else if (card) {
      await updateCard(card.id, payload);
      if (targetBucket !== card.bucket_id) {
        // Append to the end of the destination bucket.
        await moveCard(card.id, targetBucket, Number.MAX_SAFE_INTEGER);
      }
    }
    await markPending();
    void sync();
    onclose();
  }

  async function remove() {
    if (card && confirm('Delete this card?')) {
      await deleteCard(card.id);
      await markPending();
      void sync();
      onclose();
    }
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') onclose();
  }

  // Focus the Title field as soon as the editor opens.
  function autofocus(node: HTMLInputElement) {
    node.focus();
  }
</script>

<svelte:window onkeydown={onKey} />

<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
<div class="backdrop" onclick={onclose}>
  <section
    class="sheet"
    bind:this={sheetEl}
    style:transform={dragY ? `translateY(${dragY}px)` : ''}
    style:transition={dragging ? 'none' : 'transform 0.22s ease'}
    onclick={(e) => e.stopPropagation()}
    ontouchstart={onTouchStart}
    ontouchmove={onTouchMove}
    ontouchend={onTouchEnd}
  >
    <header class="sheet-head">
      <div class="grip" aria-hidden="true"></div>
      <h2>{readOnly ? 'View card' : isNew ? 'New card' : 'Edit card'}</h2>
      <button class="btn-icon close" onclick={onclose} aria-label="Close">✕</button>
    </header>

    <div class="sheet-body" bind:this={bodyEl}>
      <label>
        <span>Title</span>
        <input use:autofocus bind:value={title} placeholder="Card title" disabled={readOnly} />
      </label>

      <label>
        <span>Notes</span>
        <textarea bind:value={notes} rows="4" placeholder="Notes…" disabled={readOnly}></textarea>
      </label>

      <div class="row">
        <label>
          <span>Priority</span>
          <select bind:value={priority} disabled={readOnly}>
            {#each PRIORITIES as p}
              <option value={p}>{PRIORITY_LABELS[p]}</option>
            {/each}
          </select>
        </label>
        <label>
          <span>Due date</span>
          <input type="date" bind:value={due} disabled={readOnly} />
        </label>
      </div>

      <label>
        <span>Tags <em class="muted">(comma separated)</em></span>
        <input bind:value={tagsText} placeholder="work, urgent" disabled={readOnly} />
      </label>

      {#if buckets.length > 1}
        <label>
          <span>Bucket</span>
          <select bind:value={targetBucket} disabled={readOnly}>
            {#each buckets as b}
              <option value={b.id}>{b.name}</option>
            {/each}
          </select>
        </label>
      {/if}
    </div>

    <footer class="sheet-foot">
      {#if !isNew && !readOnly}
        <button class="btn btn-danger" onclick={remove}>Delete</button>
      {/if}
      <span class="spacer"></span>
      {#if readOnly}
        <button class="btn" onclick={onclose}>Close</button>
      {:else}
        <button class="btn" onclick={onclose}>Cancel</button>
        <button class="btn btn-primary" onclick={save}>Save</button>
      {/if}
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
    z-index: 50;
    display: flex;
  }

  .sheet {
    background: var(--bg-elev);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  /* Desktop: centred modal. */
  @media (min-width: 721px) {
    .backdrop {
      align-items: center;
      justify-content: center;
      padding: 1.5rem;
    }
    .sheet {
      width: min(520px, 100%);
      max-height: 85vh;
      border: 1px solid var(--border);
      border-radius: var(--radius);
    }
    .grip {
      display: none;
    }
  }

  /* Mobile: bottom sheet filling most of the screen. */
  @media (max-width: 720px) {
    .backdrop {
      align-items: flex-end;
    }
    .sheet {
      width: 100%;
      max-height: 92vh;
      max-height: 92dvh;
      min-height: 70vh;
      min-height: 70dvh;
      border-top-left-radius: 16px;
      border-top-right-radius: 16px;
    }
    .grip {
      width: 38px;
      height: 4px;
      border-radius: 2px;
      background: var(--bg-elev-2);
      margin: 0 auto 0.5rem;
    }
  }

  .sheet-head {
    position: relative;
    padding: 0.75rem 1rem 0.5rem;
    border-bottom: 1px solid var(--border);
  }
  .sheet-head h2 {
    margin: 0;
    font-size: 1.05rem;
  }
  .close {
    position: absolute;
    top: 0.6rem;
    right: 0.6rem;
    font-size: 1rem;
  }

  .sheet-body {
    padding: 1rem;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
    flex: 1;
    -webkit-overflow-scrolling: touch;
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
  /* Make every field control fill its label and share the same box model,
     so the date picker matches its siblings instead of overflowing. */
  .sheet-body input,
  .sheet-body select,
  .sheet-body textarea {
    width: 100%;
    min-width: 0;
    box-sizing: border-box;
  }
  .row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
  }
  /* Grid items default to min-width:auto, which lets the date input push the
     grid wider than the sheet; allow the cells to shrink. */
  .row label {
    min-width: 0;
  }

  .sheet-foot {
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
