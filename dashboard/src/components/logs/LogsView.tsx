import { useEffect, useMemo, useState } from 'react';
import { loadEvents, loadSchedule } from '@/data';
import { FilterChip } from '@/components/FilterChip';
import {
  WINDOWS,
  sinceFor,
  type EventsPayload,
  type SchedulePayload,
} from '@/events';
import { CoverageBand } from './CoverageBand';
import { EventFeed, ProvenanceCounts } from './EventFeed';
import { SchedulePanel } from './SchedulePanel';

// The service refreshes its store every minute; the view reads what the store
// holds. Re-reading is a read: nothing here ticks, clears or rewrites anything.
const READ_EVERY_MS = 60_000;

function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

/**
 * The logs view: the feed, its coverage, and the schedule beside it.
 *
 * The feed is read from `/api/events` and the schedule from `/api/schedule`.
 * The window, the target and the kind are the service's to apply — the view
 * asks for what it wants to show rather than re-deriving a window of its own.
 * Nothing here refreshes, clears, prunes or dismisses anything: the tick that
 * fills the store is the service's.
 */
export function LogsView() {
  const nowMs = useNow();
  const [target, setTarget] = useState<string | null>(null);
  const [kind, setKind] = useState<string | null>(null);
  const [windowKey, setWindowKey] = useState<string>('all');
  const [catalogue, setCatalogue] = useState<EventsPayload | null>(null);
  const [feed, setFeed] = useState<EventsPayload | null>(null);
  const [schedule, setSchedule] = useState<SchedulePayload | null>(null);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const [scheduleError, setScheduleError] = useState<string | null>(null);

  // The catalogue: the unfiltered feed, once, for the option lists. The feed
  // itself is always the service's answer to the question the reader asked.
  useEffect(() => {
    let alive = true;
    loadEvents({ limit: 1000 })
      .then(({ payload }) => {
        if (alive) setCatalogue(payload);
      })
      .catch(() => {
        // The feed's own error is the one the reader sees; the catalogue is a
        // convenience for the filter lists.
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    const read = () => {
      const window = WINDOWS.find((entry) => entry.key === windowKey) ?? WINDOWS[0]!;
      loadEvents({
        since: sinceFor(window, Date.now()),
        target,
        kind,
        limit: 1000,
      })
        .then(({ payload }) => {
          if (!alive) return;
          setFeed(payload);
          setEventsError(null);
        })
        .catch((error: unknown) => {
          if (alive) setEventsError((error as Error).message);
        });
      loadSchedule()
        .then(({ payload }) => {
          if (!alive) return;
          setSchedule(payload);
          setScheduleError(null);
        })
        .catch((error: unknown) => {
          if (alive) setScheduleError((error as Error).message);
        });
    };
    read();
    const timer = window.setInterval(read, READ_EVERY_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [target, kind, windowKey]);

  const events = feed?.events ?? [];
  const provenance = useMemo(() => ProvenanceCounts({ events }), [events]);

  const targets = useMemo(() => {
    const found = new Set<string>();
    for (const event of catalogue?.events ?? []) if (event.target) found.add(event.target);
    return [...found].sort();
  }, [catalogue]);

  const kinds = useMemo(() => {
    const found = new Set<string>();
    for (const event of catalogue?.events ?? []) found.add(event.kind);
    return [...found].sort();
  }, [catalogue]);

  const coverage = feed?.coverage ?? catalogue?.coverage ?? null;

  return (
    <div className="flex min-h-0 flex-1 gap-5 overflow-hidden p-5">
      <section className="flex min-w-0 flex-1 flex-col gap-3">
        <CoverageBand coverage={coverage} eventCount={events.length} nowMs={nowMs} />

        <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by target">
              <span className="text-[10px] tracking-wider text-muted-foreground uppercase">target</span>
              <FilterChip active={target === null} onClick={() => setTarget(null)} label="all" />
              {targets.map((value) => (
                <FilterChip
                  key={value}
                  active={target === value}
                  onClick={() => setTarget(value)}
                  label={value}
                />
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by kind">
              <span className="text-[10px] tracking-wider text-muted-foreground uppercase">kind</span>
              <FilterChip active={kind === null} onClick={() => setKind(null)} label="all" />
              {kinds.map((value) => (
                <FilterChip key={value} active={kind === value} onClick={() => setKind(value)} label={value} />
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by window">
              <span className="text-[10px] tracking-wider text-muted-foreground uppercase">window</span>
              {WINDOWS.map((entry) => (
                <FilterChip
                  key={entry.key}
                  active={windowKey === entry.key}
                  onClick={() => setWindowKey(entry.key)}
                  label={entry.label}
                />
              ))}
            </div>
          </div>

          <p className="font-mono text-[11px] text-muted-foreground">
            <span className="text-foreground">{events.length}</span> events
            <span className="mx-2 text-muted-foreground/40">·</span>
            <span className="text-foreground/80">{provenance.computed}</span> computed
            <span className="mx-2 text-muted-foreground/40">·</span>
            <span className="text-foreground/80">{provenance.mirrored}</span> mirrored
          </p>
        </div>

        <p className="text-[11px] leading-relaxed text-muted-foreground">
          A <span className="text-foreground/85">computed</span> line is a transition the console
          worked out; it carries the console&rsquo;s clock. A <span className="text-foreground/85">mirrored</span>{' '}
          line was kept by a source that has its own history; it keeps that source&rsquo;s clock, and
          names the source.
        </p>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {eventsError !== null ? (
            <p className="text-[11px] text-destructive">Could not read /api/events — {eventsError}</p>
          ) : (
            <EventFeed events={events} nowMs={nowMs} />
          )}
        </div>
      </section>

      <SchedulePanel payload={schedule} nowMs={nowMs} error={scheduleError} />
    </div>
  );
}
