import { Handle, Position, type NodeProps, type Node } from '@xyflow/react';
import type { MachineData } from '../graph';
import { ageText, healthRank } from '../format';
import type { FleetNode, Health, Risk } from '../types';

const RISK_LABEL: Record<Risk, string> = {
  customer: 'Customer',
  internal: 'Internal',
  scratch: 'Scratch',
  external: 'External',
};

const HEALTH_WORD: Record<Health, string> = {
  contradicted: 'Contradicted',
  silent: 'Silent',
  degraded: 'Degraded',
  ok: 'OK',
};

export function topReason(n: FleetNode): string | null {
  if (n.reasons.length === 0) return null;
  const sorted = [...n.reasons].sort((a, b) => healthRank(a.state) - healthRank(b.state));
  return sorted[0].detail;
}

export function machineLabel(n: FleetNode): string {
  return `${n.target}, ${RISK_LABEL[n.risk]} risk, health ${n.health ? HEALTH_WORD[n.health] : 'not measured'}`;
}

export function MachineNode({ data }: NodeProps<Node<MachineData>>) {
  const n = data.node;
  const snapshotAge = n.observation.collected_at ? ageText(n.observation.age, n.observation.age_seconds) : 'none';
  const reason = topReason(n);

  return (
    <div
      className={`target risk-${n.risk} health-${n.health ?? 'unmeasured'} ${data.selected ? 'is-selected' : ''}`}
      role="button"
      tabIndex={0}
      aria-label={machineLabel(n)}
      aria-pressed={data.selected}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} style={{ opacity: 0 }} />
      <div className="node-band">
        <span>{RISK_LABEL[n.risk]}</span>
        {n.mirror && <span className="mirror-tag">cache, not a copy</span>}
      </div>
      <div className="node-body">
        <div className="node-name" title={n.target}>
          {n.target}
        </div>
        <div className="health-word">
          <i aria-hidden="true" />
          {n.health ? HEALTH_WORD[n.health] : 'Not measured'}
          {n.findings.total > 0 && <span className="muted"> · {n.findings.total} drift</span>}
        </div>
        <div className="reason-line" title={reason ?? undefined}>
          {reason ?? 'no reasons recorded'}
        </div>
        {n.backup && (
          <div className="backup-sides" title="Two sides: the last capture of any kind, and the timer.">
            <span>
              capture <b className={n.backup.state === 'ok' ? 'hc-ok' : 'hc-silent'}>{n.backup.state}</b>{' '}
              {ageText(n.backup.age, n.backup.age_seconds)}
            </span>
            <span>
              timer <b className={n.backup.scheduled_state === 'ok' ? 'hc-ok' : 'hc-silent'}>{n.backup.scheduled_state}</b>{' '}
              {ageText(n.backup.scheduled_age, n.backup.scheduled_age_seconds)}
            </span>
          </div>
        )}
        <dl className="node-facts">
          <div>
            <dt>routes</dt>
            <dd>{n.routes.length}</dd>
          </div>
          <div>
            <dt>drift</dt>
            <dd>{n.findings.total}</dd>
          </div>
          <div>
            <dt>snapshot</dt>
            <dd>{snapshotAge}</dd>
          </div>
        </dl>
      </div>
      <Handle type="source" position={Position.Right} isConnectable={false} style={{ opacity: 0 }} />
    </div>
  );
}

export function ExternalNode({ data }: NodeProps<Node<MachineData>>) {
  const n = data.node;
  return (
    <div
      className={`external risk-external ${data.selected ? 'is-selected' : ''}`}
      role="button"
      tabIndex={0}
      aria-label={`${n.target}, external endpoint`}
      aria-pressed={data.selected}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} style={{ opacity: 0 }} />
      <div className="node-band">
        <span>External</span>
      </div>
      <div className="node-body">
        <div className="node-name">{n.target}</div>
        {n.measured && n.health ? (
          <div className={`health-word hc-${n.health}`}>
            <i aria-hidden="true" />
            {HEALTH_WORD[n.health]}
          </div>
        ) : (
          <div className="health-word health-unmeasured">
            <i aria-hidden="true" style={{ background: 'transparent', border: '1px dotted currentColor' }} />
            not measured
          </div>
        )}
        <div className="reason-line">{n.resources ?? n.role}</div>
      </div>
      <Handle type="source" position={Position.Right} isConnectable={false} style={{ opacity: 0 }} />
    </div>
  );
}
