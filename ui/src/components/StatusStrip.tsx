import type { FleetNode, FleetPayload, PushStatus, RouteStatus } from '../types';
import { ageText, pushWord, utcStamp } from '../format';
import type { Source } from '../data';

const PUSH_ORDER = ['backup', 'host', 'security'];

function routeTone(r: RouteStatus): 'ok' | 'bad' | 'stale' | 'unknown' {
  if (r.state === 'ok' && r.success !== false) return 'ok';
  if (r.state === 'stale') return 'stale';
  // `absent` is the prober's "never seen this hostname" state, not a failure: it
  // reads as the console's "no probe", muted, and the healthy count excludes it.
  if (r.state === 'absent') return 'unknown';
  return 'bad';
}

// One line per declared host. A host with no probe reads "no probe"; an unreadable
// prober reads "unknown". Neither is ever shown as "no routes declared".
function DeclaredRoute({ host, probe, unreadable }: { host: string; probe: RouteStatus | undefined; unreadable: boolean }) {
  if (unreadable) {
    return (
      <div className="probe">
        <span className="n">{host}</span>
        <span className="s unknown">unknown</span>
        <span className="a">—</span>
      </div>
    );
  }
  if (!probe) {
    return (
      <div className="probe">
        <span className="n">{host}</span>
        <span className="s unknown">no probe</span>
        <span className="a">—</span>
      </div>
    );
  }
  return <RouteProbe r={probe} unreadable={false} />;
}

function RouteProbe({ r, unreadable }: { r: RouteStatus; unreadable: boolean }) {
  const tone = unreadable ? 'unknown' : routeTone(r);
  // A probe whose state says ok but whose own success flag says otherwise is not ok:
  // the flag is the answer, and the word must not fall back to the state.
  const word = unreadable
    ? 'unknown'
    : tone === 'ok'
      ? 'ok'
      : tone === 'stale'
        ? 'stale'
        : tone === 'unknown'
          ? 'no probe'
          : r.state === 'ok'
            ? 'failed'
            : (r.state || 'failed');
  return (
    <div className="probe" title={r.last_result ?? undefined}>
      <span className="n">{r.name}</span>
      <span className={`s ${tone}`}>{word}</span>
      <span className="a">{unreadable ? '—' : ageText(r.age, r.age_seconds)}</span>
    </div>
  );
}

// On a copy, an age is as of the copy, not now; the word names which copy.
const since = (source: Source) => (source === 'bundle' ? 'at export' : source === 'mock' ? 'at sample' : 'ago');

function PushCell({ push, unreadable, source }: { push: PushStatus | undefined; unreadable: boolean; source: Source }) {
  if (unreadable) {
    return (
      <div className="push-cell unknown">
        <span className="w">unknown</span>
        <span className="t">prober unreadable</span>
      </div>
    );
  }
  if (!push) {
    return (
      <div className="push-cell unknown">
        <span className="w">not reported</span>
      </div>
    );
  }
  if (push.state === 'absent') {
    return (
      <div className="push-cell absent">
        <span className="w">never arrived</span>
      </div>
    );
  }
  const tone = push.state === 'ok' ? 'ok' : push.state === 'stale' ? 'stale' : 'failed';
  return (
    <div className={`push-cell ${tone}`} title={push.last_result ?? undefined}>
      <span className="w">{pushWord(push.state)}</span>
      <span className="t">
        {ageText(push.age, push.age_seconds)} {since(source)}{push.success === false ? ' · last report failed' : ''}
      </span>
    </div>
  );
}

interface Props {
  payload: FleetPayload;
  onSelect: (target: string) => void;
  /** A bundle or sample: the probes are a copy, so their ages are as of the copy. */
  source: Source;
}

export function StatusStrip({ payload, onSelect, source }: Props) {
  const st = payload.freshness.sources.statuses;
  const unreadable = st.state === 'unreadable';
  const targets: FleetNode[] = payload.nodes.filter((n) => !n.external);
  const routeCount = targets.reduce((sum, n) => sum + n.routes.length, 0);

  const head = unreadable
    ? `Prober unreadable${st.error ? `: ${st.error}` : ''}`
    : source !== 'live'
      ? `Probes as they stood at ${utcStamp(st.fetched_at)}; ages are as of that moment`
      : `Fetched ${ageText(st.age, st.age_seconds)} ago${st.fetched_at ? ` · ${utcStamp(st.fetched_at)}` : ''}`;

  return (
    <section className="strip" aria-label="Route probes and push heartbeats">
      <div className="strip-block">
        <div className="strip-head">
          <h2>Route probes · {routeCount} declared</h2>
          <span className="asof" style={unreadable ? { color: 'var(--contra)' } : undefined}>
            {head}
          </span>
        </div>
        <div className="strip-cols">
          {targets.map((n) => (
            <div className="strip-col" key={n.target}>
              <h4>
                <button
                  type="button"
                  className="linkish"
                  onClick={() => onSelect(n.target)}
                  style={{ all: 'unset', cursor: 'pointer' }}
                >
                  {n.target}
                </button>
              </h4>
              {n.routes.length === 0 ? (
                <div className="probe">
                  <span className="n muted">no routes declared</span>
                </div>
              ) : (
                n.routes.map((host) => (
                  <DeclaredRoute
                    key={host}
                    host={host}
                    probe={n.statuses.routes.find((r) => r.name === host)}
                    unreadable={unreadable}
                  />
                ))
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="strip-block">
        <div className="strip-head">
          <h2>Push heartbeats</h2>
          <span className="asof muted">absent = nothing has ever arrived</span>
        </div>
        <div className="push-grid">
          <div className="hd">Target</div>
          {PUSH_ORDER.map((p) => (
            <div className="hd" key={p}>
              {p}
            </div>
          ))}
          {targets.map((n) => (
            <Row key={n.target} node={n} unreadable={unreadable} source={source} onSelect={onSelect} />
          ))}
        </div>
      </div>
    </section>
  );
}

function Row({ node, unreadable, source, onSelect }: { node: FleetNode; unreadable: boolean; source: Source; onSelect: (t: string) => void }) {
  return (
    <>
      <div>
        <button
          type="button"
          onClick={() => onSelect(node.target)}
          className="tg"
          style={{ all: 'unset', cursor: 'pointer', font: '600 11px/1.2 var(--mono)', color: 'var(--ink)' }}
        >
          {node.target}
        </button>
      </div>
      {PUSH_ORDER.map((name) => (
        <div key={name}>
          <PushCell push={node.statuses.pushes.find((p) => p.name === name)} unreadable={unreadable} source={source} />
        </div>
      ))}
    </>
  );
}
