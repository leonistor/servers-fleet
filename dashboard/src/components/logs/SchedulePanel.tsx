import { cn } from 'cn';
import { ageText, formatDuration, stamp, type ScheduleJob, type SchedulePayload } from '@/events';

/**
 * The schedule panel.
 *
 * The thresholds are the fleet's own (`drift.DEFAULT_*`, read by the service),
 * so this panel cannot contradict `drift.py`. A job past its threshold is a
 * disagreement and is drawn the way a differing pair is drawn in the subjects
 * grid: a solid contra rule and a contra band. A job inside its threshold is
 * drawn plainly.
 *
 * The panel's own number is the count of jobs that are overdue.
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
    <aside className="flex w-[25rem] shrink-0 flex-col overflow-hidden rounded-lg border border-border bg-card/40">
      <header className="flex items-baseline justify-between gap-2 border-b border-border px-3 py-2">
        <span className="text-[10px] tracking-wider text-muted-foreground uppercase">schedule</span>
        <span className="font-mono text-[11px]">
          <span className={cn('text-sm', overdue > 0 ? 'text-contra' : 'text-ok')}>{overdue}</span>
          <span className="ml-1 text-muted-foreground">overdue</span>
        </span>
      </header>

      {error !== null ? (
        <p className="px-3 py-3 text-[11px] text-destructive">Could not read /api/schedule — {error}</p>
      ) : payload === null ? (
        <p className="px-3 py-3 text-[11px] text-muted-foreground">Loading…</p>
      ) : payload.jobs.length === 0 ? (
        <p className="px-3 py-3 text-[11px] text-muted-foreground">
          No job declared on any target — nothing to be late for.
        </p>
      ) : (
        <ul className="flex min-h-0 flex-1 flex-col overflow-y-auto">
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
  const outcomeClass =
    outcome === 'ok' ? 'text-ok' : outcome === 'failed' ? 'text-contra' : 'text-muted-foreground';
  return (
    <li
      // The same verdict idiom the subjects grid uses: a job past its threshold
      // is a disagreement and is drawn as one.
      data-verdict={job.overdue ? 'differs' : 'match'}
      className="flex flex-col gap-0.5 border-b border-border/40 py-1.5 pl-2 last:border-b-0"
    >
      <div className="flex items-baseline gap-2">
        <span className="shrink-0 font-mono text-[11px] text-foreground/90">{job.name}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted-foreground">
          {job.target ?? '—'}
        </span>
        <span className={cn('shrink-0 font-mono text-[10px] tracking-wider uppercase', outcomeClass)}>
          {outcome}
        </span>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-1.5 font-mono text-[10px] text-muted-foreground">
        <span title={stamp(job.lastAttempt)}>
          last {job.age ?? ageText(job.lastAttempt, nowMs)} ago
        </span>
        <span className="text-muted-foreground/50">·</span>
        <span>threshold {formatDuration(job.thresholdSeconds)}</span>
        {job.overdue && <span className="text-contra">· overdue</span>}
      </div>
    </li>
  );
}
