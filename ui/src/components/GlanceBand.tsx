import type { Backup, FleetNode, FleetPayload, RouteStatus } from '../types';
import { HEALTH_WORDS, countHealthWords, type HealthCounts, type Subject } from '../subjects';
import { ageText, nextDue, secondsToHours, utcStamp } from '../format';
import { HealthWord, healthFigureClass } from './HealthWord';
import { targetHash } from '../router';

// The four answers a glance asks, above the ledger and without a click.
//
// Every figure here is arithmetic over values the payload has already judged: health
// words, snapshot ages, probe states and the feed's overdue count. Nothing re-reads a
// threshold from a duration, re-judges a subject, or invents a probe state. The
// worst-state pick is the fleet's own order — contradicted, silent, degraded — so a
// fleet with three silent subjects never reads "nothing disagrees" just because it has
// no contradictions.

interface Counts extends HealthCounts {
  worst: string | null;
  worstCount: number;
}

function countSubjects(subjects: Subject[]): Counts {
  const counts = countHealthWords(subjects);
  // Only the three wrong words can lead the band; `ok` is not an alarm, so a fleet
  // whose measured subjects are all ok reads "nothing disagrees" while `10 ok` sits
  // in the counters. An unrecognised word is not ok either: it can lead, unnamed.
  const worstKnown =
    (['contradicted', 'silent', 'degraded'] as const).find((word) => counts.byHealth[word] > 0) ?? null;
  const firstOther = counts.other[0] ?? null;
  const worst = worstKnown ?? firstOther?.word ?? null;
  const worstCount = worstKnown !== null ? counts.byHealth[worstKnown] : (firstOther?.count ?? 0);

  return { ...counts, worst, worstCount };
}

function probeWord(probe: RouteStatus | undefined, unreadable: boolean): string {
  if (unreadable) return 'unknown';
  if (!probe) return 'no probe';
  if (probe.state === 'ok') return probe.success === false ? 'failed' : 'ok';
  if (probe.state === 'stale') return 'stale';
  if (probe.state === 'absent') return 'no probe';
  return probe.state || 'failed';
}

function manualLine(backup: Backup | null): string {
  if (!backup) return 'No capture record for the customer target.';
  if (!backup.last_success && !backup.scheduled_last_pass) {
    return 'No capture of any kind and no timer pass is recorded.';
  }
  if (!backup.scheduled_last_pass) {
    return 'A manual capture is recorded; the timer has no pass.';
  }
  if (!backup.last_success) {
    return 'The timer has a pass; no capture of any kind is recorded.';
  }
  const last = Date.parse(backup.last_success);
  const scheduled = Date.parse(backup.scheduled_last_pass);
  if (last > scheduled) return 'A manual capture is newer than the timer’s last pass.';
  if (last < scheduled) return 'The scheduled pass is the newest capture on record.';
  return 'The last capture of any kind was the timer’s — nothing manual since.';
}

function customerOf(payload: FleetPayload): FleetNode | null {
  return payload.nodes.find((node) => !node.external && node.risk === 'customer') ?? null;
}

