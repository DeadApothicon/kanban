/**
 * Sync client: drains the local dirty queue to POST /sync, then merges the
 * server's response back into IndexedDB using last-write-wins on updated_at.
 * Triggered on app open, on regaining connectivity, and on a light interval.
 */
import { postSync, type SyncResult } from './api';
import { db, loadMeta, purgeProject, saveMeta } from './db';
import { selectedProjectId } from './stores';
import type { Bucket, Card, Project } from './types';
import { get, writable } from 'svelte/store';

export type SyncStatus = 'synced' | 'pending' | 'syncing' | 'offline' | 'error';

export const syncStatus = writable<SyncStatus>('synced');
export const lastSyncedAt = writable<number | null>(null);

let inFlight = false;
let intervalId: ReturnType<typeof setInterval> | null = null;

/** Strip local-only fields before sending to the server. */
function toPayload<T extends { dirty?: number }>(rows: T[]): Omit<T, 'dirty'>[] {
  return rows.map(({ dirty, ...rest }) => rest as Omit<T, 'dirty'>);
}

async function collectDirty() {
  const [projects, buckets, cards] = await Promise.all([
    db.projects.where('dirty').equals(1).toArray(),
    db.buckets.where('dirty').equals(1).toArray(),
    db.cards.where('dirty').equals(1).toArray()
  ]);
  return { projects, buckets, cards };
}

/** Merge one incoming row using LWW; only overwrite if strictly newer. */
async function mergeRow<T extends { id: string; updated_at: string }>(
  table: 'projects' | 'buckets' | 'cards',
  incoming: T
): Promise<void> {
  const existing = await db[table].get(incoming.id);
  if (existing && existing.updated_at >= incoming.updated_at) {
    // Local is newer-or-equal. If it's not dirty, we already have this; if it
    // is dirty, the next push will carry our newer copy. Either way, keep it —
    // except `role` is server-owned (a share/role change only bumps seq, not
    // updated_at), so refresh it on the kept project row.
    if (table === 'projects') {
      const role = (incoming as { role?: string }).role;
      if (role !== undefined && (existing as { role?: string }).role !== role) {
        await db.projects.update(incoming.id, { role } as Partial<Project>);
      }
    }
    return;
  }
  // Server copy wins → store it clean (dirty unset).
  await db[table].put({ ...(incoming as any), dirty: 0 });
}

async function mergeServer(result: SyncResult): Promise<void> {
  await db.transaction('rw', db.projects, db.buckets, db.cards, async () => {
    for (const p of result.projects as Project[]) await mergeRow('projects', p);
    for (const b of result.buckets as Bucket[]) await mergeRow('buckets', b);
    for (const c of result.cards as Card[]) await mergeRow('cards', c);
  });

  // Drop any projects the server says we no longer have access to.
  const removed = result.removed_projects ?? [];
  if (removed.length) {
    for (const id of removed) await purgeProject(id);
    // If the user was viewing a now-revoked project, clear the selection.
    if (removed.includes(get(selectedProjectId) ?? '')) selectedProjectId.set(null);
  }

  saveMeta({ lastSeenSeq: result.seq });
}

async function clearDirty(pushed: {
  projects: Project[];
  buckets: Bucket[];
  cards: Card[];
}): Promise<void> {
  await db.transaction('rw', db.projects, db.buckets, db.cards, async () => {
    // Only clear the dirty flag if the row hasn't changed again since push
    // (compare updated_at). This avoids dropping edits made mid-sync.
    for (const p of pushed.projects) {
      const cur = await db.projects.get(p.id);
      if (cur && cur.updated_at === p.updated_at) await db.projects.update(p.id, { dirty: 0 });
    }
    for (const b of pushed.buckets) {
      const cur = await db.buckets.get(b.id);
      if (cur && cur.updated_at === b.updated_at) await db.buckets.update(b.id, { dirty: 0 });
    }
    for (const c of pushed.cards) {
      const cur = await db.cards.get(c.id);
      if (cur && cur.updated_at === c.updated_at) await db.cards.update(c.id, { dirty: 0 });
    }
  });
}

export async function sync(): Promise<void> {
  if (inFlight) return;
  if (typeof navigator !== 'undefined' && !navigator.onLine) {
    syncStatus.set('offline');
    return;
  }
  inFlight = true;
  syncStatus.set('syncing');
  try {
    const dirty = await collectDirty();
    const { lastSeenSeq } = loadMeta();
    const knownProjectIds = (await db.projects.toCollection().primaryKeys()) as string[];
    const result = await postSync({
      last_seen_seq: lastSeenSeq,
      projects: toPayload(dirty.projects),
      buckets: toPayload(dirty.buckets),
      cards: toPayload(dirty.cards),
      known_project_ids: knownProjectIds
    });
    await mergeServer(result);
    await clearDirty(dirty);

    const remaining = await pendingCount();
    syncStatus.set(remaining > 0 ? 'pending' : 'synced');
    lastSyncedAt.set(Date.now());
  } catch (err) {
    console.error('sync failed', err);
    syncStatus.set(typeof navigator !== 'undefined' && !navigator.onLine ? 'offline' : 'error');
  } finally {
    inFlight = false;
  }
}

export async function pendingCount(): Promise<number> {
  const [p, b, c] = await Promise.all([
    db.projects.where('dirty').equals(1).count(),
    db.buckets.where('dirty').equals(1).count(),
    db.cards.where('dirty').equals(1).count()
  ]);
  return p + b + c;
}

/** Wire up triggers: app open, online event, and a light polling interval. */
export function startSync(intervalMs = 15000): () => void {
  void sync();

  const onOnline = () => void sync();
  const onOffline = () => syncStatus.set('offline');
  if (typeof window !== 'undefined') {
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
  }

  intervalId = setInterval(() => void sync(), intervalMs);

  return () => {
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    }
    if (intervalId) clearInterval(intervalId);
  };
}

/** Bump status to pending after a local mutation so the indicator is honest. */
export async function markPending(): Promise<void> {
  const remaining = await pendingCount();
  if (remaining > 0) {
    syncStatus.update((s) => (s === 'syncing' ? s : 'pending'));
  }
}
