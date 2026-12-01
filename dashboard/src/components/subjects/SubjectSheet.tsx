import { Badge } from '@/components/reui/badge';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { cn } from 'cn';
import {
  formatAge,
  formatBytes,
  visibleReasons,
  type Subject,
} from '@/subjects';
import { HealthWord, StateDot } from './HealthWord';
import { NOTHING_DECLARED, NOT_OBSERVED } from './cells';

/** How wide the sheet is at its widest — the canvas frames the graph clear of it. */
export const SHEET_WIDTH = 768;

/**
 * One subject, in full.
 *
 * The grid is an index: it clips, and a long value is one hover away. The
 * sheet is the answer — every pair with both sides and its verdict, the
 * lifecycle and where that state came from, the cost parts, the memory figure
 * as the point sample it is, the capture record, the reasons, and the runbook
 * path the subject owns.
 *
 * It reads, and it offers nothing. A sheet is a place to look, not a place to
 * act: there is no control here that changes the subject.
 */
export function SubjectSheet({
  subject,
  open,
  onOpenChange,
}: {
  subject: Subject | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        // The registry's own width (`sm:max-w-sm`, behind a data-variant) is more
        // specific than a plain `sm:max-w-*`, so the modifier has to match it for
        // the sheet to be wide enough to hold a long value whole.
        className="w-full gap-0 p-0 data-[side=right]:sm:max-w-[48rem]"
      >
        {subject === null ? (
          <MissingSubject />
        ) : (
          <SubjectDetail subject={subject} />
        )}
      </SheetContent>
    </Sheet>
  );
}

function MissingSubject() {
  return (
    <div className="flex h-full flex-col gap-3 p-6">
      <SheetHeader>
        <SheetTitle>No subject at this address</SheetTitle>
        <SheetDescription>
          The address names a subject this payload does not hold. It may have been retired, or the link
          may be from another fleet.
        </SheetDescription>
      </SheetHeader>
    </div>
  );
}

