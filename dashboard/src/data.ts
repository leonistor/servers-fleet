// The console's tier rule, kept from ui/src/data.ts: a payload carries the tier it came
// from, and a screen never mixes one tier with another. The dashboard is served by
// console_server.py and holds no copy of the data, so today it has exactly one tier —
// `live`, GET /api/fleet. `bundle` and `mock` are named so the tier is rendered
// generically, but no sample fallback exists here: a dashboard bundle carries none
// (vite.config.ts turns copyPublicDir off), so "anything else" is a guard, not a source.
import {
  eventsUrl,
  parseEventsPayload,
  parseSchedulePayload,
  type EventsPayload,
  type EventsQuery,
  type SchedulePayload,
} from '@/events';

export type Source = 'live' | 'bundle' | 'mock';

export interface Loaded<T> {
  payload: T;
  source: Source;
}

export const SUPPORTED_SCHEMA = 1;

// `subjects` lands with the projection (tasks 2.1–2.3). Until then /api/fleet has no such
// key: it is optional here, and its absence is the expected state — not an error, not zero.
export interface FleetPayload {
  schema_version?: number;
  subjects?: unknown[];
  /** The console's machines and the relationships between them. */
  nodes?: unknown[];
  edges?: unknown[];
  [key: string]: unknown;
}

async function getJson(url: string): Promise<unknown> {
  const res = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
  // A dev target or SPA host answers unknown paths with index.html and 200, so the content
  // type is part of the check, not just the status.
  const type = res.headers.get('content-type') ?? '';
  if (!res.ok) throw new Error(`${url} answered ${res.status}`);
  if (!type.includes('application/json')) throw new Error(`${url} did not return JSON`);
  return res.json();
}

// The console's rule, kept strict: every tier must carry the schema version, not default it.
function checkSchema<T extends { schema_version?: number }>(value: unknown): T {
  const p = value as T;
  if (!p || typeof p !== 'object') throw new Error('payload is not an object');
  if (p.schema_version !== SUPPORTED_SCHEMA) {
    throw new Error(`schema_version ${p.schema_version} is not ${SUPPORTED_SCHEMA}`);
  }
  return p;
}

export async function loadFleet(): Promise<Loaded<FleetPayload>> {
  return { payload: checkSchema<FleetPayload>(await getJson('/api/fleet')), source: 'live' };
}

// The feed and the schedule are read from the same service and under the same
// rule: the answer must be JSON and must carry the schema version. The window,
// the target and the kind are the service's to apply — the view asks for what it
// wants to show and does not re-derive a window of its own.
export async function loadEvents(query: EventsQuery): Promise<Loaded<EventsPayload>> {
  const payload = parseEventsPayload(await getJson(eventsUrl(query)));
  if (payload.schemaVersion !== SUPPORTED_SCHEMA) {
    throw new Error(`schema_version ${payload.schemaVersion} is ${SUPPORTED_SCHEMA}`);
  }
  return { payload, source: 'live' };
}

export async function loadSchedule(): Promise<Loaded<SchedulePayload>> {
  const payload = parseSchedulePayload(await getJson('/api/schedule'));
  if (payload.schemaVersion !== SUPPORTED_SCHEMA) {
    throw new Error(`schema_version ${payload.schemaVersion} is ${SUPPORTED_SCHEMA}`);
  }
  return { payload, source: 'live' };
}
