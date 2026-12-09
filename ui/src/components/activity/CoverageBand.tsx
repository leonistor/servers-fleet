import { ageSince, formatDuration, isFresh, stamp, type Coverage } from '../../events';

/**
 * Coverage is part of the answer, not a footnote.
 *
 * Three facts must not read alike:
 *
 *   - the store has **never been wired** (`coverage: null`) — there is no feed to
 *     read, which is not the same as an empty one;
 *   - the feed is empty and the store **refreshed recently** — a fact about the
 *     fleet: nothing happened;
 *   - the feed is empty and the store has **not refreshed** — an absence: nobody
 *     looked, so the silence says nothing.
 *
 * `partial` is a gap in the data, not silence: a source the last refresh could not
 * read. It is said here, where the reader is looking at the feed.
 */
export function CoverageBand({
  coverage,
  eventCount,
  nowMs,
}: {
  coverage: Coverage | null;
  eventCount: number;
  nowMs: number;
}) {
  if (coverage === null) {
    return (
      <div className="coverage coverage-never">
        <div className="coverage-head">
          <span className="label">Coverage</span>
          <span className="coverage-state silent">never wired</span>
        </div>
        <p className="coverage-msg gap">
          The event store has never been wired. There is no feed to read — this is not an empty one, and nothing has been
          hidden from you.
        </p>
      </div>
    );
  }

  const fresh = isFresh(coverage, nowMs);
  const refreshAge = ageSince(coverage.lastRefresh, nowMs);
  const empty = eventCount === 0;

  return (
    <div className="coverage">
      <div className="coverage-head">
        <span className="label">Coverage</span>
        <span className={`coverage-state ${fresh ? 'ok' : 'silent'}`}>{fresh ? 'fresh' : 'behind'}</span>
      </div>
      <div className="coverage-line">
        <span>
          since <b>{stamp(coverage.since)}</b>
        </span>
        <span>
          refreshed <b>{refreshAge}</b> ago
        </span>
        <span>
          <b>{coverage.refreshes ?? '—'}</b> refreshes
        </span>
        <span>
          covers <b>{formatDuration(coverage.coversSeconds)}</b>
        </span>
        <span>
          <b>{coverage.retentionDays ?? '—'}</b>-day retention
        </span>
      </div>

      {coverage.partial.length > 0 && (
        <p className="coverage-msg gap">
          <span className="coverage-tag">gap</span> the last refresh could not read {coverage.partial.join(', ')}. The feed
          has a hole where those sources’ events would be; what is here is what could be read.
        </p>
      )}

      {!fresh && empty && (
        <p className="coverage-msg gap">
          <span className="coverage-tag">gap</span> the feed is empty because the store last refreshed {refreshAge} ago,
          and the service refreshes every minute. Nobody has looked, so this says nothing about the fleet.
        </p>
      )}

      {!fresh && !empty && (
        <p className="coverage-msg gap">
          <span className="coverage-tag">behind</span> the store last refreshed {refreshAge} ago, and the service refreshes
          every minute. The feed may be missing what has happened since.
        </p>
      )}

      {fresh && empty && (
        <p className="coverage-msg quiet">
          <span className="coverage-tag">quiet</span> nothing has happened since {stamp(coverage.since)}, and the store
          refreshed {refreshAge} ago. This is a fact, not a silence.
        </p>
      )}

      <p className="coverage-note">
        An empty feed is not health: the coverage block says whether the store refreshed, so silence can be told from a
        stalled console. Events older than the retention are dropped; the surviving window is what this block reports.
      </p>
    </div>
  );
}
