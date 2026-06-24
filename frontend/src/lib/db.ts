import Dexie, { type Table } from 'dexie';
import type { Bucket, Card, Project } from './types';

/**
 * IndexedDB schema mirroring the three server entities. Indexes cover the
 * access patterns the UI needs (by parent, by position) plus the sync
 * machinery (`dirty`, `updated_at`). `deleted` is a plain field we filter on.
 */
export class KanbanDB extends Dexie {
  projects!: Table<Project, string>;
  buckets!: Table<Bucket, string>;
  cards!: Table<Card, string>;

  constructor() {
    super('kanban');
    this.version(1).stores({
      projects: 'id, position, updated_at, deleted, dirty',
      buckets: 'id, project_id, position, updated_at, deleted, dirty',
      cards: 'id, bucket_id, project_id, position, updated_at, deleted, dirty'
    });
  }
}

export const db = new KanbanDB();

/**
 * Hard-remove a project and all of its buckets/cards from the local cache.
 * Used when the server reports access was revoked — these are NOT soft-deletes
 * to sync back, just rows we may no longer hold.
 */
export async function purgeProject(projectId: string): Promise<void> {
  await db.transaction('rw', db.projects, db.buckets, db.cards, async () => {
    await db.cards.where('project_id').equals(projectId).delete();
    await db.buckets.where('project_id').equals(projectId).delete();
    await db.projects.delete(projectId);
  });
}

/** Small key/value store for the sync cursor and auth token. */
const META_KEY = 'kanban-meta';

interface Meta {
  lastSeenSeq: number;
}

export function loadMeta(): Meta {
  if (typeof localStorage === 'undefined') return { lastSeenSeq: 0 };
  try {
    const raw = localStorage.getItem(META_KEY);
    return raw ? { lastSeenSeq: 0, ...JSON.parse(raw) } : { lastSeenSeq: 0 };
  } catch {
    return { lastSeenSeq: 0 };
  }
}

export function saveMeta(meta: Partial<Meta>): void {
  if (typeof localStorage === 'undefined') return;
  const merged = { ...loadMeta(), ...meta };
  localStorage.setItem(META_KEY, JSON.stringify(merged));
}