export function GlanceBand({
  payload,
  onFilterHealth,
}: {
  payload: FleetPayload;
  onFilterHealth: (health: string) => void;
}) {
  const counts = countSubjects(payload.subjects);
  const worstSubject = counts.worst ? payload.subjects.find((subject) => subject.health === counts.worst) ?? null : null;
  const worstReason = worstSubject?.reasons[0]?.detail ?? 'no reason recorded';
  const figureClass = healthFigureClass(counts.worst);

  const snapshot = payload.freshness.sources.snapshots;
  const statuses = payload.freshness.sources.statuses;
  const declaration = payload.freshness.sources.declaration;
  const statusWord =
    statuses.state === 'unreadable'
      ? `unreadable${statuses.error ? `: ${statuses.error}` : ''}`
      : `${ageText(statuses.age, statuses.age_seconds)} ago, ${statuses.state}`;

  const customer = customerOf(payload);
  const customerBackup = customer?.backup ?? null;
  const unreadable = statuses.state === 'unreadable';
  const routeWords = customer
    ? customer.routes.map((host) => ({
        host,
        word: probeWord(customer.statuses.routes.find((probe) => probe.name === host), unreadable),
      }))
    : [];
  const probedOk = routeWords.filter((route) => route.word === 'ok').length;
  const notOk = routeWords.filter((route) => route.word !== 'ok');

  const captures = payload.nodes.filter((node) => !node.external && node.backup !== null);
  const capturesOk = captures.filter((node) => node.backup?.state === 'ok').length;
  const noTimer = captures.filter((node) => !node.backup?.scheduled_last_pass).map((node) => node.target);

  const generatedMs = Date.parse(payload.generated_at);
  const due =
    customerBackup?.scheduled?.last_attempt && customerBackup.heartbeat_hours != null
      ? nextDue(customerBackup.scheduled.last_attempt, customerBackup.heartbeat_hours, generatedMs)
      : null;
  const lastCapture =
    customerBackup?.last_success === null || customerBackup?.last_success === undefined
      ? 'never'
      : [utcStamp(customerBackup.last_success), customerBackup.age ? `${customerBackup.age} before the snapshot` : null]
          .filter(Boolean)
          .join(' · ');

  const feed = payload.feed ?? null;
  const coverage = feed?.coverage ?? null;
  const overdue = feed?.overdue ?? null;

  const counters = [
    ...HEALTH_WORDS.map((word) => `${counts.byHealth[word]} ${word}`),
    ...counts.other.map((entry) => `${entry.count} ${entry.word}`),
    `${counts.notMeasured} not measured`,
  ].join(' · ');

  return (
    <section className="glance" aria-label="Fleet at a glance">
      {/* 1 — is anything wrong: the worst state that exists leads */}
      <button
        type="button"
        className="glance-cell"
        onClick={() => onFilterHealth(counts.worst ?? 'all')}
        title={`Show only ${counts.worst ?? 'everything'}`}
      >
        <span className="glance-head">
          <span className="glance-label">Is anything wrong</span>
        </span>
        {counts.total === 0 ? (
          <span className="glance-figure">
            0<small>no subjects declared</small>
          </span>
        ) : (
          <span className={`glance-figure ${figureClass}`}>
            {counts.worst ? counts.worstCount : 0}
            <small>{counts.worst ?? 'nothing disagrees'}</small>
          </span>
        )}
        <span className="glance-sub">
          {counts.total === 0
            ? 'the declaration holds no subject rows in this payload'
            : worstSubject
              ? `${worstSubject.name} · ${worstReason}`
              : 'nothing drift can see disagrees, and nothing is pending'}
        </span>
        <span className="glance-note">{counters}</span>
      </button>

      {/* 2 — how old is this screen */}
      <div className="glance-cell">
        <span className="glance-head">
          <span className="glance-label">How old is this screen</span>
          {snapshot.stale && <span className="pill pill-amber">stale</span>}
        </span>
        <span className="glance-figure">
          {snapshot.newest_age ?? '—'}
          <small>newest snapshot</small>
        </span>
        <span className="glance-sub">
          <span className="k">generated</span> {utcStamp(payload.generated_at)}
        </span>
        <span className="glance-sub">
          <span className="k">declaration</span> {declaration.commit ?? '—'}
        </span>
        <span className="glance-sub">
          <span className="k">limit</span> {secondsToHours(payload.freshness.thresholds.snapshot_seconds)} ·{' '}
          <span className="k">route probes</span> {statusWord}
        </span>
      </div>

      {/* 3 — the customer target */}
      {customer ? (
        <a className="glance-cell" href={targetHash(customer.target)}>
          <span className="glance-head">
            <span className="glance-label">The customer target</span>
            <span className="pill pill-paper">{customer.risk}</span>
            <HealthWord health={customer.health} />
          </span>
          <span className="glance-figure paper target-name">{customer.target}</span>
          <span className="glance-sub">{customer.reasons[0]?.detail ?? 'nothing to report'}</span>
          <span className="glance-sub">
            <span className="k">
              {probedOk} of {customer.routes.length} hostnames probed ok
            </span>{' '}
            · <span className="k">capture</span> {customerBackup?.state ?? '—'} · <span className="k">snapshot</span>{' '}
            {customer.observation.age ?? '—'} old
          </span>
          {notOk.length > 0 && (
            <span className="glance-sub notok">not ok: {notOk.map((route) => `${route.host} ${route.word}`).join(', ')}</span>
          )}
          <span className="glance-note">
            Changes here need your approval <b>in words</b> — silence is not approval.
          </span>
        </a>
      ) : (
        <div className="glance-cell">
          <span className="glance-head">
            <span className="glance-label">The customer target</span>
          </span>
          <span className="glance-figure">
            —<small>no customer target</small>
          </span>
          <span className="glance-sub">
            The declaration names no target whose risk class is <span className="mono">customer</span>.
          </span>
        </div>
      )}

      {/* 4 — did the captures run, and what has the feed been doing */}
      <div className="glance-cell">
        <span className="glance-head">
          <span className="glance-label">Did the captures run</span>
          {overdue !== null && overdue > 0 && (
            <span className="pill pill-amber">
              {overdue} job{overdue === 1 ? '' : 's'} overdue
            </span>
          )}
        </span>
        <span className="glance-figure">
          {capturesOk}
          <small>
            of {captures.length} target{captures.length === 1 ? '' : 's'} ok
          </small>
        </span>
        <span className="glance-sub">
          <span className="k">last capture, any kind</span> {lastCapture}
        </span>
        <span
          className="glance-sub"
          title="The next attempt is the last attempt plus the payload's heartbeat window; it is arithmetic, not a reported time."
        >
          <span className="k">scheduled timer</span> {customerBackup?.scheduled_state ?? '—'}
          {customerBackup?.scheduled_last_pass ? ` · pass ${utcStamp(customerBackup.scheduled_last_pass)}` : ' · no pass recorded'}
          {due ? ` · next due ${utcStamp(due.at)}` : ' · next due —'}
        </span>
        <span className="glance-sub">
          <span className="k">feed</span>{' '}
          {coverage
            ? `${coverage.refreshes ?? 0} refreshes · since ${coverage.since?.slice(0, 10) ?? '—'} · ${coverage.retention_days ?? 0}-day retention`
            : 'not in this payload'}
        </span>
        {coverage && coverage.partial && coverage.partial.length > 0 && (
          <span className="glance-sub notok">feed gap: {coverage.partial.join(', ')} could not be read</span>
        )}
        <span className="glance-note">
          {manualLine(customerBackup)}
          {noTimer.length > 0 && (
            <>
              {' '}
              <b>{noTimer.join(', ')}</b> {noTimer.length === 1 ? 'has' : 'have'} no timer pass recorded.
            </>
          )}
        </span>
      </div>
    </section>
  );
}