function SubjectDetail({ subject }: { subject: Subject }) {
  const reasons = visibleReasons(subject);
  return (
    <>
      <SheetHeader className="gap-2 border-b border-border p-5 pb-4">
        <div className="flex items-center gap-2">
          <Badge variant="outline" size="sm" className="font-mono text-[10px] tracking-wide text-muted-foreground">
            {subject.kind}
          </Badge>
          <HealthWord health={subject.health} />
        </div>
        <SheetTitle className="text-base">{subject.name}</SheetTitle>
        <SheetDescription className="font-mono text-[11px]">
          {subject.target !== subject.name && <>on {subject.target} · </>}
          {subject.observation === null ? (
            <span className="text-silent">{NOT_OBSERVED}</span>
          ) : (
            <>observed {formatAge(subject.observation.age, subject.observation.ageSeconds)} ago</>
          )}
        </SheetDescription>
      </SheetHeader>

      <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto p-5">
        <Pairs subject={subject} />
        <State subject={subject} />
        <Cost subject={subject} />
        <Capture subject={subject} />
        <Observation subject={subject} />
        <Reasons reasons={reasons} />
        <Runbook subject={subject} />
      </div>
    </>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-[10px] font-medium tracking-wider text-muted-foreground uppercase">{title}</h3>
      {children}
    </section>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <span className="text-muted-foreground/80">{children}</span>;
}

function Pairs({ subject }: { subject: Subject }) {
  return (
    <Section title="Declared beside observed">
      {subject.comparisons.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          {subject.kind === 'target'
            ? 'no pair in this payload — a target is judged by its reasons'
            : NOTHING_DECLARED}
        </p>
      ) : (
        <table className="w-full border-separate border-spacing-0 text-left">
          <thead>
            <tr className="text-[10px] tracking-wider text-muted-foreground uppercase">
              <th className="w-[13rem] py-1 pr-2 font-normal">field</th>
              <th className="w-[14rem] py-1 pr-2 font-normal">declared</th>
              <th className="w-[14rem] py-1 pr-2 font-normal">observed</th>
              <th className="py-1 font-normal">verdict</th>
            </tr>
          </thead>
          <tbody>
            {subject.comparisons.map((comparison) => {
              const differs = comparison.verdict === 'differs';
              const unknown = comparison.verdict === 'unknown';
              return (
                <tr key={comparison.field} data-verdict={comparison.verdict} className="align-top">
                  <td
                    data-verdict={comparison.verdict}
                    className="py-1 pr-2 font-mono text-[11px] break-all text-muted-foreground"
                  >
                    {comparison.field}
                  </td>
                  <td
                    className={cn(
                      'py-1 pr-2 font-mono text-[11px] break-all',
                      comparison.declared === null ? 'text-muted-foreground/70 italic' : 'text-foreground/85',
                    )}
                  >
                    {comparison.declared ?? NOTHING_DECLARED}
                  </td>
                  <td
                    className={cn(
                      'py-1 pr-2 font-mono text-[11px] break-all',
                      differs
                        ? 'text-contra'
                        : unknown
                          ? 'text-muted-foreground italic'
                          : 'text-foreground/70',
                    )}
                  >
                    {comparison.observed ?? NOT_OBSERVED}
                  </td>
                  <td
                    className={cn(
                      'py-1 font-mono text-[10px] tracking-wider uppercase',
                      differs ? 'text-contra' : unknown ? 'text-silent' : 'text-muted-foreground/70',
                    )}
                  >
                    {comparison.verdict}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {subject.comparisons.length > 0 && (
        <p className="text-[10px] leading-tight text-muted-foreground/70">
          A pair marked <span className="text-silent">unknown</span> was never looked at; one marked{' '}
          <span className="text-contra">differs</span> was looked at and did not agree.
        </p>
      )}
    </Section>
  );
}

function State({ subject }: { subject: Subject }) {
  const lifecycle = subject.lifecycle;
  return (
    <Section title="State">
      {lifecycle === null ? (
        <p className="text-[11px] text-muted-foreground">
          no lifecycle state — a {subject.kind} declares none
        </p>
      ) : (
        <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[11px]">
          <dt>
            <Label>declared</Label>
          </dt>
          <dd className="font-mono text-foreground/85">{lifecycle.declared ?? '—'}</dd>
          <dt>
            <Label>observed</Label>
          </dt>
          <dd className="font-mono text-foreground/85">{lifecycle.observed ?? NOT_OBSERVED}</dd>
          <dt>
            <Label>dormant</Label>
          </dt>
          <dd className="font-mono text-foreground/85">{lifecycle.dormant ? 'yes' : 'no'}</dd>
          <dt>
            <Label>source</Label>
          </dt>
          <dd className="font-mono break-all text-foreground/85">{lifecycle.source ?? '—'}</dd>
        </dl>
      )}
    </Section>
  );
}

function Cost({ subject }: { subject: Subject }) {
  const cost = subject.cost;
  if (cost === null) {
    return (
      <Section title="Cost">
        <p className="text-[11px] text-muted-foreground">not measured — only a stack&rsquo;s disk is measured</p>
      </Section>
    );
  }
  const parts: Array<[string, number | null]> = [
    ['bind', cost.bindBytes],
    ['image', cost.imageBytes],
    ['layer', cost.layerBytes],
  ];
  return (
    <Section title="Cost">
      <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[11px]">
        <dt>
          <Label>disk</Label>
        </dt>
        <dd className="font-mono text-foreground/85">
          {cost.complete ? (
            <>{formatBytes(cost.totalBytes)}</>
          ) : (
            <span className="text-silent">incomplete — no total</span>
          )}
        </dd>
        {parts.map(([label, bytes]) => (
          <span key={label} className="contents">
            <dt>
              <Label>{label}</Label>
            </dt>
            <dd className="font-mono text-foreground/85">
              {bytes === null ? <span className="italic text-muted-foreground">not measured</span> : formatBytes(bytes)}
            </dd>
          </span>
        ))}
        <dt>
          <Label>memory</Label>
        </dt>
        <dd className="font-mono text-foreground/85">
          {subject.memoryBytes === null ? (
            <span className="italic text-silent">{NOT_OBSERVED}</span>
          ) : (
            <>
              {formatBytes(subject.memoryBytes)}{' '}
              <span className="text-muted-foreground/70">· point sample</span>
            </>
          )}
        </dd>
      </dl>
      {cost.note && <p className="text-[10px] leading-tight text-muted-foreground/70">{cost.note}</p>}
    </Section>
  );
}

function Capture({ subject }: { subject: Subject }) {
  const capture = subject.capture;
  if (capture === null) {
    return (
      <Section title="Capture">
        <p className="text-[11px] text-muted-foreground">{NOT_OBSERVED}</p>
      </Section>
    );
  }
  if (capture.shape === 'target') {
    return (
      <Section title="Capture">
        <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[11px]">
          <dt>
            <Label>state</Label>
          </dt>
          <dd className={cn('font-mono', capture.state === 'ok' ? 'text-ok' : 'text-silent')}>
            {capture.state ?? 'unrecorded'}
          </dd>
          <dt>
            <Label>last success</Label>
          </dt>
          <dd className="font-mono text-foreground/85">
            {capture.lastSuccess
              ? `${formatAge(capture.age, capture.ageSeconds)} ago`
              : 'never captured'}
          </dd>
          <dt>
            <Label>limit</Label>
          </dt>
          <dd className="font-mono text-foreground/85">
            {capture.limitHours === null ? '—' : `${capture.limitHours}h`}
          </dd>
        </dl>
      </Section>
    );
  }
  return (
    <Section title="Capture">
      <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[11px]">
        <dt>
          <Label>declared</Label>
        </dt>
        <dd className="font-mono text-foreground/85">
          {capture.declared === 0 ? <span className="text-muted-foreground">{NOTHING_DECLARED}</span> : capture.declared}
        </dd>
        <dt>
          <Label>rendered</Label>
        </dt>
        <dd className="font-mono">
          {!capture.scopeRead ? (
            <span className="text-silent">scope not read</span>
          ) : capture.rendered === true ? (
            <span className="text-foreground/85">rendered</span>
          ) : (
            <span className="text-contra">not rendered</span>
          )}
        </dd>
        <dt>
          <Label>last success</Label>
        </dt>
        <dd className="font-mono text-foreground/85">
          {capture.lastSuccess ? `${formatAge(capture.age, capture.ageSeconds)} ago` : 'never captured'}
        </dd>
      </dl>
    </Section>
  );
}

function Observation({ subject }: { subject: Subject }) {
  const observation = subject.observation;
  if (observation === null) {
    return (
      <Section title="Observation">
        <p className="text-[11px] text-silent">{NOT_OBSERVED}</p>
      </Section>
    );
  }
  return (
    <Section title="Observation">
      <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[11px]">
        <dt>
          <Label>collected</Label>
        </dt>
        <dd className="font-mono break-all text-foreground/85">{observation.collectedAt ?? '—'}</dd>
        <dt>
          <Label>age</Label>
        </dt>
        <dd className="font-mono text-foreground/85">
          {formatAge(observation.age, observation.ageSeconds)} ago
        </dd>
        {observation.dockerRead !== null && (
          <>
            <dt>
              <Label>containers</Label>
            </dt>
            <dd
              className={cn(
                'font-mono',
                observation.dockerRead === 'read'
                  ? 'text-foreground/85'
                  : observation.dockerRead === 'absent'
                    ? 'text-contra'
                    : 'text-silent',
              )}
            >
              {observation.dockerRead}
            </dd>
          </>
        )}
      </dl>
    </Section>
  );
}

function Reasons({ reasons }: { reasons: ReturnType<typeof visibleReasons> }) {
  return (
    <Section title="Why">
      {reasons.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          nothing to say — the declaration and the observation agree
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {reasons.map((reason, index) => (
            <li key={`${reason.category}-${index}`} className="flex items-start gap-2 text-[11px]">
              <StateDot state={reason.state} />
              <span className="leading-tight text-muted-foreground">{reason.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Runbook({ subject }: { subject: Subject }) {
  return (
    <Section title="Runbook">
      {subject.runbook === null ? (
        <p className="text-[11px] text-muted-foreground">no runbook path</p>
      ) : (
        <p className="font-mono text-[11px] break-all text-foreground/85">{subject.runbook}</p>
      )}
    </Section>
  );
}
