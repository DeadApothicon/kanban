export type Priority = 'none' | 'low' | 'medium' | 'high';

/** Fields shared by every synced entity. */
export interface SyncBase {
  id: string;
  position: number;
  created_at: string;
  updated_at: string;
  deleted: boolean;
  /** Local-only flag: needs pushing to the server. Never sent in the payload. */
  dirty?: number;
}

export type ProjectRole = 'owner' | 'read-write' | 'read';

export interface Project extends SyncBase {
  name: string;
  /** The current user's role on this project. Server-owned (set on sync); a
   * locally-created project is 'owner'. Undefined on legacy rows = full access. */
  role?: ProjectRole;
}

export interface Bucket extends SyncBase {
  project_id: string;
  name: string;
}

export interface Card extends SyncBase {
  bucket_id: string;
  project_id: string;
  title: string;
  notes: string;
  priority: Priority;
  due_date: string | null;
  tags: string[];
  /** Who created the card. Server-owned: 'ai' for assistant-created cards,
   * 'user' (or undefined on older rows) otherwise. Read-only on the client. */
  origin?: 'user' | 'ai';
}

export type Entity = Project | Bucket | Card;
