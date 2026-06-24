import { writable } from 'svelte/store';

const TOKEN_KEY = 'kanban-token';
const USERNAME_KEY = 'kanban-username';

function readToken(): string | null {
  if (typeof localStorage === 'undefined') return null;
  return localStorage.getItem(TOKEN_KEY);
}

function readUsername(): string | null {
  if (typeof localStorage === 'undefined') return null;
  return localStorage.getItem(USERNAME_KEY);
}

/** Reactive auth token. Cached in localStorage so the PWA opens offline. */
export const token = writable<string | null>(readToken());

/** Reactive username for display in the account panel. */
export const username = writable<string | null>(readUsername());

export interface Me {
  id: string;
  username: string;
  role: string; // installation role: 'admin' | 'user'
}

/** The signed-in user's identity + installation role (from GET /auth/me).
 * Populated after auth so the UI can show admin-only controls. */
export const me = writable<Me | null>(null);

export function setSession(value: string, user: string): void {
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(TOKEN_KEY, value);
    localStorage.setItem(USERNAME_KEY, user);
  }
  token.set(value);
  username.set(user);
}

export function clearToken(): void {
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USERNAME_KEY);
  }
  token.set(null);
  username.set(null);
  me.set(null);
}

export function getToken(): string | null {
  return readToken();
}
