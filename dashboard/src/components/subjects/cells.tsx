import { Badge } from '@/components/reui/badge';
import { cn } from 'cn';
import type { ReactNode } from 'react';
import {
  formatAge,
  formatBytes,
  isDisagreement,
  type Comparison,
  type Lifecycle,
  type Subject,
  visibleReasons,
} from '@/subjects';
import { HealthWord, StateDot } from './HealthWord';

// The one phrase for "nobody looked". It is never a zero and never a blank:
// an absence that read as a value would be a lie about the fleet.
export const NOT_OBSERVED = 'not observed';

// The one phrase for "the declaration holds nothing here". Different from
// `not observed`: nothing was declared, and that is a fact, not a failure.
export const NOTHING_DECLARED = 'nothing declared';

function Meta({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('text-[11px] leading-tight text-muted-foreground', className)}>{children}</div>;
}

export function KindCell({ subject }: { subject: Subject }) {
  return (
    <Badge variant="outline" size="sm" className="font-mono text-[10px] tracking-wide text-muted-foreground">
      {subject.kind}
    </Badge>
  );
}

export function SubjectCell({
  subject,
  onSelect,
}: {
  subject: Subject;
  onSelect?: (subject: Subject) => void;
}) {
  const observation = subject.observation;
  const unobserved = observation === null;
  return (
    <div
      // The row itself is marked: a disagreement is the reason the page
      // exists, and the rule belongs on the row, not only on the pair.
      data-disagreement={isDisagreement(subject) ? 'yes' : undefined}
      className="flex min-w-0 flex-col gap-0.5"
    >
      <span className="truncate text-sm font-medium text-foreground">
        {onSelect ? (
          <button
            type="button"
            onClick={(event) => {
              // The row opens the same sheet; do not ask for it twice.
              event.stopPropagation();
              onSelect(subject);
            }}
            className="text-left hover:underline focus-visible:underline focus-visible:outline-none"
          >
            {subject.name}
          </button>
        ) : (
          subject.name
        )}
      </span>
      <Meta className="flex flex-wrap items-baseline gap-x-1.5">
        {subject.target !== subject.name && (
          <span className="whitespace-nowrap font-mono text-muted-foreground/90">
            {subject.target}
            <span aria-hidden="true" className="mx-1.5 text-muted-foreground/50">
              ·
            </span>
          </span>
        )}
        {unobserved ? (
          <span className="font-mono text-silent">{NOT_OBSERVED}</span>
        ) : (
          <span className="whitespace-nowrap font-mono">
            observed {formatAge(observation.age, observation.ageSeconds)} ago
          </span>
        )}
      </Meta>
    </div>
  );
}

