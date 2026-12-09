import type { FleetPayload } from '../types';
import { countHealthWords, type Subject } from '../subjects';
import { ageText, sinceText } from '../format';
import { HealthWord } from './HealthWord';
import { GlanceBand } from './GlanceBand';
import { subjectHash, targetHash } from '../router';
import {
  emptyPayloadSentence,
  PURPOSE_NOT_DECLARED,
  REASON_FALLBACK,
  REASON_PHRASES,
  VOCABULARY_SHORT,
} from '../content/vocabulary';

// The overview: what exists, what is wrong, and what the words mean.
//
// Everything below the band is a filter over the payload the app already fetched.
// No value is derived, no threshold is computed and no second judgement is made:
// an error is a state the fleet has already judged — a subject contradicted or
// silent, a route probe that failed, a heartbeat that failed, a scheduled job
// left overdue. `degraded` is not an error; it is pending work, and it is counted
// as such.
//
// Below the band there is no unit, no image, no port, no commit and no threshold.
// Where the payload's own reason names one, the overview names the category
// instead and sends the reader to the page that carries the detail in full.

interface Attention {
  key: string;
  /** The health word of a subject; null for the rows the payload judges outside one. */
  health: string | null;
  /** The payload's own state, for the rows that carry no health word. */
  state: string;
  name: string;
  reason: string;
  age: string;
  href: string;
}

const GROUPS: { kind: 'app' | 'stack' | 'instrument'; label: string }[] = [
  { kind: 'app', label: 'Apps' },
  { kind: 'stack', label: 'Stacks' },
  { kind: 'instrument', label: 'Instruments' },
];

function reasonPhrase(subject: Subject): string {
  const category = subject.reasons[0]?.category ?? '';
  return REASON_PHRASES[category] ?? REASON_FALLBACK;
}

function observationAge(subject: Subject): string {
  const age = ageText(subject.observation?.age, subject.observation?.ageSeconds);
  return age === '—' ? 'no observation' : `observed ${age} ago`;
}

/** The errors, in the fleet's own order: the payload's subjects, then the probes. */
function attentionList(payload: FleetPayload, now: number): Attention[] {
  const rows: Attention[] = [];

  for (const subject of payload.subjects) {
    if (subject.health !== 'contradicted' && subject.health !== 'silent') continue;
    rows.push({
      key: `subject:${subject.kind}:${subject.name}`,
      health: subject.health,
      state: subject.health,
      name: subject.name,
      reason: reasonPhrase(subject),
      age: observationAge(subject),
      href: subjectHash(subject.kind, subject.name),
    });
  }

  for (const probe of payload.statuses.routes ?? []) {
    if (probe.success !== false) continue;
    rows.push({
      key: `route:${probe.target}:${probe.name}`,
      health: null,
      state: probe.state,
      name: probe.name,
      reason: 'the route probe did not succeed',
      age: ageText(probe.age, probe.age_seconds),
      href: targetHash(probe.target),
    });
  }

  for (const push of payload.statuses.pushes ?? []) {
    if (push.state !== 'failed') continue;
    rows.push({
      key: `push:${push.target}:${push.name}`,
      health: null,
      state: push.state,
      name: push.name,
      reason: 'the heartbeat did not succeed',
      age: ageText(push.age, push.age_seconds),
      href: targetHash(push.target),
    });
  }

  const overdue = payload.feed?.overdue ?? 0;
  if (overdue > 0) {
    const refreshed = payload.feed?.coverage?.last_refresh ?? null;
    rows.push({
      key: 'schedule',
      health: null,
      state: 'overdue',
      name: 'Scheduled jobs',
      reason: `${overdue} job${overdue === 1 ? '' : 's'} did not run on time`,
      age: refreshed ? `feed ${sinceText(refreshed, now)} old` : 'no feed refresh recorded',
      href: '#/activity',
    });
  }

  return rows;
}

function AttentionRow({ row }: { row: Attention }) {
  return (
    <li className="ov-row">
      <span className="ov-row-state">
        {row.health !== null ? <HealthWord health={row.health} /> : <span className="ov-row-plain">{row.state}</span>}
      </span>
      <a className="ov-row-name" href={row.href}>
        {row.name} →
      </a>
      <span className="ov-row-reason">{row.reason}</span>
      <span className="ov-row-age">{row.age}</span>
    </li>
  );
}

function GroupLine({ subject }: { subject: Subject }) {
  // An instrument has no observer anywhere in the fleet, so it never earns a
  // health word; the reader is told that rather than shown a word it cannot hold.
  const health = subject.kind === 'instrument' ? null : subject.health;
  return (
    <li className="ov-line">
      <span className="ov-line-top">
        <a className="ov-line-name" href={subjectHash(subject.kind, subject.name)}>
          {subject.name}
        </a>
        <HealthWord health={health} />
      </span>
      <span className="ov-line-purpose">{subject.purpose ?? PURPOSE_NOT_DECLARED}</span>
      <span className="ov-line-place">{subject.target ?? 'this Mac'}</span>
    </li>
  );
}

export function Overview({
  payload,
  now,
  onFilterHealth,
}: {
  payload: FleetPayload;
  now: number;
  onFilterHealth: (health: string) => void;
}) {
  const rows = attentionList(payload, now);
  const counts = countHealthWords(payload.subjects);
  const degraded = counts.byHealth.degraded;
  const empty = emptyPayloadSentence(payload);

  return (
    <div className="view">
      <GlanceBand payload={payload} onFilterHealth={onFilterHealth} />

      <div className="ov">
        <section className="ov-attention">
          <div className="ov-head">
            <span className="label">Needs attention</span>
            {rows.length > 0 && <span className="ov-count">{rows.length} to look at</span>}
          </div>

          {rows.length === 0 ? (
            <p className="ov-clear">No errors.</p>
          ) : (
            <ul className="ov-rows">
              {rows.map((row) => (
                <AttentionRow key={row.key} row={row} />
              ))}
            </ul>
          )}

          {degraded > 0 && (
            <p className="ov-clear">
              {degraded} degraded — pending work, not failures.{' '}
              <a href="#/subjects">Subjects</a>
            </p>
          )}
        </section>

        {empty ? (
          <p className="ov-empty">{empty}</p>
        ) : (
          <div className="ov-groups">
            {GROUPS.map((group) => {
              const members = payload.subjects.filter((subject) => subject.kind === group.kind);
              if (members.length === 0) return null;
              return (
                <section className="ov-group" key={group.kind}>
                  <h3 className="label">{group.label}</h3>
                  <ul className="ov-lines">
                    {members.map((subject) => (
                      <GroupLine key={subject.name} subject={subject} />
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
        )}

        <p className="ov-vocab">
          <span className="label">Vocabulary</span> {VOCABULARY_SHORT} ·{' '}
          <a href="#/help">How to read this</a>
        </p>
      </div>
    </div>
  );
}
