import type { ReactNode } from 'react';
import type { FleetNode, FleetPayload } from '../types';
import {
  countHealthWords,
  formatBytes,
  isDisagreement,
  isObserved,
  kindArticle,
  NOT_MEASURED,
  type Subject,
  type SubjectKind,
} from '../subjects';
import { ageText, utcStamp } from '../format';
import { READ_ONLY } from '../content/vocabulary';
import { HealthWord } from './HealthWord';
import { FilterChip } from './FilterChip';
import { GlanceBand } from './GlanceBand';
import { subjectHash } from '../router';

export type KindFilter = SubjectKind | 'all';
/** A health word, the absent case (`none`), or a word this payload carried unread. */
export type HealthFilter = 'all' | 'none' | string;

const KINDS: KindFilter[] = ['all', 'target', 'app', 'stack', 'instrument'];
const HEALTHS = ['contradicted', 'silent', 'degraded', 'ok'] as const;

function Filters({
  payload,
  kind,
  onKind,
  health,
  onHealth,
  query,
  onQuery,
}: {
  payload: FleetPayload;
  kind: KindFilter;
  onKind: (kind: KindFilter) => void;
  health: HealthFilter;
  onHealth: (health: HealthFilter) => void;
  query: string;
  onQuery: (query: string) => void;
}) {
  const byKind: Record<string, number> = {};
  for (const subject of payload.subjects) {
    byKind[subject.kind] = (byKind[subject.kind] ?? 0) + 1;
  }
  const healthCounts = countHealthWords(payload.subjects);

  return (
    <div className="filters">
      <div className="filter-group">
        <span className="label">Kind</span>
        {KINDS.map((value) => (
          <FilterChip
            key={value}
            active={kind === value}
            onClick={() => onKind(value)}
            label={value === 'all' ? 'all' : value}
            count={value === 'all' ? payload.subjects.length : (byKind[value] ?? 0)}
          />
        ))}
      </div>
      <div className="filter-group">
        <span className="label">State</span>
        {HEALTHS.map((value) => (
          <FilterChip
            key={value}
            active={health === value}
            onClick={() => onHealth(value)}
            label={<HealthWord health={value} />}
            count={healthCounts.byHealth[value]}
          />
        ))}
        <FilterChip
          active={health === 'none'}
          onClick={() => onHealth('none')}
          label={<HealthWord health={null} />}
          count={healthCounts.notMeasured}
        />
      </div>
      <label className="search">
        <span className="slash">/</span>
        <input
          id="q"
          type="search"
          value={query}
          placeholder="filter by name"
          aria-label="Filter by name"
          onChange={(event) => onQuery(event.target.value)}
        />
      </label>
    </div>
  );
}

function SubjectCell({ subject, node }: { subject: Subject; node: FleetNode | undefined }) {
  const pieces: ReactNode[] = [];
  if (subject.kind === 'target') {
    pieces.push(node ? node.risk : 'risk not in this payload');
  } else if (subject.target) {
    pieces.push(subject.target);
  }
  if (subject.runsOn) pieces.push(subject.runsOn);
  if (isObserved(subject)) {
    pieces.push(`observed ${ageText(subject.observation?.age, subject.observation?.ageSeconds)} ago`);
  } else if (subject.health === null) {
    pieces.push('nothing observes it');
  } else {
    pieces.push('not observed');
  }

  const badges: ReactNode[] = [];
  if (subject.lifecycle?.dormant) badges.push('dormant');
  if (subject.kind === 'target' && node?.risk === 'customer') badges.push('customer');
  if (subject.comparisons.some((comparison) => comparison.verdict === 'differs' && comparison.field.toLowerCase().includes('image'))) {
    badges.push('image tag differs');
  }

  return (
    <div className="subj" data-disagreement={isDisagreement(subject) ? 'yes' : undefined}>
      <a className="subj-name" href={subjectHash(subject.kind, subject.name)} title={subject.name}>
        {subject.name}
      </a>
      <span className="subj-meta">
        {pieces.map((piece, index) => (
          <span key={index}>
            {index > 0 && <span className="dot">·</span>}
            {piece}
          </span>
        ))}
      </span>
      {badges.length > 0 && (
        <span className="subj-meta badges">
          {badges.map((badge) => (
            <span
              key={String(badge)}
              className={
                badge === 'customer' ? 'pill pill-paper' : badge === 'image tag differs' ? 'pill pill-amber' : 'pill pill-quiet'
              }
            >
              {badge}
            </span>
          ))}
        </span>
      )}
    </div>
  );
}