export function HealthCell({ subject }: { subject: Subject }) {
  const reasons = visibleReasons(subject);
  return (
    <div className="flex flex-col gap-1">
      <HealthWord health={subject.health} />
      {reasons.length > 0 && (
        <ul className="flex flex-col gap-0.5">
          {reasons.map((reason, index) => (
            <li key={`${reason.category}-${index}`} className="flex items-start gap-1.5">
              <StateDot state={reason.state} />
              <span className="text-[11px] leading-tight text-muted-foreground">{reason.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Pair({ comparison }: { comparison: Comparison }) {
  const { field, declared, observed, verdict, source } = comparison;
  const differs = verdict === 'differs';
  const unknown = verdict === 'unknown';
  const verdictClass = differs ? 'text-contra' : unknown ? 'text-silent' : 'text-muted-foreground/70';
  return (
    <li
      data-verdict={verdict}
      className="flex flex-col border-l-2 border-l-transparent py-px pl-2"
    >
      <div className="flex items-start gap-x-2">
        <span className="w-[10rem] shrink-0 font-mono text-[11px] break-words text-muted-foreground">{field}</span>
        <span
          className={cn(
            'max-w-[14rem] shrink-0 font-mono text-[11px] break-words',
            declared === null ? 'text-muted-foreground/70 italic' : 'text-foreground/85',
          )}
          title={declared ?? undefined}
        >
          {declared ?? NOTHING_DECLARED}
        </span>
        <span aria-hidden="true" className="shrink-0 text-[11px] text-muted-foreground/50">
          →
        </span>
        <span
          className={cn(
            'max-w-[14rem] shrink-0 font-mono text-[11px] break-words',
            differs ? 'text-contra' : unknown ? 'text-muted-foreground italic' : 'text-foreground/70',
          )}
          title={observed ?? undefined}
        >
          {observed ?? NOT_OBSERVED}
        </span>
        <span className={cn('w-[3rem] shrink-0 font-mono text-[10px] tracking-wider uppercase', verdictClass)}>
          {verdict}
        </span>
      </div>
      {/* Where the observed side came from, said only where it matters: on a
          pair that disagrees, or on one nobody could look at. */}
      {(differs || unknown) && source && (
        <span className="font-mono text-[10px] break-all text-muted-foreground/70">source: {source}</span>
      )}
    </li>
  );
}

export function PairsCell({ subject }: { subject: Subject }) {
  if (subject.comparisons.length === 0) {
    // A target's declared-beside-observed pairs are not in this payload — the
    // projection carries a target's judgement as reasons instead. Saying so
    // is better than an empty cell that reads like "nothing to say".
    const empty = subject.kind === 'target' ? 'no pair in this payload' : NOTHING_DECLARED;
    return <span className="text-[11px] text-muted-foreground">{empty}</span>;
  }
  return (
    <ul className="flex flex-col">
      {subject.comparisons.map((comparison) => (
        <Pair key={comparison.field} comparison={comparison} />
      ))}
    </ul>
  );
}

/**
 * The observed side of a subject's lifecycle.
 *
 * `lifecycle.observed` is null for two different reasons, and the row must
 * not confuse them: a subject that declares nothing to observe (an app with
 * no unit), and a subject nobody could look at (a stack whose container is
 * gone, an app whose unit never answered). The pairs answer the same question
 * in words, so they are read for the answer.
 */
function observedWord(subject: Subject, lifecycle: Lifecycle): string | null {
  if (lifecycle.observed) return lifecycle.observed;
  const statePair = subject.comparisons.find((comparison) => comparison.field === 'state');
  if (statePair) return statePair.observed;
  const unitPair = subject.comparisons.find((comparison) => comparison.field.startsWith('unit '));
  if (unitPair) return unitPair.observed;
  return null;
}

export function StateCell({ subject }: { subject: Subject }) {
  const lifecycle = subject.lifecycle;
  if (lifecycle === null) {
    // A target has no lifecycle state. That is a fact about the kind, not a
    // collection that failed — so it does not read "not observed".
    return <span className="text-[11px] text-muted-foreground">no lifecycle state</span>;
  }
  const declared = lifecycle.declared ?? '—';
  const observed = observedWord(subject, lifecycle);
  const absence = observed === 'absent' || observed === 'unknown' || observed === null;
  return (
    <div className="flex flex-col gap-0.5">
      {lifecycle.dormant ? (
        <span className="inline-flex w-fit items-center rounded-sm border border-dashed border-muted-foreground/50 px-1.5 py-px font-mono text-[10px] tracking-wider text-foreground/90 uppercase">
          dormant
        </span>
      ) : (
        <span className={cn('font-mono text-xs', absence ? 'text-silent' : 'text-foreground/90')}>
          {observed ?? (subject.kind === 'app' ? 'no unit declared' : 'nothing to observe')}
        </span>
      )}
      <Meta className="font-mono">
        {observed === null ? (
          <>declared {declared}</>
        ) : (
          <>
            {declared} <span className="text-muted-foreground/50">→</span> {observed}
          </>
        )}
      </Meta>
      {lifecycle.source && (
        <Meta className="truncate" >
          <span title={lifecycle.source}>source: {lifecycle.source}</span>
        </Meta>
      )}
    </div>
  );
}

export function CostCell({ subject }: { subject: Subject }) {
  const cost = subject.cost;
  if (cost === null) {
    // Only a stack's disk is measured. For the other kinds the projection
    // holds no figure at all, and a smaller number would be a lie.
    return <span className="text-[11px] text-muted-foreground">not measured</span>;
  }
  const parts: Array<[string, number | null]> = [
    ['bind', cost.bindBytes],
    ['image', cost.imageBytes],
    ['layer', cost.layerBytes],
  ];
  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-baseline gap-1.5">
        {cost.complete ? (
          <>
            <span className="font-mono text-xs text-foreground">{formatBytes(cost.totalBytes)}</span>
            <span className="text-[11px] text-muted-foreground">disk</span>
          </>
        ) : (
          <>
            <span className="font-mono text-xs text-silent">incomplete</span>
            <span className="text-[11px] text-muted-foreground">disk — no total</span>
          </>
        )}
      </div>
      <Meta className="font-mono">
        {parts.map(([label, bytes], index) => (
          <span key={label}>
            {index > 0 && <span className="text-muted-foreground/50"> · </span>}
            <span className="text-muted-foreground/80">{label}</span>{' '}
            {bytes === null ? <span className="italic">not measured</span> : formatBytes(bytes)}
          </span>
        ))}
      </Meta>
      <Meta className="font-mono">
        <span className="text-muted-foreground/80">memory</span>{' '}
        {subject.memoryBytes === null ? (
          <span className="italic text-silent">{NOT_OBSERVED}</span>
        ) : (
          <>
            <span className="text-foreground/80">{formatBytes(subject.memoryBytes)}</span>{' '}
            <span className="text-muted-foreground/70">· point sample</span>
          </>
        )}
      </Meta>
    </div>
  );
}

export function CaptureCell({ subject }: { subject: Subject }) {
  const capture = subject.capture;
  if (capture === null) {
    return <span className="text-[11px] text-muted-foreground">{NOT_OBSERVED}</span>;
  }
  if (capture.shape === 'target') {
    const state = capture.state ?? 'unrecorded';
    const colour =
      state === 'ok' ? 'text-ok' : state === 'silent' ? 'text-silent' : 'text-muted-foreground';
    return (
      <div className="flex flex-col gap-0.5">
        <span className={cn('font-mono text-xs', colour)}>{state}</span>
        <Meta className="font-mono">
          {capture.lastSuccess ? `captured ${formatAge(capture.age, capture.ageSeconds)} ago` : 'never captured'}
        </Meta>
      </div>
    );
  }

  // A subject's captures: how many it declares, and whether the target was
  // actually given them. Zero declared is "nothing declared", not "0".
  if (capture.declared === 0) {
    return (
      <div className="flex flex-col gap-0.5">
        <span className="text-[11px] text-muted-foreground">{NOTHING_DECLARED}</span>
        <Meta className="font-mono">
          {capture.lastSuccess ? `captured ${formatAge(capture.age, capture.ageSeconds)} ago` : 'never captured'}
        </Meta>
      </div>
    );
  }
  if (!capture.scopeRead) {
    return (
      <div className="flex flex-col gap-0.5">
        <span className="font-mono text-xs text-silent">scope not read</span>
        <Meta className="font-mono">{capture.declared} declared</Meta>
      </div>
    );
  }
  const rendered = capture.rendered === true;
  return (
    <div className="flex flex-col gap-0.5">
      <span className={cn('font-mono text-xs', rendered ? 'text-foreground/90' : 'text-contra')}>
        {capture.declared} declared · {rendered ? 'rendered' : 'not rendered'}
      </span>
      <Meta className="font-mono">
        {capture.lastSuccess ? `captured ${formatAge(capture.age, capture.ageSeconds)} ago` : 'never captured'}
      </Meta>
    </div>
  );
}
