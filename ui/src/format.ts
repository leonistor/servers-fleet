import type { Health, Risk } from './types';

// Precedence from design.md: contradicted > silent > degraded > ok.
export const HEALTH_ORDER: Health[] = ['contradicted', 'silent', 'degraded', 'ok'];

export const HEALTH_MEANING: Record<Health, string> = {
  contradicted: 'The target disagrees with the declaration (exposed, undeclared, missing, unbacked).',
  silent: 'Something that should have reported did not: a stale capture, a mirror, a heartbeat that never arrived.',
  degraded: 'It is what it says, with a clock on it: a pending reboot, upgradable packages, a full disk.',
  ok: 'Declared, observed, reporting. Nothing wrong that drift can see.',
};

export const RISK_MEANING: Record<Risk, string> = {
  customer: 'The paying customer’s live site. Changes need approval in words. A plan is not approval.',
  internal: 'Our own targets. Changes are derived from reviewed deploy files and canaried on one target first.',
  scratch: 'Disposable. Changes are free; a rebuild is the recovery.',
  external: 'Not a target. A public endpoint or the off-box repository.',
};

export function healthRank(h: Health): number {
  return HEALTH_ORDER.indexOf(h);
}

// Ages arrive as strings from the API ("35h", "2d"). When a string is absent
// but a number is present, render the number the same way the API does.
export function ageText(age: string | null | undefined, seconds: number | null | undefined): string {
  if (age) return age;
  if (seconds == null) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`;
  return `${Math.round(seconds / 86400)}d`;
}

const pad = (n: number) => String(n).padStart(2, '0');

// 2026-11-10T15:16:21+00:00 -> "2026-11-10 15:16 UTC"
export function utcStamp(iso: string | null | undefined): string {
  if (!iso) return 'never';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

export function secondsToHours(seconds: number): string {
  return `${Math.round(seconds / 3600)}h`;
}

// Words for the push and route states. "absent" is the one that must never
// read as an empty cell: it means nothing has ever arrived.
export function pushWord(state: string): string {
  switch (state) {
    case 'ok':
      return 'ok';
    case 'stale':
      return 'stale';
    case 'failed':
      return 'failed';
    case 'absent':
      return 'never arrived';
    default:
      return state;
  }
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

// How long since an instant, in the same register the API uses ("53m", "2h", "2d").
// Used where the page itself is the thing that is old (a bundle, a held screen).
export function sinceText(iso: string, nowMs: number): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '—';
  const s = Math.max(0, (nowMs - t) / 1000);
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 48 * 3600) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

// The next scheduled attempt is due heartbeat_hours after the last one. Derived from
// two payload fields; the drawer labels it so nobody mistakes it for a reported time.
export function nextDue(lastAttemptIso: string | null | undefined, heartbeatHours: number, nowMs: number): { at: string; overdue: boolean } | null {
  if (!lastAttemptIso) return null;
  const t = new Date(lastAttemptIso).getTime();
  if (Number.isNaN(t)) return null;
  const due = t + heartbeatHours * 3600_000;
  return { at: new Date(due).toISOString(), overdue: nowMs > due };
}