function StateCell({ subject }: { subject: Subject }) {
  const reasons = subject.reasons;
  const first = reasons[0];
  const rest = reasons.length - 1;
  return (
    <div className="statecell">
      <HealthWord health={subject.health} />
      {first && (
        <span
          className={`state-reason${rest > 0 ? ' more' : ''}`}
          title={reasons.map((reason) => reason.detail).join('\n')}
        >
          {first.detail}
          {rest > 0 && `  +${rest} more`}
        </span>
      )}
    </div>
  );
}

function CaptureValue({ subject }: { subject: Subject }) {
  const capture = subject.capture;
  if (capture === null) {
    return (
      <span className="cellvalue">
        <i className="na">{subject.health === null ? NOT_MEASURED : 'not observed'}</i>
      </span>
    );
  }
  if (capture.shape === 'target') {
    const target = capture;
    const state = target.state ?? 'unrecorded';
    const stateClass = state === 'ok' ? 'cap-ok' : state === 'silent' ? 'cap-silent' : 'cap-other';
    return (
      <span className="cellvalue">
        <b className={stateClass}>{state}</b>
        <span className="sub2">{target.lastSuccess ? utcStamp(target.lastSuccess) : 'never captured'}</span>
      </span>
    );
  }
  if (capture.declared === 0) {
    return (
      <span className="cellvalue">
        <i className="na">nothing declared</i>
        <span className="sub2">{capture.lastSuccess ? utcStamp(capture.lastSuccess) : 'never captured'}</span>
      </span>
    );
  }
  if (!capture.scopeRead) {
    return (
      <span className="cellvalue">
        <b className="cap-silent">scope not read</b>
        <span className="sub2">{capture.declared} declared</span>
      </span>
    );
  }
  return (
    <span className="cellvalue">
      <b>{capture.declared}</b> declared ·{' '}
      {capture.rendered ? 'rendered' : <span className="cap-contra">not rendered</span>}
      <span className="sub2">{capture.lastSuccess ? utcStamp(capture.lastSuccess) : 'never captured'}</span>
    </span>
  );
}

function CostValue({ subject }: { subject: Subject }) {
  const cost = subject.cost;
  if (cost === null) {
    return (
      <span
        className="cellvalue"
        title={`Only a stack's disk is measured; ${kindArticle(subject.kind)} ${subject.kind} has no cost of this kind.`}
      >
        <i className="na">no cost</i>
      </span>
    );
  }
  const memory =
    subject.memoryBytes === null ? (
      <i className="na">memory not observed</i>
    ) : (
      <>
        {formatBytes(subject.memoryBytes)} mem · point sample
      </>
    );

  if (!cost.complete) {
    const parts: [string, number | null][] = [
      ['bind', cost.bindBytes],
      ['image', cost.imageBytes],
      ['layer', cost.layerBytes],
    ];
    return (
      <span className="cellvalue">
        <b className="cap-silent">incomplete</b> disk — no total
        <span className="sub2">
          {parts.map(([label, bytes], index) => (
            <span key={label}>
              {index > 0 && ' · '}
              {label} {bytes === null ? <i className="na">not measured</i> : formatBytes(bytes)}
            </span>
          ))}
        </span>
      </span>
    );
  }

  return (
    <span className="cellvalue">
      <b>{formatBytes(cost.totalBytes)}</b> disk
      <span className="sub2">{memory}</span>
    </span>
  );
}

