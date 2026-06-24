// Pointer-based drag-and-drop for cards (Chunk 2).
//
// Works with both mouse and touch using Pointer Events:
//  - mouse: drag starts once the pointer moves past a small threshold;
//  - touch: drag starts after a short press-and-hold, so a normal swipe still
//    scrolls the board/column. Moving before the hold fires cancels the drag.
//
// The actual reordering reuses moveCard() in data.ts, so drops persist and sync
// exactly like the up/down arrows do. The bucket <select> in the card editor
// remains the accessible fallback.

import { get } from 'svelte/store';
import { moveCard } from './data';
import { cards as cardsStore } from './stores';
import { markPending, sync } from './sync';
import type { Card } from './types';

interface DragParams {
  card: Card;
  bucketId: string;
  /** When false, the card is not draggable (e.g. read-only project). */
  enabled?: boolean;
}

class DragState {
  active = $state(false);
  cardId = $state<string | null>(null);
  fromBucket = $state<string | null>(null);
  card = $state<Card | null>(null);
  /** Ghost top-left position (fixed, px). */
  x = $state(0);
  y = $state(0);
  width = $state(0);
  /** Current drop target. overCardId === null means "append to end". */
  overBucket = $state<string | null>(null);
  overCardId = $state<string | null>(null);
  /** Live pointer position — used for hit-testing and edge auto-scroll. */
  pointerX = 0;
  pointerY = 0;
  offsetX = 0;
  offsetY = 0;
}

export const drag = new DragState();

/** Set right after a drag ends so the trailing click doesn't open the card. */
let justDragged = false;
let raf = 0;

export function wasDragging(): boolean {
  if (justDragged) {
    justDragged = false;
    return true;
  }
  return false;
}

function preventTouch(e: TouchEvent) {
  // Stop the browser from scrolling while a touch drag is in progress.
  if (drag.active) e.preventDefault();
}

function startDrag(info: DragParams & { offsetX: number; offsetY: number; width: number }, x: number, y: number) {
  drag.card = info.card;
  drag.cardId = info.card.id;
  drag.fromBucket = info.bucketId;
  drag.width = info.width;
  drag.offsetX = info.offsetX;
  drag.offsetY = info.offsetY;
  drag.active = true;
  moveDrag(x, y);
  document.body.classList.add('dragging-card');
  window.addEventListener('touchmove', preventTouch, { passive: false });
  raf = requestAnimationFrame(autoScroll);
}

function moveDrag(x: number, y: number) {
  drag.pointerX = x;
  drag.pointerY = y;
  drag.x = x - drag.offsetX;
  drag.y = y - drag.offsetY;
  updateTarget(x, y);
}

function updateTarget(x: number, y: number) {
  const el = document.elementFromPoint(x, y) as HTMLElement | null;
  const bucketEl = el?.closest('[data-bucket-id]') as HTMLElement | null;
  if (!bucketEl) {
    drag.overBucket = null;
    drag.overCardId = null;
    return;
  }
  drag.overBucket = bucketEl.getAttribute('data-bucket-id');
  // Insert before the first card whose vertical midpoint is below the pointer,
  // skipping the card being dragged. Nothing matches => append to the end.
  const rows = Array.from(bucketEl.querySelectorAll('[data-card-id]')) as HTMLElement[];
  let before: string | null = null;
  for (const row of rows) {
    const id = row.getAttribute('data-card-id');
    if (id === drag.cardId) continue;
    const r = row.getBoundingClientRect();
    if (y < r.top + r.height / 2) {
      before = id;
      break;
    }
  }
  drag.overCardId = before;
}

function autoScroll() {
  if (!drag.active) {
    raf = 0;
    return;
  }
  const { pointerX: x, pointerY: y } = drag;

  // Horizontal: pan between buckets near the board's left/right edges.
  const board = document.querySelector('[data-board-scroller]') as HTMLElement | null;
  if (board) {
    const r = board.getBoundingClientRect();
    const EDGE = 64;
    if (x < r.left + EDGE) board.scrollLeft -= 16;
    else if (x > r.right - EDGE) board.scrollLeft += 16;
  }

  // Vertical: scroll the hovered bucket's card list near its top/bottom edge.
  const under = document.elementFromPoint(x, y) as HTMLElement | null;
  const cardsEl = under?.closest('[data-bucket-cards]') as HTMLElement | null;
  if (cardsEl) {
    const r = cardsEl.getBoundingClientRect();
    const EDGE = 48;
    if (y < r.top + EDGE) cardsEl.scrollTop -= 12;
    else if (y > r.bottom - EDGE) cardsEl.scrollTop += 12;
  }

  raf = requestAnimationFrame(autoScroll);
}

