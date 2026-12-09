import { ageSince, formatDuration, stamp, type ScheduleJob, type SchedulePayload } from '../../events';

/**
 * The schedule panel.
 *
 * The thresholds are the fleet's own, read by the service, so this panel cannot
 * contradict `drift.py`. A job past its threshold is a disagreement and is drawn the
 * way a differing pair is drawn: a solid contra rule. A job inside its threshold is
 * drawn plainly.
 */
export function SchedulePanel({
  payload,
  nowMs,
  error,
}: {
  payload: SchedulePayload | null;
  nowMs: number;
  error: string | null;
}) {
  const overdue = payload?.overdue ?? 0;
  return (
    <aside className="schedule-panel" aria-label="Scheduled jobs">
      <header className="schedule-head">
        <span className="label">Schedule</span>
        <span className="schedule-count">
          <b className={overdue > 0 ? 'cap-contra' : 'cap-ok'}>{overdue}</b>
          <span className="muted"> overdue</span>
        </span>
      </header>

      {error !== null ? (
        <p className="schedule-empty error">Could not read the schedule — {error}</p>
      ) : payload === null ? (
        <p className="schedule-empty">Loading…</p>
      ) : payload.jobs.length === 0 ? (
        <p className="schedule-empty">No job declared on any target — nothing to be late for.</p>
      ) : (
        <ul className="schedule-list">
          {payload.jobs.map((job, index) => (
            <JobRow key={`${job.name}:${job.target}:${index}`} job={job} nowMs={nowMs} />
          ))}
        </ul>
      )}
    </aside>
  );
}

function JobRow({ job, nowMs }: { job: ScheduleJob; nowMs: number }) {
  const outcome = job.outcome ?? 'unknown';
  const outcomeClass = outcome === 'ok' ? 'cap-ok' : outcome === 'failed' ? 'cap-contra' : 'muted';
  return (
    <li className={`schedule-job${job.overdue ? ' is-overdue' : ''}`}>
      <div className="schedule-job-main">
        <span className="schedule-name">{job.name}</span>
        <span className="schedule-target">{job.target ?? '—'}</span>
        <span className={`schedule-outcome ${outcomeClass}`}>{outcome}</span>
      </div>
      <div className="schedule-job-meta">
        <span title={stamp(job.lastAttempt)}>last {job.age ?? ageSince(job.lastAttempt, nowMs)} ago</span>
        <span className="muted">·</span>
        <span>threshold {formatDuration(job.thresholdSeconds)}</span>
        {job.overdue && <span className="cap-contra">· overdue</span>}
      </div>
    </li>
  );
}
