import { liveQuery } from 'dexie';
import { derived, readable, writable, type Readable } from 'svelte/store';
import { db } from './db';
import type { Bucket, Card, Project } from './types';

/** Wrap a Dexie liveQuery as a Svelte store with an initial value. */
function live<T>(query: () => Promise<T>, initial: T): Readable<T> {
  return readable<T>(initial, (set) => {
    const sub = liveQuery(query).subscribe({
      next: (v) => set(v),
      error: (e) => console.error('liveQuery error', e)
    });
    return () => sub.unsubscribe();
  });
}

const bySort = <T extends { position: number }>(a: T, b: T) => a.position - b.position;

/** All non-deleted projects, ordered by position. */
export const projects = live<Project[]>(
  () => db.projects.filter((p) => !p.deleted).toArray().then((a) => a.sort(bySort)),
  []
);

/** All non-deleted buckets (filtered per project in components). */
export const buckets = live<Bucket[]>(
  () => db.buckets.filter((b) => !b.deleted).toArray().then((a) => a.sort(bySort)),
  []
);

/** All non-deleted cards. */
export const cards = live<Card[]>(
  () => db.cards.filter((c) => !c.deleted).toArray().then((a) => a.sort(bySort)),
  []
);

// --- Currently selected project (persisted per device) ---------------------

const SELECTED_KEY = 'kanban-selected-project';

function readSelected(): string | null {
  if (typeof localStorage === 'undefined') return null;
  return localStorage.getItem(SELECTED_KEY);
}

export const selectedProjectId = writable<string | null>(readSelected());
selectedProjectId.subscribe((v) => {
  if (typeof localStorage === 'undefined') return;
  if (v) localStorage.setItem(SELECTED_KEY, v);
  else localStorage.removeItem(SELECTED_KEY);
});

/** Buckets of the selected project. */
export const projectBuckets = derived(
  [buckets, selectedProjectId],
  ([$buckets, $pid]) => $buckets.filter((b) => b.project_id === $pid)
);

// --- Admin mode (Chunk 9): per-device, defaults off ------------------------

const ADMIN_KEY = 'kanban-admin';

function readAdmin(): boolean {
  if (typeof localStorage === 'undefined') return false;
  return localStorage.getItem(ADMIN_KEY) === '1';
}

export const adminMode = writable<boolean>(readAdmin());
adminMode.subscribe((v) => {
  if (typeof localStorage === 'undefined') return;
  localStorage.setItem(ADMIN_KEY, v ? '1' : '0');
});

// --- Tag filter (Chunk 11) -------------------------------------------------

export const activeTagFilter = writable<string | null>(null);
