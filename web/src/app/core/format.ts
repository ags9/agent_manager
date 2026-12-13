export function when(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso); const s = (Date.now() - d.getTime()) / 1000;
  if (s < 60) return 'just now'; if (s < 3600) return `${Math.floor(s / 60)} min ago`; if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' · ' + d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}
export function clock(iso: string | null | undefined): string { return iso ? new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' }) : ''; }
export function usd(n: number | null | undefined): string { const v = n ?? 0; return v === 0 ? '$0' : v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`; }
export function pct(n: number | null | undefined): string { return n === null || n === undefined ? '—' : `${Math.round(n * 100)}%`; }
export const STATUS_CHIP: Record<string, string> = { running: 'blue', waiting: 'amber', succeeded: 'green', failed: 'red', cancelled: '', pending: 'amber', approved: 'green', rejected: 'red', changes: 'amber', auto: 'violet', ready: 'green', draft: '', active: 'green', paused: 'amber' };
export const STATUS_WORD: Record<string, string> = { waiting: 'waiting on a person', changes: 'sent back', auto: 'passed on record', pending: 'needs a decision' };
export function word(status: string): string { return STATUS_WORD[status] ?? status; }

/** A run's status in words. "Waiting" says on what: a person, or an outside system. */
export function runWord(r: { status: string; waiting_on?: { kind: string; event: string | null }[] }): string {
  if (r.status !== 'waiting') return word(r.status);
  const on = r.waiting_on ?? [];
  if (on.some((x) => x.kind === 'human.approval')) return word('waiting');
  return on.some((x) => x.event === 'GitHub') ? 'waiting on GitHub' : on.length ? 'waiting for an event' : word('waiting');
}
