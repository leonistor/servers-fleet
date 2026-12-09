import type { ReactNode } from 'react';
import type { FleetNode, FleetPayload } from '../types';
import {
  formatBytes,
  isObserved,
  kindArticle,
  NOT_MEASURED,
  type Comparison,
  type Subject,
} from '../subjects';
import { ageText, utcStamp } from '../format';
import { HealthWord } from './HealthWord';
import { subjectHash, targetHash } from '../router';

// One subject, in full. The ledger is the index; this is the answer — every pair
// with both sides and its verdict, the lifecycle and where that state came from, the
// capture record, the cost parts, the memory figure as the point sample it is, the
// reasons, and the runbook path the subject owns.
//
// It reads and offers nothing: there is no control here that changes the subject.

function Section({ title, aside, children }: { title: string; aside?: string; children: ReactNode }) {
  return (
    <section className="section">
      <div className="section-head">
        <h3>{title}</h3>
        {aside && <span className="asof">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

function Pairs({ comparisons, kind }: { comparisons: Comparison[]; kind: Subject['kind'] }) {
  if (comparisons.length === 0) {
    return (
      <p className="note muted">
        {kind === 'target'
          ? 'A target’s pairs are not in this payload — the projection carries a target’s judgement as reasons instead.'
          : 'Nothing declared beside something observed.'}
      </p>
    );
  }
  return (
    <>
      <table className="pairs">
        <thead>
          <tr>
            <th>field</th>
            <th>verdict</th>
            <th>declared</th>
            <th>observed</th>
          </tr>
        </thead>
        <tbody>
          {comparisons.map((comparison) => {
            const differs = comparison.verdict === 'differs';
            const unknown = comparison.verdict === 'unknown';
            return (
              <tr key={comparison.field} data-verdict={comparison.verdict}>
                <td className="pair-field">{comparison.field}</td>
                <td className={`pair-verdict ${differs ? 'v-differs' : unknown ? 'v-unknown' : ''}`}>
                  {comparison.verdict}
                </td>
                <td className={`pair-value${comparison.declared === null ? ' na' : ''}`}>
                  {comparison.declared ?? 'nothing declared'}
                </td>
                <td
                  className={`pair-value observed${differs ? ' differs' : unknown ? ' unknown' : ''}${
                    comparison.observed === null ? ' na' : ''
                  }`}
                >
                  {comparison.observed ?? 'not observed'}
                  {comparison.source && <span className="pair-source">source: {comparison.source}</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="pairs-note">
        A pair marked <span className="v-unknown">unknown</span> was never looked at; one marked{' '}
        <span className="v-differs">differs</span> was looked at and did not agree.
      </p>
    </>
  );
}

function Lifecycle({ subject }: { subject: Subject }) {
  const lifecycle = subject.lifecycle;
  if (lifecycle === null) {
    return (
      <p className="note muted">
        {subject.kind === 'target'
          ? 'A target has no lifecycle state — that is a fact about the kind, not a collection that failed.'
          : `No lifecycle state — ${kindArticle(subject.kind)} ${subject.kind} declares none.`}
      </p>
    );
  }
  return (
    <dl className="kv">
      <dt>declared</dt>
      <dd>{lifecycle.declared ?? '—'}</dd>
      <dt>observed</dt>
      <dd>{lifecycle.observed ?? 'not observed'}</dd>
      <dt>dormant</dt>
      <dd>{lifecycle.dormant ? 'yes — by its marker' : 'no'}</dd>
      <dt>source</dt>
      <dd className="break">{lifecycle.source ?? '—'}</dd>
    </dl>
  );
}

function Capture({ subject }: { subject: Subject }) {
  const capture = subject.capture;
  if (capture === null) {
    return (
      <p className={`note ${subject.health === null ? 'muted' : ''}`}>
        {subject.health === null
          ? `${NOT_MEASURED} — nothing observes an instrument, so there is no capture to declare.`
          : 'not observed'}
      </p>
    );
  }
  if (capture.shape === 'target') {
    return (
      <dl className="kv">
        <dt>state</dt>
        <dd className={capture.state === 'ok' ? 'cap-ok' : 'cap-silent'}>{capture.state ?? 'unrecorded'}</dd>
        <dt>last success</dt>
        <dd>{capture.lastSuccess ? utcStamp(capture.lastSuccess) : 'never captured'}</dd>
        <dt>limit</dt>
        <dd>{capture.limitHours === null ? '—' : `${capture.limitHours}h`}</dd>
      </dl>
    );
  }
  return (
    <dl className="kv">
      <dt>declared</dt>
      <dd>{capture.declared === 0 ? 'nothing declared' : capture.declared}</dd>
      <dt>rendered</dt>
      <dd>
        {!capture.scopeRead ? (
          <span className="cap-silent">scope not read</span>
        ) : capture.rendered === true ? (
          'rendered'
        ) : (
          <span className="cap-contra">not rendered</span>
        )}
      </dd>
      <dt>last success</dt>
      <dd>{capture.lastSuccess ? utcStamp(capture.lastSuccess) : 'never captured'}</dd>
    </dl>
  );
}

function Cost({ subject }: { subject: Subject }) {
  const cost = subject.cost;
  if (cost === null) {
    return (
      <p className="note muted">
        Not measured — only a stack’s disk is measured; {kindArticle(subject.kind)} {subject.kind} has no cost of this
        kind, and that is a fact about the kind, not a measurement that failed.
      </p>
    );
  }
  const parts: [string, number | null][] = [
    ['bind', cost.bindBytes],
    ['image', cost.imageBytes],
    ['layer', cost.layerBytes],
  ];
  return (
    <>
      <dl className="kv">
        <dt>disk</dt>
        <dd>{cost.complete ? formatBytes(cost.totalBytes) : <span className="cap-silent">incomplete — no total</span>}</dd>
        {parts.map(([label, bytes]) => (
          <span key={label} className="contents">
            <dt>{label}</dt>
            <dd>{bytes === null ? <span className="cap-silent">not measured</span> : formatBytes(bytes)}</dd>
          </span>
        ))}
        <dt>memory</dt>
        <dd>
          {subject.memoryBytes === null ? (
            <span className="cap-silent">not observed</span>
          ) : (
            <>
              {formatBytes(subject.memoryBytes)} <span className="muted">· point sample</span>
            </>
          )}
        </dd>
      </dl>
      {cost.note && <p className="pairs-note">{cost.note}</p>}
    </>
  );
}

function Reasons({ subject }: { subject: Subject }) {
  if (subject.reasons.length === 0) {
    return <p className="note muted">No reason recorded — the fleet’s reasons hold nothing for this subject.</p>;
  }
  return (
    <table className="pairs reasons">
      <tbody>
        {subject.reasons.map((reason) => (
          <tr key={`${reason.category}:${reason.detail}`}>
            <td className="pair-field">{reason.category}</td>
            <td className={`pair-verdict ${reason.state ? 'v-differs' : 'v-unknown'}`}>{reason.state ?? 'none'}</td>
            <td className="pair-value reason-detail" colSpan={2}>
              {reason.detail}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function HostCard({ subject, host, node }: { subject: Subject; host: Subject; node: FleetNode | undefined }) {
  return (
    <div className="host-card">
      <div className="host-card-head">
        <HealthWord health={host.health} />
      </div>
      <h3>
        <a href={targetHash(host.name)}>{host.name}</a>
      </h3>
      {node?.role && <p className="host-role">{node.role}</p>}
      <div className="host-line">
        <span>risk</span>
        <b>{node?.risk ?? '—'}</b>
      </div>
      <div className="host-line">
        <span>snapshot</span>
        <b>{node?.observation.age ?? '—'} old</b>
      </div>
      <div className="host-line">
        <span>capture</span>
        <b>{host.capture?.shape === 'target' ? (host.capture.state ?? 'unrecorded') : '—'}</b>
      </div>
      <a className="host-open" href={targetHash(host.name)}>
        open in the targets view →
      </a>
      {subject.kind === 'target' && <p className="host-role">This is the machine’s own page.</p>}
    </div>
  );
}

export function SubjectPage({ payload, kind, name }: { payload: FleetPayload; kind: string; name: string }) {
  const subject = payload.subjects.find((candidate) => candidate.kind === kind && candidate.name === name) ?? null;

  if (!subject) {
    return (
      <div className="view">
        <div className="empty">
          <div className="empty-card">
            <h2>No subject at this address</h2>
            <p className="note" style={{ margin: 0 }}>
              <span className="mono">
                {kind}/{name}
              </span>{' '}
              is not in this payload’s subject rows. It may have been retired, or the link may be from another fleet.{' '}
              <a href="#/">Back to Subjects</a>.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const host = subject.target
    ? payload.subjects.find((candidate) => candidate.kind === 'target' && candidate.name === subject.target) ?? null
    : null;
  const node = subject.target ? payload.nodes.find((candidate) => candidate.target === subject.target) ?? null : null;
  const onHost = subject.target
    ? payload.subjects.filter(
        (candidate) =>
          candidate.target === subject.target &&
          candidate.kind !== 'target' &&
          !(candidate.kind === subject.kind && candidate.name === subject.name),
      )
    : [];
  const customer = node?.risk === 'customer';
  const snapshot = isObserved(subject)
    ? subject.observation?.collectedAt
      ? `snapshot ${utcStamp(subject.observation.collectedAt)}`
      : 'snapshot time not given'
    : 'nothing observed';

  return (
    <div className="view subject-page">
      <div className="viewhead">
        <div style={{ minWidth: 0 }}>
          <div className="crumbs">
            <a href="#/">Subjects</a>
            <span className="sep">/</span>
            <span>{subject.kind}</span>
            <span className="sep">/</span>
            <span className="here">{subject.name}</span>
          </div>
          <div className="dhead">
            <h2>{subject.name}</h2>
            <span className="kind">{subject.kind}</span>
            <div className="dhead-right">
              {subject.target && subject.kind !== 'target' && (
                <div className="dhead-runs">
                  runs on <a href={targetHash(subject.target)}>{subject.target}</a>
                </div>
              )}
              {subject.target && subject.kind === 'target' && (
                <div className="dhead-runs">{node?.role || 'declared target'}</div>
              )}
              <HealthWord health={subject.health} />
            </div>
          </div>
          <p className="subject-observed">
            {isObserved(subject)
              ? `observed ${ageText(subject.observation?.age, subject.observation?.ageSeconds)} before this payload was generated`
              : subject.health === null
                ? 'nothing observes it — not measured'
                : 'not observed'}
          </p>
        </div>
      </div>

      <div className="detail">
        <div className="detail-main">
          {customer && (
            <p className="approval-line">
              Changes here need your approval <b>in words</b> — silence is not approval.
            </p>
          )}

          {subject.comparisons.some((comparison) => comparison.verdict === 'differs') && (
            <div className="callout">
              <strong>disagreement</strong>
              <span>
                {subject.comparisons
                  .filter((comparison) => comparison.verdict === 'differs')
                  .map((comparison) => `${comparison.field}: declared ${comparison.declared ?? '—'}, observed ${comparison.observed ?? '—'}`)
                  .join('; ')}
                . A contradiction outranks a healthy capture, and this row is why the page exists.
              </span>
            </div>
          )}

          {subject.health === null && (
            <div className="callout muted-callout">
              <strong>not measured</strong>
              <span>
                Nothing observes an instrument: it has no snapshot, unit or capture. It carries no health word because it
                cannot earn one — that is not the same as healthy, and it is not the same as empty.
              </span>
            </div>
          )}

          <Section title="Declared beside observed" aside={snapshot}>
            <Pairs comparisons={subject.comparisons} kind={subject.kind} />
          </Section>

          <Section title="Lifecycle">
            <Lifecycle subject={subject} />
          </Section>

          <Section title="Capture">
            <Capture subject={subject} />
          </Section>

          <Section title="Cost">
            <Cost subject={subject} />
          </Section>

          <Section title={`Why it reads ${subject.health ?? 'not measured'}`}>
            <Reasons subject={subject} />
          </Section>

          <Section title="Runbook">
            {subject.runbook ? (
              <p className="mono runbook-path">{subject.runbook}</p>
            ) : (
              <p className="note muted">No runbook path.</p>
            )}
          </Section>
        </div>

        <aside className="detail-aside">
          {host && subject.kind !== 'target' && (
            <div className="aside-block">
              <span className="label">Runs on</span>
              <HostCard subject={subject} host={host} node={node ?? undefined} />
            </div>
          )}

          {onHost.length > 0 && (
            <div className="aside-block">
              <span className="label">Also on this target</span>
              <ul className="aside-list">
                {onHost.map((other) => (
                  <li key={`${other.kind}:${other.name}`}>
                    <a href={subjectHash(other.kind, other.name)}>{other.name}</a>
                    <span className="aside-list-kind">{other.kind}</span>
                    <span className="aside-list-state">{other.health ? <HealthWord health={other.health} /> : 'not measured'}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="aside-block">
            <span className="label">Observation</span>
            <p className="aside-note">
              {isObserved(subject) && subject.observation?.collectedAt
                ? `Collected ${utcStamp(subject.observation.collectedAt)}, ${ageText(
                    subject.observation.age,
                    subject.observation.ageSeconds,
                  )} before this payload was generated.`
                : subject.health === null
                  ? 'Nothing was collected for this subject: no snapshot observes an instrument.'
                  : 'Nothing was collected for this subject.'}
            </p>
          </div>

          {subject.runsOn && !subject.target && (
            <div className="aside-block">
              <span className="label">Runs on</span>
              <p className="aside-note">
                {subject.runsOn} — no declared target hosts it, so there is no node to open. It is a workstation utility.
              </p>
            </div>
          )}

          {subject.source && (
            <div className="aside-block">
              <span className="label">Where it lives</span>
              <p className="aside-note mono" style={{ fontSize: 11 }}>
                {subject.source}
              </p>
            </div>
          )}

          {subject.purpose && (
            <div className="aside-block">
              <span className="label">What it is for</span>
              <p className="aside-note">{subject.purpose}</p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