/** Translate the (bucket, before-card) target into a numeric index for moveCard. */
function computeIndex(bucketId: string, cardId: string, overCardId: string | null): number {
  const list = get(cardsStore)
    .filter((c) => c.bucket_id === bucketId && c.id !== cardId)
    .sort((a, b) => a.position - b.position);
  if (overCardId === null) return list.length;
  const idx = list.findIndex((c) => c.id === overCardId);
  return idx < 0 ? list.length : idx;
}

async function endDrag() {
  const cardId = drag.cardId;
  const toBucket = drag.overBucket;
  const overCardId = drag.overCardId;
  reset();
  justDragged = true;
  // Dropped outside any bucket: do nothing — the card stays put, never lost.
  if (!cardId || !toBucket) return;
  const index = computeIndex(toBucket, cardId, overCardId);
  await moveCard(cardId, toBucket, index);
  await markPending();
  void sync();
}

function abortDrag() {
  reset();
  justDragged = true;
}

function reset() {
  drag.active = false;
  drag.cardId = null;
  drag.card = null;
  drag.fromBucket = null;
  drag.overBucket = null;
  drag.overCardId = null;
  document.body.classList.remove('dragging-card');
  window.removeEventListener('touchmove', preventTouch);
  if (raf) {
    cancelAnimationFrame(raf);
    raf = 0;
  }
}

/**
 * Svelte action: makes a card element draggable. `getParams` returns the live
 * card + its bucket id so the action always sees current values.
 */
export function draggable(node: HTMLElement, getParams: () => DragParams) {
  const TOUCH_HOLD = 220;
  const TOUCH_CANCEL = 10;
  const MOUSE_THRESHOLD = 5;

  let startX = 0;
  let startY = 0;
  let pending = false;
  let started = false;
  let holdTimer: ReturnType<typeof setTimeout> | null = null;
  let info: (DragParams & { offsetX: number; offsetY: number; width: number }) | null = null;

  function begin(x: number, y: number) {
    if (!info) return;
    pending = false;
    started = true;
    clearHold();
    startDrag(info, x, y);
  }

  function clearHold() {
    if (holdTimer) {
      clearTimeout(holdTimer);
      holdTimer = null;
    }
  }

  function onPointerDown(e: PointerEvent) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const params = getParams();
    if (params.enabled === false) return; // read-only project: no dragging
    justDragged = false;
    const { card, bucketId } = params;
    const rect = node.getBoundingClientRect();
    startX = e.clientX;
    startY = e.clientY;
    info = {
      card,
      bucketId,
      offsetX: e.clientX - rect.left,
      offsetY: e.clientY - rect.top,
      width: rect.width
    };
    pending = true;
    started = false;
    if (e.pointerType === 'touch') {
      holdTimer = setTimeout(() => {
        if (pending) begin(startX, startY);
      }, TOUCH_HOLD);
    }
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    window.addEventListener('pointercancel', onPointerCancel);
  }

  function onPointerMove(e: PointerEvent) {
    if (!started) {
      const dist = Math.hypot(e.clientX - startX, e.clientY - startY);
      if (e.pointerType === 'touch') {
        // Movement before the hold timer fires means the user is scrolling.
        if (pending && dist > TOUCH_CANCEL) cleanup();
      } else if (pending && dist > MOUSE_THRESHOLD) {
        begin(e.clientX, e.clientY);
      }
      if (!started) return;
    }
    moveDrag(e.clientX, e.clientY);
  }

  function onPointerUp() {
    if (started) void endDrag();
    cleanup();
  }

  function onPointerCancel() {
    if (started) abortDrag();
    cleanup();
  }

  function cleanup() {
    pending = false;
    started = false;
    clearHold();
    info = null;
    window.removeEventListener('pointermove', onPointerMove);
    window.removeEventListener('pointerup', onPointerUp);
    window.removeEventListener('pointercancel', onPointerCancel);
  }

  node.addEventListener('pointerdown', onPointerDown);
  return {
    destroy() {
      cleanup();
      node.removeEventListener('pointerdown', onPointerDown);
    }
  };
}
