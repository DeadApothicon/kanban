import type { Priority } from './types';

/** Priority → accent colour. Kept in one place so cards and editor agree. */
export const PRIORITY_COLORS: Record<Priority, string> = {
  none: '#64748b', // slate
  low: '#22c55e', // green
  medium: '#f59e0b', // amber
  high: '#ef4444' // red
};

export const PRIORITY_LABELS: Record<Priority, string> = {
  none: 'None',
  low: 'Low',
  medium: 'Medium',
  high: 'High'
};

export const PRIORITIES: Priority[] = ['none', 'low', 'medium', 'high'];

/** Format an ISO date (yyyy-mm-dd) for display. */
export function formatDue(due: string | null): string {
  if (!due) return '';
  const d = new Date(due + (due.length === 10 ? 'T00:00:00' : ''));
  if (isNaN(d.getTime())) return due;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

/** True if the due date is before today (local). */
export function isOverdue(due: string | null): boolean {
  if (!due) return false;
  const d = new Date(due + (due.length === 10 ? 'T00:00:00' : ''));
  if (isNaN(d.getTime())) return false;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return d.getTime() < today.getTime();
}

/** Parse a comma/space separated tag string into a clean unique array. */
export function parseTags(input: string): string[] {
  return Array.from(
    new Set(
      input
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean)
    )
  );
}