function Row({ subject, node }: { subject: Subject; node: FleetNode | undefined }) {
  return (
    <tr data-h={subject.health ?? 'none'}>
      <td>
        <span className="kind">{subject.kind}</span>
      </td>
      <td>
        <SubjectCell subject={subject} node={node} />
      </td>
      <td>
        <StateCell subject={subject} />
      </td>
      <td>
        <CaptureValue subject={subject} />
      </td>
      <td className="costcol">
        <CostValue subject={subject} />
      </td>
    </tr>
  );
}

export function Ledger({
  payload,
  kind,
  onKind,
  health,
  onHealth,
  query,
  onQuery,
}: {
  payload: FleetPayload;
  kind: KindFilter;
  onKind: (kind: KindFilter) => void;
  health: HealthFilter;
  onHealth: (health: HealthFilter) => void;
  query: string;
  onQuery: (query: string) => void;
}) {
  const nodes = new Map(payload.nodes.map((node) => [node.target, node]));
  const needle = query.trim().toLowerCase();
  // Filters narrow the fleet's own order; they never sort it. The server ranks the
  // rows (contradicted first, then silent, degraded, ok, then kind and name), and a
  // reader who filters still sees that rank.
  const visible = payload.subjects.filter((subject) => {
    if (kind !== 'all' && subject.kind !== kind) return false;
    if (health === 'none') {
      if (subject.health !== null) return false;
    } else if (health !== 'all' && subject.health !== health) {
      return false;
    }
    if (needle && !subject.name.toLowerCase().includes(needle)) return false;
    return true;
  });
  const healthCounts = countHealthWords(payload.subjects);
  // The same facts the glance band states, in the same order. A single
  // "disagreeing" count would read as if it spoke for every wrong state, which is
  // exactly the contradiction the band was built to avoid.
  const healthLine = [
    `${healthCounts.total} declared`,
    `${healthCounts.byHealth.contradicted} contradicted`,
    `${healthCounts.byHealth.silent} silent`,
    `${healthCounts.byHealth.degraded} degraded`,
    `${healthCounts.byHealth.ok} ok`,
    `${healthCounts.notMeasured} not measured`,
    ...healthCounts.other.map((entry) => `${entry.count} ${entry.word}`),
  ].join(' · ');

  return (
    <>
      <Filters
        payload={payload}
        kind={kind}
        onKind={onKind}
        health={health}
        onHealth={onHealth}
        query={query}
        onQuery={onQuery}
      />
      <div className="ledger-head">
        <span className="label">Subjects</span>
        <span className="ledger-count">{healthLine} · ordered by the fleet’s own rank</span>
      </div>
      <div className="ledger-wrap">
        <table className="ledger">
          <thead>
            <tr>
              <th>Kind</th>
              <th>Subject</th>
              <th>State</th>
              <th>Capture</th>
              <th className="costcol">Cost</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((subject) => (
              <Row key={`${subject.kind}:${subject.name}`} subject={subject} node={nodes.get(subject.name)} />
            ))}
            {visible.length === 0 && (
              <tr>
                <td colSpan={5}>
                  <div className="ledger-empty">
                    No subject matches this filter — {payload.subjects.length} declared.
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="foot">
        <b>Read-only.</b> {READ_ONLY} <a href="#/help">How to read this</a>
      </p>
    </>
  );
}

/** The whole landing screen: the four answers, then the ledger narrowed by one shared filter. */
export function Landing({
  payload,
  kind,
  onKind,
  health,
  onHealth,
  onGlanceHealth,
  query,
  onQuery,
}: {
  payload: FleetPayload;
  kind: KindFilter;
  onKind: (kind: KindFilter) => void;
  health: HealthFilter;
  onHealth: (health: HealthFilter) => void;
  onGlanceHealth: (health: string) => void;
  query: string;
  onQuery: (query: string) => void;
}) {
  return (
    <div className="view">
      <GlanceBand payload={payload} onFilterHealth={onGlanceHealth} />
      <Ledger
        payload={payload}
        kind={kind}
        onKind={onKind}
        health={health}
        onHealth={onHealth}
        query={query}
        onQuery={onQuery}
      />
    </div>
  );
}
