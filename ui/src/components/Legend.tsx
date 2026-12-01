import type { ReactNode } from 'react';
import type { Health, Risk } from '../types';
import { HEALTH_MEANING, RISK_MEANING } from '../format';

const HEALTH: Health[] = ['contradicted', 'silent', 'degraded', 'ok'];
const HEALTH_LABEL: Record<Health, string> = { contradicted: 'Contradicted', silent: 'Silent', degraded: 'Degraded', ok: 'OK' };
const RISK: Risk[] = ['customer', 'internal', 'scratch', 'external'];
const RISK_LABEL: Record<Risk, string> = { customer: 'Customer', internal: 'Internal', scratch: 'Scratch', external: 'External' };

export function Legend({ onClose }: { onClose: () => void }) {
  return (
    <div className="scrim" onClick={onClose} role="presentation">
      <div className="dialog" role="dialog" aria-modal="true" aria-label="Legend" onClick={(e) => e.stopPropagation()}>
        <h2>How to read this</h2>
        <p className="note" style={{ margin: 0, color: 'var(--ink-3)' }}>
          The console shows what the repository declares, what the snapshot recorded, and how old each is. Nothing here
          changes a target.
        </p>

        <div className="label" style={{ marginTop: 18 }}>
          Health — drift first, heartbeat second, probe third
        </div>
        <div className="legend-grid">
          {HEALTH.map((h) => (
            <Row key={h} left={<span className={`sample-ring health-${h}`}><span className={`hw hc-${h}`}>{HEALTH_LABEL[h]}</span></span>} text={HEALTH_MEANING[h]} />
          ))}
        </div>

        <div className="label">Risk class — shape and band, not colour</div>
        <div className="legend-grid">
          {RISK.map((r) => (
            <Row key={r} left={<span className={`sample-node risk-${r}`}><span className="node-band">{RISK_LABEL[r]}</span></span>} text={RISK_MEANING[r]} />
          ))}
        </div>

        <div className="label">Edges</div>
        <div className="legend-grid">
          <Row left={<svg width="96" height="10" aria-hidden="true"><line x1="0" y1="5" x2="96" y2="5" stroke="#8d96a6" strokeWidth="1.5" /></svg>} text="routes — internet to a target, with the declared host count" />
          <Row left={<svg width="96" height="10" aria-hidden="true"><line x1="0" y1="5" x2="96" y2="5" stroke="#6b7383" strokeWidth="1.5" strokeDasharray="7 5" /></svg>} text="capture — a target’s declared captures into the repository" />
          <Row left={<svg width="96" height="10" aria-hidden="true"><line x1="0" y1="5" x2="96" y2="5" stroke="#5fbdb4" strokeWidth="2" strokeDasharray="2 4" strokeLinecap="round" /></svg>} text="mirror — restic copy to the LAN cache. A cache, not a copy." />
        </div>

        <div className="label">Ages</div>
        <p className="note" style={{ margin: '6px 0 16px' }}>
          Every age is printed on the panel it describes. Snapshots past 24 h are stale; backup ages past the drift limit
          of 36 h are silent; route probes are stale after 10 min; push heartbeats after their own window. A banner
          names anything stale, and it cannot be dismissed.
        </p>

        <div className="label">Keys</div>
        <div className="keys" style={{ marginTop: 8 }}>
          <span><kbd>j</kbd> <kbd>k</kbd></span><span>next / previous node</span>
          <span><kbd>enter</kbd></span><span>open the node’s detail</span>
          <span><kbd>esc</kbd></span><span>close detail, then this legend</span>
          <span><kbd>?</kbd></span><span>this legend</span>
        </div>
      </div>
    </div>
  );
}

function Row({ left, text }: { left: ReactNode; text: string }) {
  return (
    <>
      <div className="sample">{left}</div>
      <p>{text}</p>
    </>
  );
}
