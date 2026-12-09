import { useEffect, useMemo, useState } from 'react';
import { loadEvents, loadSchedule, type Source } from '../data';
import {
  WINDOWS,
  feedRows,
  isFailure,
  sinceFor,
  stamp,
  type EventsPayload,
  type SchedulePayload,
} from '../events';
import { FilterChip } from './FilterChip';
import { CoverageBand } from './activity/CoverageBand';
import { EventFeed, ProvenanceCounts } from './activity/EventFeed';
import { SchedulePanel } from './activity/SchedulePanel';

// The service refreshes its store every minute; this view reads what the store
// holds. Re-reading is a read: nothing here ticks, clears or rewrites anything.
const READ_EVERY_MS = 60_000;

/**
 * The activity view: the feed, its coverage, and the schedule beside it.
 *
 * The feed is read from `/api/events` and the schedule from `/api/schedule` on the
 * live tier, or from the exported `events.json` / `schedule.json` in a bundle. The
 * window, the target and the kind are the service's to apply; a frozen copy is
 * narrowed here instead, so a filter never lies about what it filters.
 */
export function ActivityView({ source, now }: { source: Source; now: number }) {
  const [target, setTarget] = useState<string | null>(null);
  const [kind, setKind] = useState<string | null>(null);
  const [windowKey, setWindowKey] = useState<string>('all');
  // A view filter, applied to what the service returned. The service stays the
  // authority on the window, the target and the kind.
  const [failuresOnly, setFailuresOnly] = useState(false);
  const [catalogue, setCatalogue] = useState<EventsPayload | null>(null);
  const [feed, setFeed] = useState<EventsPayload | null>(null);
  const [schedule, setSchedule] = useState<SchedulePayload | null>(null);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const [scheduleError, setScheduleError] = useState<string | null>(null);

  // The catalogue: the unfiltered feed, once, for the option lists. The feed itself
  // is always the answer to the question the reader asked.
  useEffect(() => {
    let alive = true;
    setCatalogue(null);
    loadEvents({ limit: 1000 }, source)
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
  }, [source]);

  useEffect(() => {
    let alive = true;
    setFeed(null);
    setEventsError(null);
    setScheduleError(null);
    const read = () => {
      const window = WINDOWS.find((entry) => entry.key === windowKey) ?? WINDOWS[0]!;
      loadEvents(
        {
          since: sinceFor(window, Date.now()),
          target,
          kind,
          limit: 1000,
        },
        source,
      )
        .then(({ payload }) => {
          if (!alive) return;
          setFeed(payload);
          setEventsError(null);
        })
        .catch((error: unknown) => {
          if (alive) setEventsError((error as Error).message);
        });
      loadSchedule(source)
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
  }, [target, kind, windowKey, source]);

  const events = feed?.events ?? [];
  // One row per run, one row per event that is not part of one — and the run is
  // the event's `run`, never its `subject`.
  const rows = useMemo(() => feedRows(events), [events]);
  const shown = useMemo(() => (failuresOnly ? rows.filter(isFailure) : rows), [rows, failuresOnly]);
  const provenance = useMemo(() => ProvenanceCounts({ rows }), [rows]);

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
  // The coverage block answers for the store, not for the current filters: a filter
  // that hides every event must not read as "nothing happened". The catalogue is the
  // unfiltered read; fall back to the filtered feed only while it is still loading.
  const storeEventCount = catalogue ? catalogue.events.length : events.length;

  return (
    <div className="view activity-view">
      <div className="viewhead">
        <div>
          <h1>Activity</h1>
          <p className="sub">
            What happened, and when — the fleet’s own event feed. Its coverage says whether the feed can be trusted, and
            the schedule beside it says which jobs are late.
          </p>
        </div>
        <div className="viewhead-right">
          <b>{coverage?.refreshes ?? 0}</b> refreshes covered
          <br />
          {feed?.generatedAt ? `read ${stamp(feed.generatedAt)}` : 'reading…'}
        </div>
      </div>

      <div className="activity-body">
        <section className="activity-main" aria-label="Event feed">
          <CoverageBand coverage={coverage} eventCount={storeEventCount} nowMs={now} />

          <div className="filters activity-filters">
            <div className="filter-group">
              <span className="label">Target</span>
              <FilterChip active={target === null} onClick={() => setTarget(null)} label="all" />
              {targets.map((value) => (
                <FilterChip key={value} active={target === value} onClick={() => setTarget(value)} label={value} />
              ))}
            </div>

            <div className="filter-group">
              <span className="label">Kind</span>
              <FilterChip active={kind === null} onClick={() => setKind(null)} label="all" />
              {kinds.map((value) => (
                <FilterChip key={value} active={kind === value} onClick={() => setKind(value)} label={value} />
              ))}
            </div>

            <div className="filter-group">
              <span className="label">Window</span>
              {WINDOWS.map((entry) => (
                <FilterChip
                  key={entry.key}
                  active={windowKey === entry.key}
                  onClick={() => setWindowKey(entry.key)}
                  label={entry.label}
                />
              ))}
            </div>

            <div className="filter-group">
              <span className="label">Show</span>
              <FilterChip active={!failuresOnly} onClick={() => setFailuresOnly(false)} label="everything" />
              <FilterChip active={failuresOnly} onClick={() => setFailuresOnly(true)} label="failures only" />
            </div>
          </div>

          <div className="event-summary">
            <span>
              <b>{rows.length}</b> rows
            </span>
            <span>
              <b>{provenance.computed}</b> computed
            </span>
            <span>
              <b>{provenance.mirrored}</b> mirrored
            </span>
            <span>
              <b>{events.length}</b> events
            </span>
          </div>

          <p className="event-provenance-note">
            A <b>computed</b> line is a transition the console worked out; it carries the console’s clock. A{' '}
            <b>mirrored</b> line was kept by a source that has its own history; it keeps that source’s clock, and names the
            source.
          </p>

          <div className="event-scroll">
            {eventsError !== null ? (
              <p className="event-empty error">Could not read the feed — {eventsError}</p>
            ) : feed === null ? (
              <p className="event-empty">Loading the feed…</p>
            ) : failuresOnly && shown.length === 0 && rows.length > 0 ? (
              <p className="event-empty">
                Nothing in this window failed, and no run in it was left open. That is the filter’s answer, not the
                feed’s.
              </p>
            ) : (
              <EventFeed rows={shown} nowMs={now} />
            )}
          </div>
        </section>

        <SchedulePanel payload={schedule} nowMs={now} error={scheduleError} />
      </div>
    </div>
  );
}
