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

export interface Project extends SyncBase {
  name: string;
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
}

export type Entity = Project | Bucket | Card;
