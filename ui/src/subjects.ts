// A subject row, as the fleet's projection draws it.
//
// `console_data.subjects()` is the only source of these rows. It already holds the
// fleet's own order — `contradicted > silent > degraded > ok`, then kind, then name —
// and it already draws every declared subject, including the ones nobody observed
// and the dormant stack whose container is stopped. This file reads that payload and
// never re-derives a subject, a health word, a verdict or an order.
//
// Three absences are kept apart:
//
//   - empty — the declaration holds nothing for this subject. `null` here is a fact
//     about the declaration, not a failed collection.
//   - unobserved — nobody looked. It reads "not observed", never "0".
//   - not measured — nothing can look. An instrument has no observer anywhere in the
//     fleet, so its `health` is `null`. The four health words are all verdicts, and an
//     instrument cannot earn one; `ok` would be a lie in the other direction. It reads
//     "not measured", and that is not a fault.
//
// Nothing is asserted that was not read: a side that was never observed is `unknown`,
// which is not `differs`.

export const SUBJECT_KINDS = ['target', 'stack', 'app', 'instrument'] as const;
export type SubjectKind = (typeof SUBJECT_KINDS)[number];

/** The article a kind takes — "a stack", "an app", "an instrument". */
export function kindArticle(kind: SubjectKind): string {
  return kind === 'app' || kind === 'instrument' ? 'an' : 'a';
}

export const HEALTH_WORDS = ['contradicted', 'silent', 'degraded', 'ok'] as const;
export type Health = (typeof HEALTH_WORDS)[number];

export function isHealthWord(value: string | null): value is Health {
  return value !== null && (HEALTH_WORDS as readonly string[]).includes(value);
}

export const NOT_MEASURED = 'not measured';

export const VERDICTS = ['match', 'differs', 'unknown'] as const;
export type Verdict = (typeof VERDICTS)[number];

export interface Reason {
  // `null` when the reason names no state — the projection's note that nothing
  // observes an instrument has none to give.
  state: string | null;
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

export interface SubjectCapture {
  shape: 'subject';
  declared: number;
  rendered: boolean | null;
  scopeRead: boolean;
  lastSuccess: string | null;
  ageSeconds: number | null;
  age: string | null;
}

export interface CaptureRun {
  lastAttempt: string | null;
  lastPass: string | null;
  lastResult: string | null;
}

// A target's capture is the fleet's own record of the target's data — a different
// thing under the same word than a subject's declared captures.
export interface TargetCapture {
  shape: 'target';
  state: string | null;
  lastSuccess: string | null;
  ageSeconds: number | null;
  age: string | null;
  limitHours: number | null;
  scheduledState: string | null;
  scheduledLastPass: string | null;
  scheduledAgeSeconds: number | null;
  scheduledAge: string | null;
  heartbeatHours: number | null;
  result: string | null;
  error: string | null;
  bytesAdded: number | null;
  scheduled: CaptureRun | null;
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
  // `null` when the subject runs on no declared target — an instrument on the
  // workstation, which has no node to select and no runs-on edge to draw.
  target: string | null;
  runsOn: string | null;
  purpose: string | null;
  source: string | null;
  // `null` when nothing observes the subject — an instrument, which has no observer
  // anywhere in the fleet. Never defaulted to a health word.
  health: string | null;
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
  // Rows the payload carried that this reader could not make sense of. They are
  // counted, never dropped silently.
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

function readHealth(value: unknown): string | null {
  // An explicit `null` is the projection saying nothing observes this subject (an
  // instrument). An absent or malformed word is not that claim: it is a word this
  // reader could not read, and it stays visible as `unknown`.
  if (value === null) return null;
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
      state: readString(entry.state),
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

function parseRun(raw: unknown): CaptureRun | null {
  if (!isRecord(raw)) return null;
  return {
    lastAttempt: readString(raw.last_attempt),
    lastPass: readString(raw.last_pass),
    lastResult: readString(raw.last_result),
  };
}

function parseCapture(raw: unknown): Capture | null {
  if (!isRecord(raw)) return null;
  // The two shapes share a word and not a meaning: a subject's capture counts what
  // it declares, a target's capture is the fleet's own record.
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
    scheduledState: readString(raw.scheduled_state),
    scheduledLastPass: readString(raw.scheduled_last_pass),
    scheduledAgeSeconds: readNumber(raw.scheduled_age_seconds),
    scheduledAge: readString(raw.scheduled_age),
    heartbeatHours: readNumber(raw.heartbeat_hours),
    result: readString(raw.result),
    error: readString(raw.error),
    bytesAdded: readNumber(raw.bytes_added),
    scheduled: parseRun(raw.scheduled),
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
  // A row without a kind or a name is not a subject this reader can draw. It is
  // counted, not invented and not dropped in silence.
  if (kind === null || name === null || name === '') return null;
  return {
    kind,
    name,
    target: readString(raw.target),
    runsOn: readString(raw.runs_on),
    purpose: readString(raw.purpose),
    source: readString(raw.source),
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

/**
 * Whether anything was actually collected for this subject. The projection emits an
 * `observation` object even for a row it never observed, so the object being there is
 * not the answer — `collected_at` is.
 */
export function isObserved(subject: Subject): boolean {
  return subject.observation !== null && subject.observation.collectedAt !== null;
}

/** A disagreement is a pair whose two sides answer the same question differently. */
export function isDisagreement(subject: Subject): boolean {
  return subject.comparisons.some((comparison) => comparison.verdict === 'differs');
}

export interface HealthCounts {
  byHealth: Record<Health, number>;
  notMeasured: number;
  other: { word: string; count: number }[];
  total: number;
}

/**
 * The fleet's judged health words, counted. This is arithmetic over values the
 * projection already judged — the ledger's subtitle and the glance band must state
 * the same facts, so both read this one function.
 *
 * A word outside the four is counted as itself. It is never folded into `ok` or
 * `not measured`; a reader must be able to see that the payload carried something
 * this interface does not know.
 */
export function countHealthWords(subjects: Subject[]): HealthCounts {
  const byHealth: Record<Health, number> = { contradicted: 0, silent: 0, degraded: 0, ok: 0 };
  let notMeasured = 0;
  const other = new Map<string, number>();

  for (const subject of subjects) {
    if (subject.health === null) {
      notMeasured += 1;
    } else if (isHealthWord(subject.health)) {
      byHealth[subject.health] += 1;
    } else {
      other.set(subject.health, (other.get(subject.health) ?? 0) + 1);
    }
  }

  return {
    byHealth,
    notMeasured,
    other: [...other.entries()].map(([word, count]) => ({ word, count })),
    total: subjects.length,
  };
}

/**
 * The reasons worth printing beside the health word. A `declared-vs-observed` reason
 * repeats a differing pair in words, and the pair would say the same thing twice.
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
