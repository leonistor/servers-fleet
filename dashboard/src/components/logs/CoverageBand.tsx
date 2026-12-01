import { cn } from 'cn';
import {
  ageText,
  formatDuration,
  isFresh,
  stamp,
  type Coverage,
} from '@/events';

/**
 * Coverage is part of the answer, not a footnote.
 *
 * Three different facts live here and they must not read alike:
 *
 *   - the store has **never been wired** (`coverage: null`) — there is no feed
 *     to read, which is not the same as an empty one;
 *   - the feed is empty and the store **refreshed recently** — a fact about the
 *     fleet: nothing happened;
 *   - the feed is empty and the store has **not refreshed** — an absence: nobody
 *     looked, so the silence says nothing.
 *
 * And `partial` is a gap in the data, not silence: a source the last refresh
 * could not read. It is said here, where the reader is looking at the feed.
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
      <div className="rounded-lg border border-silent/40 bg-silent/5 p-3">
        <p className="text-[10px] tracking-wider text-silent uppercase">coverage</p>
        <p className="mt-1 text-[11px] leading-relaxed text-foreground/85">
          The event store has never been wired. There is no feed to read — this is not an empty one,
          and nothing has been hidden from you.
        </p>
      </div>
    );
  }

  const fresh = isFresh(coverage, nowMs);
  const refreshAge = ageText(coverage.lastRefresh, nowMs);
  const empty = eventCount === 0;

  return (
    <div className="flex flex-col gap-1.5 rounded-lg border border-border bg-card/40 p-3">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <span className="text-[10px] tracking-wider text-muted-foreground uppercase">coverage</span>
        <span className="font-mono text-[11px] text-foreground/85">since {stamp(coverage.since)}</span>
        <span className={cn('font-mono text-[11px]', fresh ? 'text-ok' : 'text-silent')}>
          refreshed {refreshAge} ago
        </span>
        <span className="font-mono text-[11px] text-muted-foreground">
          {coverage.refreshes ?? '—'} refreshes
        </span>
        <span className="font-mono text-[11px] text-muted-foreground">
          covers {formatDuration(coverage.coversSeconds)}
        </span>
        <span className="font-mono text-[11px] text-muted-foreground">
          {coverage.retentionDays ?? '—'}d retention
        </span>
      </div>

      {coverage.partial.length > 0 && (
        <p className="border-t border-border pt-1.5 text-[11px] leading-relaxed text-silent">
          <span className="tracking-wider uppercase">gap</span> — the last refresh could not read{' '}
          {coverage.partial.join(', ')}. The feed has a hole where those sources&rsquo; events would
          be; what is here is what could be read.
        </p>
      )}

      {!fresh && empty && (
        <p className="border-t border-border pt-1.5 text-[11px] leading-relaxed text-silent">
          <span className="tracking-wider uppercase">gap</span> — the feed is empty because the store
          last refreshed {refreshAge} ago, and the service refreshes every minute. Nobody has looked,
          so this says nothing about the fleet.
        </p>
      )}

      {!fresh && !empty && (
        <p className="border-t border-border pt-1.5 text-[11px] leading-relaxed text-silent">
          <span className="tracking-wider uppercase">behind</span> — the store last refreshed{' '}
          {refreshAge} ago, and the service refreshes every minute. The feed may be missing what has
          happened since.
        </p>
      )}

      {fresh && empty && (
        <p className="border-t border-border pt-1.5 text-[11px] leading-relaxed text-ok">
          <span className="tracking-wider uppercase">quiet</span> — nothing has happened since{' '}
          {stamp(coverage.since)}, and the store refreshed {refreshAge} ago. This is a fact, not a
          silence.
        </p>
      )}
    </div>
  );
}
