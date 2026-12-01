// The subject row, as the projection draws it.
//
// `console_data.subjects()` is the only source of these rows. It already holds
// the fleet's own order — `contradicted > silent > degraded > ok`, then kind,
// then name — and it already draws every declared subject, including the ones
// nobody observed and the dormant stack whose container is stopped. This file
// reads that payload and never re-derives a subject, a health word, a verdict
// or an order.
//
// Two absences are kept apart all the way through, because the fleet already
// keeps them apart:
//
//   - **empty** — the declaration holds nothing for this subject. `null` here
//     is a fact about the declaration, not a failed collection.
//   - **unobserved** — nobody looked. It reads "not observed", never "0".
//
// Nothing is asserted that was not read: a side that was never observed is
// `unknown`, which is not `differs`.

export const SUBJECT_KINDS = ['target', 'stack', 'app', 'instrument'] as const;
export type SubjectKind = (typeof SUBJECT_KINDS)[number];

export const HEALTH_WORDS = ['contradicted', 'silent', 'degraded', 'ok'] as const;
export type Health = (typeof HEALTH_WORDS)[number];

export const VERDICTS = ['match', 'differs', 'unknown'] as const;
export type Verdict = (typeof VERDICTS)[number];

// The fleet's own health vocabulary, in its own words (the console's
// `ui/src/format.ts` is the source; this is the same meaning, restated for a
// screen that shows one word beside a colour).
export const HEALTH_MEANING: Record<Health, string> = {
  contradicted: 'The declaration and the observation disagree.',
  silent: 'Something that should have reported did not.',
  degraded: 'As declared, with a clock on it.',
  ok: 'Declared, observed, reporting. Nothing wrong that drift can see.',
};

// The colour repeats the word; it never replaces it. The shape repeats it too,
// the way the console does: solid for a disagreement, dashed for an absence.
export const HEALTH_SHAPE: Record<Health, string> = {
  contradicted: 'solid',
  silent: 'dashed',
  degraded: 'solid',
  ok: 'solid',
};

export interface Reason {
  state: string;
  detail: string;
  category: string;
}

export interface Comparison {
  field: string;
  declared: string | null;
  observed: string | null;
  verdict: Verdict;
  source: string | null;
}

export interface Lifecycle {
  declared: string | null;
  dormant: boolean;
  observed: string | null;
  source: string | null;
}

export interface Cost {
  bindBytes: number | null;
  imageBytes: number | null;
  layerBytes: number | null;
  totalBytes: number | null;
  complete: boolean;
  note: string | null;
}

// A subject's own captures: how many it declares, and whether the target was
// actually given them.
export interface SubjectCapture {
  shape: 'subject';
  declared: number;
  rendered: boolean | null;
  scopeRead: boolean;
  lastSuccess: string | null;
  ageSeconds: number | null;
  age: string | null;
}

// A target's capture is the fleet's own record of the target's data — a
// different thing under the same word, so it is read as a different shape.
export interface TargetCapture {
  shape: 'target';
  state: string | null;
  lastSuccess: string | null;
  ageSeconds: number | null;
  age: string | null;
  limitHours: number | null;
  result: string | null;
  error: string | null;
  bytesAdded: number | null;
}

export type Capture = SubjectCapture | TargetCapture;

export interface Observation {
  collectedAt: string | null;
  ageSeconds: number | null;
  age: string | null;
  // 'read' | 'absent' | 'denied' | null (the snapshot predates the fact).
  dockerRead: string | null;
}

export interface Subject {
  kind: SubjectKind;
  name: string;
  target: string;
  health: Health | string;
  reasons: Reason[];
  comparisons: Comparison[];
  lifecycle: Lifecycle | null;
  cost: Cost | null;
  memoryBytes: number | null;
  capture: Capture | null;
  observation: Observation | null;
  runbook: string | null;
}

export interface ParsedSubjects {
  subjects: Subject[];
  // Rows the payload carried that this reader could not make sense of. They
  // are counted, never dropped silently.
  unreadable: number;
}

// --- reading ---------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return null;
}

function readNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function readBoolean(value: unknown): boolean | null {
  return typeof value === 'boolean' ? value : null;
}

function readKind(value: unknown): SubjectKind | null {
  return typeof value === 'string' && (SUBJECT_KINDS as readonly string[]).includes(value)
    ? (value as SubjectKind)
    : null;
}

function readHealth(value: unknown): Health | string {
  return typeof value === 'string' && value.length > 0 ? value : 'unknown';
}

function readVerdict(value: unknown): Verdict {
  return typeof value === 'string' && (VERDICTS as readonly string[]).includes(value)
    ? (value as Verdict)
    : 'unknown';
}

function parseReasons(raw: unknown): Reason[] {
  if (!Array.isArray(raw)) return [];
  const reasons: Reason[] = [];
  for (const entry of raw) {
    if (!isRecord(entry)) continue;
    const detail = readString(entry.detail);
    if (detail === null) continue;
    reasons.push({
      state: readString(entry.state) ?? 'unknown',
      detail,
      category: readString(entry.category) ?? 'unknown',
    });
  }
  return reasons;
}

function parseComparisons(raw: unknown): Comparison[] {
  if (!Array.isArray(raw)) return [];
  const comparisons: Comparison[] = [];
  for (const entry of raw) {
    if (!isRecord(entry)) continue;
    const field = readString(entry.field);
    if (field === null) continue;
    comparisons.push({
      field,
      declared: readString(entry.declared),
      observed: readString(entry.observed),
      verdict: readVerdict(entry.verdict),
      source: readString(entry.source),
    });
  }
  return comparisons;
}

