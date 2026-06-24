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
  /** Project ids cached locally, so the server can flag any now-inaccessible. */
  known_project_ids: string[];
}

export interface SyncResult {
  seq: number;
  projects: any[];
  buckets: any[];
  cards: any[];
  /** Projects to drop from the local cache (access revoked/unshared). */
  removed_projects?: string[];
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

// --- API keys (AI assistant access) ----------------------------------------

export interface ApiKeyInfo {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  revoked: boolean;
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function listApiKeys(): Promise<ApiKeyInfo[]> {
  const res = await fetch(`${API_BASE}/auth/api-keys`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`Couldn't load API keys (${res.status})`);
  return (await res.json()).keys as ApiKeyInfo[];
}

/** Create a key. The plaintext `key` is returned only once — show it immediately. */
export async function createApiKey(
  name: string
): Promise<{ id: string; name: string; key: string }> {
  const res = await fetch(`${API_BASE}/auth/api-keys`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ name })
  });
  if (!res.ok) throw new Error(`Couldn't create API key (${res.status})`);
  return await res.json();
}

export async function revokeApiKey(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/auth/api-keys/${id}`, {
    method: 'DELETE',
    headers: authHeaders()
  });
  if (!res.ok) throw new Error(`Couldn't revoke API key (${res.status})`);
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
