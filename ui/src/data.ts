import type { FleetPayload, Meta, NodeDetail } from './types';
import { parseSubjects } from './subjects';
import {
  eventsUrl,
  narrowEvents,
  parseEventsPayload,
  parseSchedulePayload,
  type EventsPayload,
  type EventsQuery,
  type SchedulePayload,
} from './events';

// Where a payload came from. The fleet picks the tier; node detail is fetched from
// the same tier and never falls through to another one, so one screen never mixes
// a live fleet with a sample's detail (or a bundle's with a live one).
//   live    /api/fleet, /api/nodes/{t}                      the running service
//   bundle  fleet.json, nodes/{t}.json (next to the page)  console_server.py export
//   mock    /mock/fleet.json, /mock/nodes/{t}.json         the committed sample, dev only
export type Source = 'live' | 'bundle' | 'mock';

export interface Loaded<T> {
  payload: T;
  source: Source;
}

export const SUPPORTED_SCHEMA = 1;

// Relative to the page, so an export works from any directory it is served from.
const bundleUrl = (path: string) => new URL(path, document.baseURI).toString();

async function getJson(url: string): Promise<unknown> {
  const res = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
  // A dev target or SPA host answers unknown paths with index.html and 200, so the
  // content type is part of the check, not just the status.
  const type = res.headers.get('content-type') ?? '';
  if (!res.ok) throw new Error(`${url} answered ${res.status}`);
  if (!type.includes('application/json')) throw new Error(`${url} did not return JSON`);
  return res.json();
}

// The sample's node files predate schema_version; only the sample may omit it. A live
// or exported payload that omits it is a fault, not a default.
// Every tier is held to the same shape: schema_version is required, not defaulted.
function checkSchema<T extends { schema_version?: number }>(value: unknown): T {
  const p = value as T;
  if (!p || typeof p !== 'object') throw new Error('payload is not an object');
  if (p.schema_version !== SUPPORTED_SCHEMA) {
    throw new Error(`schema_version ${p.schema_version} is not ${SUPPORTED_SCHEMA}`);
  }
  return p;
}

function checkFleet(value: unknown): FleetPayload {
  const p = checkSchema<FleetPayload>(value);
  if (!Array.isArray(p.nodes)) throw new Error('payload has no nodes');
  // `subjects` is additive to schema 1: a payload written before it — the committed
  // sample, an older bundle — means "no subjects", not a broken payload. A row the
  // reader cannot make sense of is a fault, not a row to drop in silence: a ledger
  // that quietly loses a subject would read as a fleet that declares fewer.
  const parsed = parseSubjects(p.subjects);
  if (parsed.unreadable > 0) {
    throw new Error(`${parsed.unreadable} subject row(s) in the payload could not be read`);
  }
  p.subjects = parsed.subjects;
  // `feed` is additive too. Keep an absent block absent: the band says the feed was
  // not in this payload rather than drawing a zero it did not read.
  if (p.feed === undefined) p.feed = null;
  return p;
}

// Each step is tried in order; the reasons are kept so a total failure can say why.
export async function loadFleet(): Promise<Loaded<FleetPayload>> {
  const steps: [Source, () => Promise<FleetPayload>][] = [
    ['live', async () => checkFleet(await getJson('/api/fleet'))],
    ['bundle', async () => checkFleet(await getJson(bundleUrl('fleet.json')))],
    ['mock', async () => checkFleet(await getJson('/mock/fleet.json'))],
  ];
  const failures: string[] = [];
  for (const [source, step] of steps) {
    try {
      return { payload: await step(), source };
    } catch (e) {
      failures.push(`${source}: ${(e as Error).message}`);
    }
  }
  throw new Error(failures.join(' · '));
}

// Detail comes from the tier the fleet came from, and only that tier.
export async function loadNode(target: string, source: Source): Promise<NodeDetail> {
  const name = encodeURIComponent(target);
  const url =
    source === 'live'
      ? `/api/nodes/${name}`
      : source === 'bundle'
        ? bundleUrl(`nodes/${name}.json`)
        : `/mock/nodes/${name}.json`;
  return checkSchema<NodeDetail>(await getJson(url));
}

// Fallback only: a live service older than the declaration field answers it here.
// Read it when the fleet payload has no declaration block.
export async function loadMeta(): Promise<Meta | null> {
  try {
    return checkSchema<Meta>(await getJson('/api/meta'));
  } catch {
    return null;
  }
}

// The feed and the schedule are read from the same service and under the same rule
// as the fleet: the answer must be JSON and must carry the schema version. The
// window, the target and the kind are the service's to apply; a bundle has no query
// endpoint, so its frozen `events.json` is narrowed here instead.
export async function loadEvents(query: EventsQuery, source: Source): Promise<Loaded<EventsPayload>> {
  const url = source === 'live' ? eventsUrl(query) : source === 'bundle' ? bundleUrl('events.json') : '/mock/events.json';
  const payload = parseEventsPayload(await getJson(url));
  if (payload.schemaVersion !== SUPPORTED_SCHEMA) {
    throw new Error(`${url}: schema_version ${payload.schemaVersion} is not ${SUPPORTED_SCHEMA}`);
  }
  return { payload: source === 'live' ? payload : narrowEvents(payload, query), source };
}

export async function loadSchedule(source: Source): Promise<Loaded<SchedulePayload>> {
  const url = source === 'live' ? '/api/schedule' : source === 'bundle' ? bundleUrl('schedule.json') : '/mock/schedule.json';
  const payload = parseSchedulePayload(await getJson(url));
  if (payload.schemaVersion !== SUPPORTED_SCHEMA) {
    throw new Error(`${url}: schema_version ${payload.schemaVersion} is not ${SUPPORTED_SCHEMA}`);
  }
  return { payload, source };
}
