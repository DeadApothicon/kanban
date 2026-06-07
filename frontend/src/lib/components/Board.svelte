<script lang="ts">
  import { createBucket } from '../data';
  import { adminMode, projectBuckets } from '../stores';
  import { markPending, sync } from '../sync';
  import type { Card } from '../types';
  import BucketColumn from './BucketColumn.svelte';

  interface Props {
    projectId: string;
    /** Reports the active bucket index (mobile paging) to the parent header. */
    onpage?: (index: number, total: number, name: string) => void;
    /** Swiping right from the first bucket asks the parent to open the menu. */
    onopenmenu?: () => void;
    onopenCard: (card: Card | null, bucketId: string) => void;
  }
  let { projectId, onpage, onopenmenu, onopenCard }: Props = $props();

  let scroller = $state<HTMLElement | null>(null);
  let canLeft = $state(false);
  let canRight = $state(false);
  let activeIndex = $state(0);

  const buckets = $derived($projectBuckets);

  function updateScrollState() {
    const el = scroller;
    if (!el) return;
    canLeft = el.scrollLeft > 4;
    canRight = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    const idx = Math.round(el.scrollLeft / el.clientWidth);
    activeIndex = Math.max(0, Math.min(idx, buckets.length - 1));
    onpage?.(activeIndex, buckets.length, buckets[activeIndex]?.name ?? '');
  }

  $effect(() => {
    // Re-evaluate when bucket count changes.
    buckets.length;
    queueMicrotask(updateScrollState);
  });

  function scrollByPage(dir: -1 | 1) {
    const el = scroller;
    if (!el) return;
    // Desktop: scroll by ~one column width; mobile snap handles the rest.
    const amount = Math.min(el.clientWidth * 0.9, 320);
    el.scrollBy({ left: dir * amount, behavior: 'smooth' });
  }

  async function addBucket() {
    const name = prompt('New bucket name:');
    if (name && name.trim()) {
      await createBucket(projectId, name.trim());
      await markPending();
      void sync();
    }
  }

  // --- swipe-right-from-first-bucket to reveal the projects menu (mobile) ---
  let touchStartX = 0;
  let touchStartY = 0;
  let touchStartScroll = 0;
  let tracking = false;

  function onTouchStart(e: TouchEvent) {
    if (e.touches.length !== 1) {
      tracking = false;
      return;
    }
    tracking = true;
    touchStartX = e.touches[0].clientX;
    touchStartY = e.touches[0].clientY;
    touchStartScroll = scroller ? scroller.scrollLeft : 0;
  }

  function onTouchEnd(e: TouchEvent) {
    if (!tracking) return;
    tracking = false;
    const t = e.changedTouches[0];
    const dx = t.clientX - touchStartX;
    const dy = t.clientY - touchStartY;
    // Only when the gesture began on the first bucket (or there are none) and
    // is a clear rightward swipe (horizontal, not a vertical card scroll).
    const atStart = touchStartScroll <= 2 || buckets.length === 0;
    if (atStart && dx > 55 && Math.abs(dx) > Math.abs(dy) * 1.3) {
      onopenmenu?.();
    }
  }
</script>

<div class="board">
  {#if canLeft}
    <button class="edge edge-left" onclick={() => scrollByPage(-1)} aria-label="Scroll left">‹</button>
  {/if}

  <div
    class="scroller"
    bind:this={scroller}
    onscroll={updateScrollState}
    ontouchstart={onTouchStart}
    ontouchend={onTouchEnd}
  >
    {#each buckets as bucket, i (bucket.id)}
      <div class="col">
        <BucketColumn {bucket} index={i} count={buckets.length} {onopenCard} />
      </div>
    {/each}

    {#if $adminMode}
      <div class="col add-col">
        <button class="add-bucket" onclick={addBucket}>+ Add bucket</button>
      </div>
    {/if}

    {#if buckets.length === 0 && !$adminMode}
      <div class="col empty-col">
        <p class="muted">
          No buckets yet. Turn on <strong>Admin mode</strong> to add one.
        </p>
      </div>
    {/if}
  </div>

  {#if canRight}
    <button class="edge edge-right" onclick={() => scrollByPage(1)} aria-label="Scroll right">›</button>
  {/if}

  {#if buckets.length > 1}
    <div class="dots">
      {#each buckets as _, i}
        <span class="dot" class:on={i === activeIndex}></span>
      {/each}
    </div>
  {/if}
</div>

<style>
  .board {
    position: relative;
    height: 100%;
    min-height: 0;
  }
  .scroller {
    display: flex;
    gap: 0.75rem;
    height: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    padding: 0.75rem;
    scroll-behavior: smooth;
    /* No elastic rubber-band when there's nothing more to scroll into — keeps
       the edge firm so the swipe-to-open-menu gesture reads cleanly. */
    overscroll-behavior-x: none;
  }
  .col {
    flex: 0 0 300px;
    height: 100%;
    min-height: 0;
  }
  .add-col,
  .empty-col {
    display: flex;
    align-items: flex-start;
    justify-content: center;
  }
  .empty-col {
    flex: 0 0 auto;
    max-width: 320px;
    padding-top: 2rem;
    text-align: center;
  }
  .add-bucket {
    width: 100%;
    padding: 0.75rem;
    border: 1px dashed var(--border);
    border-radius: var(--radius);
    color: var(--text-dim);
  }
  .add-bucket:hover {
    background: var(--bg-elev);
    color: var(--text);
  }

  .edge {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    z-index: 5;
    width: 34px;
    height: 56px;
    font-size: 1.6rem;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 8px;
    color: var(--text);
    display: grid;
    place-items: center;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.4);
  }
  .edge-left {
    left: 0.4rem;
  }
  .edge-right {
    right: 0.4rem;
  }

  .dots {
    display: none;
  }

  /* Mobile: one bucket per viewport with scroll-snap paging; show dots, hide edge arrows. */
  @media (max-width: 720px) {
    .scroller {
      scroll-snap-type: x mandatory;
      gap: 0;
      padding: 0.6rem 0;
    }
    .col {
      flex: 0 0 100%;
      scroll-snap-align: center;
      padding: 0 0.6rem;
    }
    .edge {
      display: none;
    }
    .dots {
      display: flex;
      justify-content: center;
      gap: 0.35rem;
      padding: 0.4rem 0;
    }
    .dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--bg-elev-2);
    }
    .dot.on {
      background: var(--accent);
    }
  }
</style>
