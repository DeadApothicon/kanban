import { getToken } from './auth';

/**
 * Base URL of the FastAPI backend. Configurable at build time via
 * VITE_API_BASE; defaults to same-origin (Caddy reverse-proxies /auth and
 * /sync to the backend in the production deploy).
 */
export const API_BASE = import.meta.env.VITE_API_BASE ?? '';

export interface SyncPayload {
  last_seen_seq: number;
  projects: unknown[];
  buckets: unknown[];
  cards: unknown[];
}

export interface SyncResult {
  seq: number;
  projects: any[];
  buckets: any[];
  cards: any[];
}

export interface AuthResult {
  token: string;
  username: string;
}

/** Whether first-run setup is still needed (no account yet). */
export async function getAuthStatus(): Promise<{ configured: boolean }> {
  const res = await fetch(`${API_BASE}/auth/status`);
  if (!res.ok) throw new Error(`Status check failed (${res.status})`);
  return (await res.json()) as { configured: boolean };
}

/** First-run: create the single account and receive a session token. */
export async function setupAccount(username: string, password: string): Promise<AuthResult> {
  const res = await fetch(`${API_BASE}/auth/setup`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password })
  });
  if (res.status === 409) throw new Error('An account already exists. Please sign in.');
  if (res.status === 422) {
    const data = await res.json().catch(() => null);
    throw new Error(data?.detail ?? 'Invalid username or password');
  }
  if (!res.ok) throw new Error(`Setup failed (${res.status})`);
  return (await res.json()) as AuthResult;
}

export async function login(username: string, password: string): Promise<AuthResult> {
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password })
  });
  if (res.status === 401) throw new Error('Invalid username or password');
  if (!res.ok) throw new Error(`Login failed (${res.status})`);
  return (await res.json()) as AuthResult;
}

export async function postSync(payload: SyncPayload): Promise<SyncResult> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/sync`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify(payload)
  });
  if (!res.ok) throw new Error(`Sync failed (${res.status})`);
  return (await res.json()) as SyncResult;
}
