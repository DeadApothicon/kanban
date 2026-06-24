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
  role?: string;
}

export interface InviteInfo {
  id: string;
  role: string;
  expires_at: string | null;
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

// --- invites + self-service password ---------------------------------------

/** Validate an invite link before showing the accept form. */
export async function getInviteInfo(token: string): Promise<InviteInfo> {
  const res = await fetch(`${API_BASE}/auth/invite/${encodeURIComponent(token)}`);
  if (res.status === 404) throw new Error('This invite link is invalid, used, or expired.');
  if (!res.ok) throw new Error(`Couldn't load invite (${res.status})`);
  return (await res.json()) as InviteInfo;
}

/** Accept an invite: create the account behind it and receive a session token. */
export async function acceptInvite(
  token: string,
  username: string,
  password: string
): Promise<AuthResult> {
  const res = await fetch(`${API_BASE}/auth/invite/${encodeURIComponent(token)}/accept`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password })
  });
  if (res.status === 404) throw new Error('This invite link is invalid, used, or expired.');
  if (res.status === 422) {
    const data = await res.json().catch(() => null);
    throw new Error(data?.detail ?? 'Invalid username or password');
  }
  if (!res.ok) throw new Error(`Couldn't accept invite (${res.status})`);
  return (await res.json()) as AuthResult;
}

/** Self-service password change for the signed-in user. */
export async function changePassword(
  currentPassword: string,
  newPassword: string
): Promise<void> {
  const res = await fetch(`${API_BASE}/auth/change-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword })
  });
  if (res.status === 403) throw new Error('Current password is incorrect.');
  if (res.status === 422) {
    const data = await res.json().catch(() => null);
    throw new Error(data?.detail ?? 'Password must be at least 8 characters.');
  }
  if (!res.ok) throw new Error(`Couldn't change password (${res.status})`);
}

// --- identity / users / invites / sharing (Phase 2) ------------------------

export interface MeInfo {
  id: string;
  username: string;
  role: string;
}

export interface AdminUser {
  id: string;
  username: string;
  role: string;
  disabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProjectMember {
  user_id: string;
  username: string;
  role: string;
  is_owner: boolean;
}

export interface BasicUser {
  id: string;
  username: string;
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function jsonOrThrow<T>(res: Response, what: string): Promise<T> {
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new Error(data?.detail ?? `${what} (${res.status})`);
  }
  return (await res.json()) as T;
}

export async function getMe(): Promise<MeInfo> {
  const res = await fetch(`${API_BASE}/auth/me`, { headers: authHeaders() });
  return jsonOrThrow<MeInfo>(res, "Couldn't load identity");
}

/** Directory of users (id + username) for share pickers. */
export async function listUsersBasic(): Promise<BasicUser[]> {
  const res = await fetch(`${API_BASE}/users`, { headers: authHeaders() });
  return (await jsonOrThrow<{ users: BasicUser[] }>(res, "Couldn't load users")).users;
}

// --- admin: user management -------------------------------------------------

export async function adminListUsers(): Promise<AdminUser[]> {
  const res = await fetch(`${API_BASE}/admin/users`, { headers: authHeaders() });
  return (await jsonOrThrow<{ users: AdminUser[] }>(res, "Couldn't load users")).users;
}

export async function adminCreateInvite(
  role: string
): Promise<{ token: string; role: string; accept_path: string }> {
  const res = await fetch(`${API_BASE}/admin/invites`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ role })
  });
  return jsonOrThrow(res, "Couldn't create invite");
}

export async function adminUpdateUser(
  userId: string,
  patch: { role?: string; disabled?: boolean }
): Promise<AdminUser> {
  const res = await fetch(`${API_BASE}/admin/users/${userId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(patch)
  });
  return jsonOrThrow<AdminUser>(res, "Couldn't update user");
}

export async function adminResetPassword(userId: string, newPassword: string): Promise<void> {
  const res = await fetch(`${API_BASE}/admin/users/${userId}/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ new_password: newPassword })
  });
  await jsonOrThrow(res, "Couldn't reset password");
}

export async function adminDeleteUser(userId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/admin/users/${userId}`, {
    method: 'DELETE',
    headers: authHeaders()
  });
  await jsonOrThrow(res, "Couldn't delete user");
}

// --- project sharing (owner) ------------------------------------------------

export async function listShares(projectId: string): Promise<ProjectMember[]> {
  const res = await fetch(`${API_BASE}/projects/${projectId}/shares`, { headers: authHeaders() });
  return (await jsonOrThrow<{ members: ProjectMember[] }>(res, "Couldn't load members")).members;
}

export async function addShare(
  projectId: string,
  userId: string,
  role: string
): Promise<ProjectMember> {
  const res = await fetch(`${API_BASE}/projects/${projectId}/shares`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ user_id: userId, role })
  });
  return jsonOrThrow<ProjectMember>(res, "Couldn't share project");
}

export async function updateShare(
  projectId: string,
  userId: string,
  role: string
): Promise<ProjectMember> {
  const res = await fetch(`${API_BASE}/projects/${projectId}/shares/${userId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ role })
  });
  return jsonOrThrow<ProjectMember>(res, "Couldn't update member");
}

export async function removeShare(projectId: string, userId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/projects/${projectId}/shares/${userId}`, {
    method: 'DELETE',
    headers: authHeaders()
  });
  await jsonOrThrow(res, "Couldn't remove member");
}

// --- API keys (AI assistant access) ----------------------------------------

export interface ApiKeyInfo {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  revoked: boolean;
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
