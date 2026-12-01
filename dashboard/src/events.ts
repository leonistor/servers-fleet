// The event feed and the schedule, as the console's service holds them.
//
// Two payloads, both read-only, both from the same store:
//
//   GET /api/events?since&until&target&kind&limit   the feed and its coverage
//   GET /api/schedule                                 the jobs and their thresholds
//
// Three things in here are facts the view must not lose:
//
//   - `coverage: null` means the store has **never been wired**. It is not an
//     empty feed, and it is not "nothing happened".
//   - `computed: true` is a transition the console worked out; `computed: false`
//     is a line mirrored from a source that keeps its own history, and `source`
//     names it.
//   - `partial` names the sources the last refresh could not read. The feed is
//     incomplete, and the reader is told so where the feed is, not in a
//     tooltip.

export interface FeedEvent {
  kind: string;
  at: string | null;
  target: string | null;
  subject: string | null;
  detail: string | null;
  resolution: string | null;
  source: string | null;
  computed: boolean;
}

export interface Coverage {
  since: string | null;
  lastRefresh: string | null;
  refreshes: number | null;
  coversSeconds: number | null;
  retentionDays: number | null;
  partial: string[];
}

export interface EventsPayload {
  schemaVersion: number | null;
  generatedAt: string | null;
  events: FeedEvent[];
  coverage: Coverage | null;
}

export interface ScheduleJob {
  name: string;
  target: string | null;
  lastAttempt: string | null;
  outcome: string | null;
  lastSuccess: string | null;
  ageSeconds: number | null;
  age: string | null;
  thresholdSeconds: number | null;
  overdue: boolean;
}

export interface SchedulePayload {
  schemaVersion: number | null;
  generatedAt: string | null;
  jobs: ScheduleJob[];
  overdue: number;
}

// --- reading ---------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function readNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function parseEvent(raw: unknown): FeedEvent | null {
  if (!isRecord(raw)) return null;
  const kind = readString(raw.kind);
  if (kind === null) return null;
  return {
    kind,
    at: readString(raw.at),
    target: readString(raw.target),
    subject: readString(raw.subject),
    detail: readString(raw.detail),
    // A resolution is present only when the event has one.
    resolution: readString(raw.resolution),
    source: readString(raw.source),
    computed: raw.computed === true,
  };
}

function parseCoverage(raw: unknown): Coverage | null {
  if (!isRecord(raw)) return null;
  const partial = Array.isArray(raw.partial)
    ? raw.partial.filter((entry): entry is string => typeof entry === 'string')
    : [];
  return {
    since: readString(raw.since),
    lastRefresh: readString(raw.last_refresh),
    refreshes: readNumber(raw.refreshes),
    coversSeconds: readNumber(raw.covers_seconds),
    retentionDays: readNumber(raw.retention_days),
    partial,
  };
}

export function parseEventsPayload(raw: unknown): EventsPayload {
  const record = isRecord(raw) ? raw : {};
  const events = Array.isArray(record.events)
    ? record.events
        .map(parseEvent)
        .filter((event): event is FeedEvent => event !== null)
    : [];
  return {
    schemaVersion: readNumber(record.schema_version),
    generatedAt: readString(record.generated_at),
    events,
    // Absent and null mean the same thing here: the store has never been wired.
    coverage: parseCoverage(record.coverage),
  };
}

function parseJob(raw: unknown): ScheduleJob | null {
  if (!isRecord(raw)) return null;
  const name = readString(raw.name);
  if (name === null) return null;
  return {
    name,
    target: readString(raw.target),
    lastAttempt: readString(raw.last_attempt),
    outcome: readString(raw.outcome),
    lastSuccess: readString(raw.last_success),
    ageSeconds: readNumber(raw.age_seconds),
    age: readString(raw.age),
    thresholdSeconds: readNumber(raw.threshold_seconds),
    overdue: raw.overdue === true,
  };
}

export function parseSchedulePayload(raw: unknown): SchedulePayload {
  const record = isRecord(raw) ? raw : {};
  const jobs = Array.isArray(record.jobs)
    ? record.jobs
        .map(parseJob)
        .filter((job): job is ScheduleJob => job !== null)
    : [];
  return {
    schemaVersion: readNumber(record.schema_version),
    generatedAt: readString(record.generated_at),
    jobs,
    overdue: readNumber(record.overdue) ?? jobs.filter((job) => job.overdue).length,
  };
}

// --- the query -------------------------------------------------------------

export interface EventsQuery {
  since?: string | null;
  until?: string | null;
  target?: string | null;
  kind?: string | null;
  limit?: number;
}

export function eventsUrl(query: EventsQuery): string {
  const params = new URLSearchParams();
  if (query.since) params.set('since', query.since);
  if (query.until) params.set('until', query.until);
  if (query.target) params.set('target', query.target);
  if (query.kind) params.set('kind', query.kind);
  if (query.limit) params.set('limit', String(query.limit));
  const search = params.toString();
  return search ? `/api/events?${search}` : '/api/events';
}

// --- the words on screen ---------------------------------------------------

/** A duration in the API's own register ("40h", "2d"); a number if it must be. */
export function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return '—';
  const abs = Math.abs(seconds);
  if (abs < 60) return `${Math.round(seconds)}s`;
  if (abs < 3600) return `${Math.round(seconds / 60)}m`;
  if (abs < 86400) return `${Math.round(seconds / 3600)}h`;
  return `${Math.round(seconds / 86400)}d`;
}

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

/** An instant, in the console's format: "2026-11-23 17:55 UTC". */
export function stamp(iso: string | null): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return (
    `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} ` +
    `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())} UTC`
  );
}

/** How long ago an instant was, in the API's own register. */
export function ageText(iso: string | null, nowMs: number): string {
  if (!iso) return 'never';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  const seconds = Math.max(0, (nowMs - date.getTime()) / 1000);
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`;
  return `${Math.round(seconds / 86400)}d`;
}

/**
 * How old a refresh may be and still count as fresh.
 *
 * The service refreshes every minute (the console-event-log design), so five
 * minutes is five missed ticks. Under that, the store's word is a fact; over
 * it, the feed is behind and the view has to say so rather than read the
 * silence as "nothing happened".
 */
export const REFRESH_FRESH_SECONDS = 300;

export function isFresh(coverage: Coverage | null, nowMs: number): boolean {
  if (coverage === null || coverage.lastRefresh === null) return false;
  const at = new Date(coverage.lastRefresh).getTime();
  if (Number.isNaN(at)) return false;
  return (nowMs - at) / 1000 <= REFRESH_FRESH_SECONDS;
}

/** The window the reader can pick, and the `since` each one asks for. */
export interface Window {
  key: string;
  label: string;
  seconds: number | null;
}

export const WINDOWS: Window[] = [
  { key: 'all', label: 'all', seconds: null },
  { key: '1h', label: '1h', seconds: 3600 },
  { key: '6h', label: '6h', seconds: 6 * 3600 },
  { key: '24h', label: '24h', seconds: 24 * 3600 },
  { key: '7d', label: '7d', seconds: 7 * 86400 },
  { key: '30d', label: '30d', seconds: 30 * 86400 },
];

export function sinceFor(window: Window, nowMs: number): string | null {
  if (window.seconds === null) return null;
  return new Date(nowMs - window.seconds * 1000).toISOString();
}
