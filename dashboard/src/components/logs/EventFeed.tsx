import { ageText, stamp, type FeedEvent } from '@/events';

/**
 * One line of the feed.
 *
 * A **computed** line is a transition the console worked out; it carries the
 * console's clock, and it is drawn as a chip because it is the console's own
 * judgement. A **mirrored** line was kept by a source that has its own
 * history; it keeps that source's clock, and the source is named beside it.
 */
function Provenance({ event }: { event: FeedEvent }) {
  if (event.computed) {
    return (
      <span
        title="The console worked this transition out; it carries the console's clock."
        className="shrink-0 rounded-sm border border-foreground/25 bg-foreground/10 px-1.5 py-px font-mono text-[10px] tracking-wider text-foreground/85 uppercase"
      >
        computed
      </span>
    );
  }
  return (
    <span
      title="Mirrored from a source that keeps its own history; it carries that source's clock."
      className="shrink-0 font-mono text-[10px] text-muted-foreground"
    >
      mirrored
      <span className="mx-1 text-muted-foreground/50">·</span>
      <span className="text-foreground/70">{event.source ?? 'no source named'}</span>
    </span>
  );
}

export function EventRow({ event, nowMs }: { event: FeedEvent; nowMs: number }) {
  const who = [event.target, event.subject].filter(Boolean).join(' · ');
  return (
    <li className="flex flex-col gap-0.5 py-1.5">
      <div className="flex items-baseline gap-x-3">
        <span className="w-[9.5rem] shrink-0 truncate font-mono text-[11px] text-foreground/85">
          {event.kind}
        </span>
        <span
          className="w-[13rem] shrink-0 truncate font-mono text-[11px] text-muted-foreground"
          title={stamp(event.at)}
        >
          {stamp(event.at)} <span className="text-muted-foreground/60">· {ageText(event.at, nowMs)}</span>
        </span>
        <span
          className="w-[13rem] shrink-0 truncate font-mono text-[11px] text-muted-foreground"
          title={who || undefined}
        >
          {who || '—'}
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          {event.detail && (
            <span className="truncate font-mono text-[11px] text-foreground/80">{event.detail}</span>
          )}
          {/* A resolution answers "what clears this". It is printed, not folded
              away behind a disclosure the reader has to guess at. */}
          {event.resolution && (
            <span className="font-mono text-[11px] break-words text-ok">
              <span className="text-muted-foreground/70">resolution </span>
              {event.resolution}
            </span>
          )}
        </span>
        <Provenance event={event} />
      </div>
    </li>
  );
}

export function EventFeed({
  events,
  nowMs,
}: {
  events: FeedEvent[];
  nowMs: number;
}) {
  if (events.length === 0) {
    return (
      <p className="px-1 py-3 text-[11px] text-muted-foreground">
        No event in this window. The coverage band above says whether that is a fact or a gap.
      </p>
    );
  }
  return (
    <ul className="flex flex-col divide-y divide-border/50">
      {events.map((event, index) => (
        <EventRow key={`${event.kind}:${event.at}:${index}`} event={event} nowMs={nowMs} />
      ))}
    </ul>
  );
}

/** How many of the feed are the console's own transitions, and how many are mirrored. */
export function ProvenanceCounts({ events }: { events: FeedEvent[] }) {
  let computed = 0;
  for (const event of events) if (event.computed) computed += 1;
  return { computed, mirrored: events.length - computed };
}
