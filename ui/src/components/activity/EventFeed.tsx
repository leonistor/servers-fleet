import {
  ageSince,
  formatDuration,
  stamp,
  type FeedEvent,
  type FeedRow,
  type FeedRun,
} from '../../events';

/**
 * One line of the feed: a run drawn once, or an event that is not part of one.
 *
 * A **computed** line is a transition the console worked out; it carries the
 * console's clock, and it is drawn as a chip because it is the console's own
 * judgement. A **mirrored** line was kept by a source that has its own history; it
 * keeps that source's clock, and the source is named beside it.
 */
function Provenance({ computed, source }: { computed: boolean; source: string | null }) {
  if (computed) {
    return (
      <span
        className="ev-provenance computed"
        title="The console worked this transition out; it carries the console's clock."
      >
        computed
      </span>
    );
  }
  return (
    <span
      className="ev-provenance mirrored"
      title="Mirrored from a source that keeps its own history; it carries that source's clock."
    >
      mirrored<span className="sep">·</span>
      <span className="source">{source ?? 'no source named'}</span>
    </span>
  );
}

/** A run that started and never finished is an absence, not a success. */
function OpenChip() {
  return (
    <span
      className="ev-open"
      title="The window holds this run's start and no finish. Nobody recorded how it ended."
    >
      open
    </span>
  );
}

function EventLine({ event, nowMs }: { event: FeedEvent; nowMs: number }) {
  const who = [event.target, event.subject].filter(Boolean).join(' · ');
  return (
    <div className="event-line">
      <span className="ev-kind">{event.kind}</span>
      <span className="ev-at" title={stamp(event.at)}>
        {stamp(event.at)} <span className="muted">· {ageSince(event.at, nowMs)}</span>
      </span>
      <span className="ev-who" title={who || undefined}>
        {who || '—'}
      </span>
      <span className="ev-detail">
        {event.detail && <span className="ev-text">{event.detail}</span>}
        {event.resolution && (
          <span className="ev-resolution">
            <span className="muted">resolution </span>
            {event.resolution}
          </span>
        )}
      </span>
      <Provenance computed={event.computed} source={event.source} />
    </div>
  );
}

function RunLine({ run, nowMs }: { run: FeedRun; nowMs: number }) {
  const anchor = run.finishedAt ?? run.startedAt;
  return (
    <div className={`event-line${run.failed ? ' is-failed' : ''}`}>
      <span className="ev-kind" title={run.failed ? 'This run did not end cleanly.' : undefined}>
        run
      </span>
      <span className="ev-at" title={stamp(anchor)}>
        {stamp(anchor)} <span className="muted">· {ageSince(anchor, nowMs)}</span>
      </span>
      <span className="ev-who" title={run.run}>
        {run.run}
      </span>
      <span className="ev-detail">
        {run.outcome ? (
          <span className={`ev-text${run.failed ? ' failed' : ''}`}>{run.outcome}</span>
        ) : (
          <span className="ev-text muted">{run.detail ?? 'no outcome recorded'}</span>
        )}
        {run.seconds !== null && <span className="ev-took">took {formatDuration(run.seconds)}</span>}
        {run.open && <OpenChip />}
      </span>
      <Provenance computed={run.computed} source={run.source} />
    </div>
  );
}

export function EventFeed({ rows, nowMs }: { rows: FeedRow[]; nowMs: number }) {
  if (rows.length === 0) {
    return (
      <p className="event-empty">
        No row in this window. The coverage band above says whether that is a fact or a gap.
      </p>
    );
  }
  return (
    <ul className="event-feed">
      {rows.map((row) => (
        <li
          key={row.kind === 'run' ? `run:${row.run}` : `ev:${row.event.kind}:${row.event.at}`}
          className="event-row"
        >
          {row.kind === 'run' ? <RunLine run={row} nowMs={nowMs} /> : <EventLine event={row.event} nowMs={nowMs} />}
        </li>
      ))}
    </ul>
  );
}

/** How many of the feed are the console's own transitions, and how many are mirrored. */
export function ProvenanceCounts({ rows }: { rows: FeedRow[] }): { computed: number; mirrored: number } {
  let computed = 0;
  for (const row of rows) {
    if (row.kind === 'run' ? row.computed : row.event.computed) computed += 1;
  }
  return { computed, mirrored: rows.length - computed };
}