function parseLifecycle(raw: unknown): Lifecycle | null {
  if (!isRecord(raw)) return null;
  return {
    declared: readString(raw.declared),
    dormant: raw.dormant === true,
    observed: readString(raw.observed),
    source: readString(raw.source),
  };
}

function parseCost(raw: unknown): Cost | null {
  if (!isRecord(raw)) return null;
  return {
    bindBytes: readNumber(raw.bind_bytes),
    imageBytes: readNumber(raw.image_bytes),
    layerBytes: readNumber(raw.layer_bytes),
    totalBytes: readNumber(raw.total_bytes),
    complete: raw.complete === true,
    note: readString(raw.note),
  };
}

function parseCapture(raw: unknown): Capture | null {
  if (!isRecord(raw)) return null;
  // The two shapes share a word and not a meaning: a subject's capture counts
  // what it declares, a target's capture is the fleet's own record.
  if (typeof raw.declared === 'number') {
    return {
      shape: 'subject',
      declared: raw.declared,
      rendered: readBoolean(raw.rendered),
      scopeRead: raw.scope_read === true,
      lastSuccess: readString(raw.last_success),
      ageSeconds: readNumber(raw.age_seconds),
      age: readString(raw.age),
    };
  }
  return {
    shape: 'target',
    state: readString(raw.state),
    lastSuccess: readString(raw.last_success),
    ageSeconds: readNumber(raw.age_seconds),
    age: readString(raw.age),
    limitHours: readNumber(raw.limit_hours),
    result: readString(raw.result),
    error: readString(raw.error),
    bytesAdded: readNumber(raw.bytes_added),
  };
}

function parseObservation(raw: unknown): Observation | null {
  if (!isRecord(raw)) return null;
  return {
    collectedAt: readString(raw.collected_at),
    ageSeconds: readNumber(raw.age_seconds),
    age: readString(raw.age),
    dockerRead: readString(raw.docker_read),
  };
}

function parseSubject(raw: unknown): Subject | null {
  if (!isRecord(raw)) return null;
  const kind = readKind(raw.kind);
  const name = readString(raw.name);
  // A row without a kind or a name is not a subject this reader can draw. It
  // is counted, not invented and not dropped in silence.
  if (kind === null || name === null || name === '') return null;
  return {
    kind,
    name,
    target: readString(raw.target) ?? name,
    health: readHealth(raw.health),
    reasons: parseReasons(raw.reasons),
    comparisons: parseComparisons(raw.comparisons),
    lifecycle: parseLifecycle(raw.lifecycle),
    cost: parseCost(raw.cost),
    memoryBytes: readNumber(raw.memory_bytes),
    capture: parseCapture(raw.capture),
    observation: parseObservation(raw.observation),
    runbook: readString(raw.runbook),
  };
}

export function parseSubjects(raw: unknown): ParsedSubjects {
  if (!Array.isArray(raw)) return { subjects: [], unreadable: 0 };
  const subjects: Subject[] = [];
  let unreadable = 0;
  for (const entry of raw) {
    const subject = parseSubject(entry);
    if (subject === null) {
      unreadable += 1;
      continue;
    }
    subjects.push(subject);
  }
  return { subjects, unreadable };
}

// --- the words on screen ---------------------------------------------------

/** The fleet's rank, reused rather than re-derived. */
export function healthRank(health: string): number {
  const index = (HEALTH_WORDS as readonly string[]).indexOf(health);
  return index === -1 ? HEALTH_WORDS.length : index;
}

/** A disagreement is a pair whose two sides answer the same question differently. */
export function isDisagreement(subject: Subject): boolean {
  return subject.comparisons.some((comparison) => comparison.verdict === 'differs');
}

export function hasUnknownPair(subject: Subject): boolean {
  return subject.comparisons.some((comparison) => comparison.verdict === 'unknown');
}

/**
 * The reasons worth printing beside the health word.
 *
 * A `declared-vs-observed` reason repeats a differing pair in words, and the
 * pair is drawn with its two values — so the word would say the same thing
 * twice. The reason is dropped only when the row really does show that pair.
 */
export function visibleReasons(subject: Subject): Reason[] {
  const differing = subject.comparisons.filter((comparison) => comparison.verdict === 'differs');
  return subject.reasons.filter((reason) => {
    if (reason.category !== 'declared-vs-observed') return true;
    return !differing.some((comparison) => reason.detail.startsWith(`${comparison.field}:`));
  });
}

// --- measurements ----------------------------------------------------------

const BYTE_UNITS = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];

/** Bytes, in binary units — the same arithmetic the fleet's own sizes use. */
export function formatBytes(value: number | null): string | null {
  if (value === null || !Number.isFinite(value)) return null;
  if (value < 0) return null;
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < BYTE_UNITS.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const digits = unit === 0 ? 0 : size >= 100 ? 0 : size >= 10 ? 1 : 2;
  return `${size.toFixed(digits)} ${BYTE_UNITS[unit]}`;
}

/** An age, in the API's own register ("35h", "2d"); a number if it has to be. */
export function formatAge(age: string | null, ageSeconds: number | null): string {
  if (age) return age;
  if (ageSeconds === null || !Number.isFinite(ageSeconds)) return '—';
  if (ageSeconds < 60) return `${Math.round(ageSeconds)}s`;
  if (ageSeconds < 3600) return `${Math.round(ageSeconds / 60)}m`;
  if (ageSeconds < 86400) return `${Math.round(ageSeconds / 3600)}h`;
  return `${Math.round(ageSeconds / 86400)}d`;
}
