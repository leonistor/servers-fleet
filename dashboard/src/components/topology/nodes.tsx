import type { Node, NodeProps } from 'flowinger';
import { cn } from 'cn';
import { HealthWord, healthRuleClass } from '@/components/subjects/HealthWord';
import { formatAge } from '@/subjects';
import type { TopologyItem } from './graph';

export interface TopologyNodeData extends Record<string, unknown> {
  item: TopologyItem;
}

// Risk is a frame and a band, never a hue shared with health (the console's
// rule): the customer's band is the paper-white one, an internal target a grey
// band, a scratch target no fill at all, and an external no health of its own.
function riskBand(risk: string | null, mirror: boolean): { className: string; label: string } {
  if (mirror) return { className: 'bg-mirror/15 text-mirror border-b border-mirror/40', label: 'mirror' };
  switch (risk) {
    case 'customer':
      return { className: 'bg-foreground text-background', label: 'customer' };
    case 'internal':
      return { className: 'bg-foreground/12 text-foreground/75', label: 'internal' };
    case 'scratch':
      return {
        className: 'border-y border-dashed border-foreground/25 text-muted-foreground',
        label: 'scratch',
      };
    default:
      return { className: 'text-muted-foreground', label: risk ?? 'external' };
  }
}

export function TargetNode({ data }: NodeProps<Node<TopologyNodeData>>) {
  const item = data.item;
  const node = item.node;
  const band = riskBand(item.risk, item.mirror);
  const reason = node?.reasons[0]?.detail ?? null;
  return (
    <div
      className={cn(
        'flex h-full w-full flex-col overflow-hidden rounded-lg border border-border bg-card',
        healthRuleClass(item.health ?? 'unknown'),
      )}
      title={item.role ?? item.name}
    >
      <div className={cn('flex h-[15px] shrink-0 items-center px-2 text-[9px] font-medium tracking-wider uppercase', band.className)}>
        {band.label}
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-0.5 px-2.5 py-1.5">
        <span className="truncate font-mono text-[12px] text-foreground">{item.name}</span>
        <HealthWord health={item.health ?? 'not measured'} />
        <span className="truncate text-[10px] leading-tight text-muted-foreground">
          {reason ?? item.role ?? ''}
        </span>
        <span className="truncate font-mono text-[10px] leading-tight text-muted-foreground/75">
          routes {node?.routes ?? 0} · capture {node?.captureState ?? '—'}{' '}
          {formatAge(node?.captureAge ?? null, node?.captureAgeSeconds ?? null)} · seen{' '}
          {formatAge(node?.observationAge ?? null, node?.observationAgeSeconds ?? null)}
        </span>
      </div>
    </div>
  );
}

export function SubjectNode({ data }: NodeProps<Node<TopologyNodeData>>) {
  const item = data.item;
  return (
    <div
      className={cn(
        'flex h-full w-full flex-col justify-center gap-1 rounded-lg border border-border bg-card px-2.5 py-1.5',
        healthRuleClass(item.health ?? 'unknown'),
      )}
      title={`${item.subjectKind} ${item.name} — runs on ${item.runsOn}`}
    >
      <div className="flex items-center gap-1.5">
        <span className="shrink-0 rounded-sm border border-border px-1 font-mono text-[9px] tracking-wider text-muted-foreground uppercase">
          {item.subjectKind}
        </span>
        <span className="truncate font-mono text-[11px] text-foreground">{item.name}</span>
      </div>
      <HealthWord health={item.health ?? 'not measured'} />
    </div>
  );
}

export function ExternalNode({ data }: NodeProps<Node<TopologyNodeData>>) {
  const item = data.item;
  return (
    <div
      className="flex h-full w-full flex-col justify-center gap-1 rounded-lg border border-dotted border-border/70 bg-card/50 px-2.5 py-1.5"
      title={item.role ?? item.name}
    >
      <div className="flex items-center gap-1.5">
        <span className="shrink-0 rounded-sm border border-border px-1 font-mono text-[9px] tracking-wider text-muted-foreground uppercase">
          external
        </span>
        <span className="truncate font-mono text-[11px] text-foreground">{item.name}</span>
      </div>
      <span className="truncate text-[10px] leading-tight text-muted-foreground">
        {item.measured ? (item.role ?? '') : 'not measured'}
      </span>
    </div>
  );
}

// Declared outside the component so the renderer never sees a new object.
export const nodeTypes = {
  target: TargetNode,
  subject: SubjectNode,
  external: ExternalNode,
};
