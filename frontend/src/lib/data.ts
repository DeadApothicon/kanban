/**
 * Local-first CRUD against IndexedDB. Every mutation writes locally and
 * immediately (never blocks on the network), stamps `updated_at`, and marks
 * the row dirty for the sync client to drain. Deletes are soft (deleted=true).
 */
import { db } from './db';
import type { Bucket, Card, Priority, Project } from './types';

function uuid(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  // Fallback for older runtimes.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

function now(): string {
  return new Date().toISOString();
}

// ---------------------------------------------------------------------------
// Projects
// ---------------------------------------------------------------------------

export async function createProject(name: string): Promise<Project> {
  const ts = now();
  const siblings = await db.projects.filter((p) => !p.deleted).toArray();
  const project: Project = {
    id: uuid(),
    name: name.trim() || 'Untitled project',
    position: siblings.length,
    created_at: ts,
    updated_at: ts,
    deleted: false,
    dirty: 1,
    // You own what you create; the server confirms this on the next sync.
    role: 'owner'
  };
  await db.projects.put(project);
  return project;
}

export async function renameProject(id: string, name: string): Promise<void> {
  await db.projects.update(id, { name: name.trim(), updated_at: now(), dirty: 1 });
}

export async function deleteProject(id: string): Promise<void> {
  const ts = now();
  await db.transaction('rw', db.projects, db.buckets, db.cards, async () => {
    await db.projects.update(id, { deleted: true, updated_at: ts, dirty: 1 });
    // Cascade soft-delete to descendants so they vanish and propagate.
    const buckets = await db.buckets.where('project_id').equals(id).toArray();
    for (const b of buckets) {
      await db.buckets.update(b.id, { deleted: true, updated_at: ts, dirty: 1 });
    }
    const cards = await db.cards.where('project_id').equals(id).toArray();
    for (const c of cards) {
      await db.cards.update(c.id, { deleted: true, updated_at: ts, dirty: 1 });
    }
  });
}

// ---------------------------------------------------------------------------
// Buckets
// ---------------------------------------------------------------------------

export async function createBucket(projectId: string, name: string): Promise<Bucket> {
  const ts = now();
  const siblings = await db.buckets
    .where('project_id')
    .equals(projectId)
    .filter((b) => !b.deleted)
    .toArray();
  const bucket: Bucket = {
    id: uuid(),
    project_id: projectId,
    name: name.trim() || 'Untitled bucket',
    position: siblings.length,
    created_at: ts,
    updated_at: ts,
    deleted: false,
    dirty: 1
  };
  await db.buckets.put(bucket);
  return bucket;
}

export async function renameBucket(id: string, name: string): Promise<void> {
  await db.buckets.update(id, { name: name.trim(), updated_at: now(), dirty: 1 });
}

export async function deleteBucket(id: string): Promise<void> {
  const ts = now();
  await db.transaction('rw', db.buckets, db.cards, async () => {
    await db.buckets.update(id, { deleted: true, updated_at: ts, dirty: 1 });
    const cards = await db.cards.where('bucket_id').equals(id).toArray();
    for (const c of cards) {
      await db.cards.update(c.id, { deleted: true, updated_at: ts, dirty: 1 });
    }
  });
}

// ---------------------------------------------------------------------------
// Cards
// ---------------------------------------------------------------------------

export interface CardInput {
  title: string;
  notes?: string;
  priority?: Priority;
  due_date?: string | null;
  tags?: string[];
}

export async function createCard(
  projectId: string,
  bucketId: string,
  input: CardInput
): Promise<Card> {
  const ts = now();
  const siblings = await db.cards
    .where('bucket_id')
    .equals(bucketId)
    .filter((c) => !c.deleted)
    .toArray();
  const card: Card = {
    id: uuid(),
    bucket_id: bucketId,
    project_id: projectId,
    position: siblings.length,
    title: input.title.trim(),
    notes: input.notes ?? '',
    priority: input.priority ?? 'none',
    due_date: input.due_date ?? null,
    tags: input.tags ?? [],
    created_at: ts,
    updated_at: ts,
    deleted: false,
    dirty: 1
  };
  await db.cards.put(card);
  return card;
}

export async function updateCard(id: string, patch: Partial<CardInput>): Promise<void> {
  await db.cards.update(id, { ...patch, updated_at: now(), dirty: 1 });
}

export async function deleteCard(id: string): Promise<void> {
  await db.cards.update(id, { deleted: true, updated_at: now(), dirty: 1 });
}

/** Move a card to a (possibly different) bucket, inserting at `targetIndex`. */
export async function moveCard(
  cardId: string,
  toBucketId: string,
  targetIndex: number
): Promise<void> {
  const ts = now();
  await db.transaction('rw', db.cards, async () => {
    const card = await db.cards.get(cardId);
    if (!card) return;
    const fromBucketId = card.bucket_id;

    await db.cards.update(cardId, {
      bucket_id: toBucketId,
      updated_at: ts,
      dirty: 1
    });

    // Renumber the destination list with the card placed at targetIndex.
    const dest = (
      await db.cards.where('bucket_id').equals(toBucketId).filter((c) => !c.deleted).toArray()
    )
      .filter((c) => c.id !== cardId)
      .sort((a, b) => a.position - b.position);
    const movedCard = await db.cards.get(cardId);
    if (movedCard) {
      const clamped = Math.max(0, Math.min(targetIndex, dest.length));
      dest.splice(clamped, 0, movedCard);
    }
    await renumber('cards', dest, ts);

    // If it left another bucket, compact the source list too.
    if (fromBucketId !== toBucketId) {
      const src = (
        await db.cards.where('bucket_id').equals(fromBucketId).filter((c) => !c.deleted).toArray()
      ).sort((a, b) => a.position - b.position);
      await renumber('cards', src, ts);
    }
  });
}

// ---------------------------------------------------------------------------
// Reordering (Chunk 9: up/down arrows) + shared renumber helper
// ---------------------------------------------------------------------------

type Table = 'projects' | 'buckets' | 'cards';

async function renumber(table: Table, ordered: { id: string }[], ts: string): Promise<void> {
  for (let i = 0; i < ordered.length; i++) {
    await db[table].update(ordered[i].id, { position: i, updated_at: ts, dirty: 1 });
  }
}

async function reorder(table: Table, items: { id: string }[], id: string, dir: -1 | 1) {
  const idx = items.findIndex((x) => x.id === id);
  const swap = idx + dir;
  if (idx < 0 || swap < 0 || swap >= items.length) return;
  const ordered = items.slice();
  [ordered[idx], ordered[swap]] = [ordered[swap], ordered[idx]];
  await renumber(table, ordered, now());
}

export async function moveProject(id: string, dir: -1 | 1): Promise<void> {
  const items = (await db.projects.filter((p) => !p.deleted).toArray()).sort(
    (a, b) => a.position - b.position
  );
  await db.transaction('rw', db.projects, () => reorder('projects', items, id, dir));
}

export async function moveBucket(projectId: string, id: string, dir: -1 | 1): Promise<void> {
  const items = (
    await db.buckets.where('project_id').equals(projectId).filter((b) => !b.deleted).toArray()
  ).sort((a, b) => a.position - b.position);
  await db.transaction('rw', db.buckets, () => reorder('buckets', items, id, dir));
}

/** Reorder a card up/down within its current bucket (no drag). */
export async function reorderCard(bucketId: string, id: string, dir: -1 | 1): Promise<void> {
  const items = (
    await db.cards.where('bucket_id').equals(bucketId).filter((c) => !c.deleted).toArray()
  ).sort((a, b) => a.position - b.position);
  await db.transaction('rw', db.cards, () => reorder('cards', items, id, dir));
}
