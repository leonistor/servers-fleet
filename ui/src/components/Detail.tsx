import type { ReactNode } from 'react';
import type { Source } from '../data';
import type { DeploymentDetail, FleetNode, FleetPayload, NodeDetail, Reason, Risk, RouteStatus, SecretRow } from '../types';
import { ageText, healthRank, nextDue, pushWord, utcStamp } from '../format';

const HEALTH_WORD = { contradicted: 'Contradicted', silent: 'Silent', degraded: 'Degraded', ok: 'OK' } as const;

const RISK_RULE: Record<Risk, string> = {
  customer: 'Changes need explicit approval in words. A plan is not approval. Silence and reactions are not approval.',
  internal: 'Changes come from reviewed deploy files. Canary on one target first, then the rest.',
  scratch: 'Disposable. Execute freely; a rebuild is the recovery.',
  external: 'Not a target. Nothing here can be changed from the console.',
};

// ---- small pieces ----

function Section({ title, asof, children }: { title: string; asof?: ReactNode; children: ReactNode }) {
  return (
    <section className="section">
      <div className="section-head">
        <h3>{title}</h3>
        {asof && <span className="asof">{asof}</span>}
      </div>
      {children}
    </section>
  );
}

type Tone = 'match' | 'differs' | 'unknown' | 'note-warn';

function Verdict({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`verdict ${tone}`}>{children}</span>;
}

function Callout({ kind, title, children }: { kind?: 'warn'; title: string; children: ReactNode }) {
  return (
    <div className={`callout ${kind ?? ''}`} role={kind === 'warn' ? 'note' : undefined}>
      <strong>{title}</strong>
      {children}
    </div>
  );
}

// The one place that words a snapshot's age. Callers pass a heading, never a prefix.
function snapshotAsof(collected: string | null | undefined, age: string | null | undefined, secs: number | null | undefined) {
  if (!collected) return <>no snapshot collected</>;
  return (
    <>
      snapshot {ageText(age, secs)} old · {utcStamp(collected)}
    </>
  );
}

function fmtBytes(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KiB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MiB`;
  return `${(n / 1024 ** 3).toFixed(2)} GiB`;
}

// A mode such as "644" is readable by every local account when the last digit
// grants read to others (4, 5, 6, 7).
function worldReadable(mode: string | null | undefined): boolean {
  if (!mode) return false;
  return ['4', '5', '6', '7'].includes(mode.slice(-1));
}

const LOOPBACK = /^(127\.|::1$|127\.0\.0\.)/;
const WILDCARD = new Set(['0.0.0.0', '::', '*']);
const EXPECTED_PUBLIC = new Set([22, 80, 443]);

function unitVerdict(unit: string | null, observed: string | null | undefined): { tone: Tone; word: string } {
  if (!unit) return { tone: 'unknown', word: 'no unit · static' };
  if (observed == null) return { tone: 'unknown', word: 'not observed' };
  if (observed === 'active') return { tone: 'match', word: 'as declared' };
  return { tone: 'differs', word: `${observed}, not active` };
}

function modeVerdict(declared: string, observed: string | null): { tone: Tone; word: string } {
  if (observed == null) return { tone: 'unknown', word: 'not observed' };
  if (observed === declared) return { tone: 'match', word: 'matches' };
  return { tone: 'differs', word: 'differs' };
}

interface CaptureRow {
  path: string;
  kind: string;
  scope: string;
  owners: string[];
  result: string;
}

function collectCaptures(detail: NodeDetail): CaptureRow[] {
  const rows = new Map<string, CaptureRow>();
  const result = detail.backup?.scheduled?.last_result ?? '—';
  for (const d of detail.deployments) {
    for (const c of d.captures) {
      const row = rows.get(c.path) ?? { path: c.path, kind: c.kind, scope: 'deployment', owners: [], result };
      if (!row.owners.includes(d.name)) row.owners.push(d.name);
      rows.set(c.path, row);
    }
  }
  for (const c of detail.captures) {
    rows.set(c.path, { path: c.path, kind: c.kind, scope: c.scope, owners: [c.owner], result });
  }
  return [...rows.values()];
}

// ---- main ----

interface Props {
  node: FleetNode;
  now: number;
  payload: FleetPayload;
  detail: NodeDetail | null;
  detailError: string | null;
  detailLoading: boolean;
  source: Source;
}

export function Detail({ node, now, payload, detail, detailError, detailLoading, source }: Props) {
  const n = node;
  const statusAsof = payload.freshness.sources.statuses;
  const reasons = [...n.reasons].sort((a, b) => healthRank(a.state) - healthRank(b.state));

  return (
    <>
      <div className="drawer-body">
        {n.risk === 'customer' ? (
          <div style={{ padding: '14px 18px 0' }}>
            <Callout title="Customer target · approval in words">
              This is the paying customer’s live site. Nothing changes here without your explicit approval, stated in
              words. Silence is not approval, a plan is not approval, and each new plan needs its own.
            </Callout>
          </div>
        ) : (
          !n.external && <p className="note" style={{ padding: '14px 18px 0', margin: 0 }}>{RISK_RULE[n.risk]}</p>
        )}

        {n.external ? (
          <ExternalBody node={n} payload={payload} />
        ) : (
          <>
            {detailLoading && <div className="detail-status">Loading declared and observed detail…</div>}
            {detailError && (
              <div className="detail-status err">
                Detail unavailable: {detailError}. The health and reasons below still come from the fleet payload.
              </div>
            )}

            {detail && <Disagreement node={n} detail={detail} />}

            <Section
              title="Health"
              asof={snapshotAsof(n.observation.collected_at, n.observation.age, n.observation.age_seconds)}
            >
              {n.health ? (
                <>
                  <div className={`hw hc-${n.health} hw-line`}>{HEALTH_WORD[n.health]}</div>
                  <p className="note">
                    {n.health === 'ok' && 'Nothing drift can see is wrong, and nothing is pending.'}
                    {n.health === 'contradicted' &&
                      'The observation disagrees with the declaration. A contradiction outranks a healthy backup.'}
                    {n.health === 'silent' && 'Something that should have reported did not. The absence is the signal.'}
                    {n.health === 'degraded' && 'Nothing is wrong yet; something has a clock on it.'}
                  </p>
                </>
              ) : (
                <p className="note">Not measured.</p>
              )}
              {reasons.length === 0 ? (
                <p className="note muted">No reasons recorded.</p>
              ) : (
                reasons.map((r, i) => <ReasonRow key={i} r={r} />)
              )}
            </Section>

            {detail && <DeclaredVsObserved detail={detail} node={n} statuses={statusAsof} frozen={source !== 'live'} copyWord={source === 'bundle' ? 'export' : 'sample'} />}

            {detail && <HostObserved detail={detail} />}

            {detail && <BackupHistory node={n} detail={detail} now={now} />}

            {!detail && !detailLoading && !detailError && (
              <div className="detail-status">
                No detail for this target in {source === 'live' ? 'the live service' : source === 'bundle' ? 'the exported bundle' : 'the sample'}.
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}

function ReasonRow({ r }: { r: Reason }) {
  return (
    <div className="reason-row">
      <span className={`cat hc-${r.state}`}>
        {HEALTH_WORD[r.state]}
      </span>
      <span className="cat">{r.category}</span>
      <span className="detail">{r.detail}</span>
    </div>
  );
}

// The two endpoints must agree on health. They do; this only fires if one of them
// is wrong, and then it says which one the ring used. Never pick silently.
function Disagreement({ node, detail }: { node: FleetNode; detail: NodeDetail }) {
  if (detail.health === node.health) return null;
  return (
    <div style={{ padding: '14px 18px 0' }}>
      <Callout kind="warn" title="The two payloads disagree on health">
        /api/fleet says {node.health ?? 'not measured'}; /api/nodes says {detail.health}. The ring here comes from
        /api/fleet. A difference is a projection bug, not two answers.
      </Callout>
    </div>
  );
}

function DeclaredVsObserved({
  detail,
  node,
  statuses,
  frozen,
  copyWord,
}: {
  detail: NodeDetail;
  node: FleetNode;
  statuses: FleetPayload['freshness']['sources']['statuses'];
  frozen: boolean;
  copyWord: string;
}) {
  const observedUnits = detail.observation?.units ?? {};
  const declaredUnits = new Set(detail.deployments.map((d) => d.unit).filter(Boolean) as string[]);
  const undeclaredUnits = Object.keys(observedUnits).filter((u) => !declaredUnits.has(u));
  const probes = new Map<string, RouteStatus>(node.statuses.routes.map((r) => [r.name, r]));
  // A path shared by two deployments is captured once; list it once with both owners.
  const captureRows = collectCaptures(detail);

  return (
    <Section
      title="Declared beside observed"
      asof={snapshotAsof(node.observation.collected_at, node.observation.age, node.observation.age_seconds)}
    >
      <p className="note">
        Left: what the repository declares. Right: what the snapshot recorded.{' '}
        {statuses.state === 'unreadable' ? 'Route probes could not be read.' : `Route probes were checked ${ageText(statuses.age, statuses.age_seconds)} ago.`}
      </p>

      <h4 className="subhead">
        Deployments
      </h4>
      {detail.deployments.length === 0 ? (
        <p className="note muted">No deployments declared on this target.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Declared</th>
              <th>Observed</th>
              <th>Verdict</th>
            </tr>
          </thead>
          <tbody>
            {detail.deployments.map((d) => (
              <DeploymentRow key={d.name} d={d} />
            ))}
          </tbody>
        </table>
      )}

      <h4 className="subhead">
        Routes
      </h4>
      {detail.routes.length === 0 ? (
        <p className="note muted">No routes declared.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Host</th>
              <th>Declared upstream</th>
              <th>Observed</th>
              <th>Probe</th>
            </tr>
          </thead>
          <tbody>
            {detail.routes.map((r) => {
              const p = probes.get(r.host);
              const served = r.observed_served;
              return (
                <tr key={r.host}>
                  <td className="nowrap">{r.host}</td>
                  <td>
                    {r.upstream.kind} {String(r.upstream.value)}
                    {r.paths.length > 0 && (
                      <div className="muted mt3">
                        {r.paths.map((pr) => (
                          <div key={pr.path}>
                            {pr.path} → {pr.upstream.kind} {String(pr.upstream.value)}
                            {pr.allow_from ? ` · from ${pr.allow_from.join(', ')}` : ''}
                            {pr.methods ? ` · ${pr.methods.join('/')}` : ''}
                            {pr.credential ? ` · credential ${pr.credential}` : ''}
                          </div>
                        ))}
                      </div>
                    )}
                  </td>
                  <td>
                    <Verdict tone={served ? 'match' : 'differs'}>{served ? 'served' : 'not served'}</Verdict>
                    <div className="muted mt3">declared; {served ? 'seen serving' : 'not seen serving'}</div>
                  </td>
                  <td>
                    {statuses.state === 'unreadable' ? (
                      <span className="muted">unknown · prober unreadable</span>
                    ) : p ? (
                      <>
                        {p.state}
                        <div className="muted">{ageText(p.age, p.age_seconds)} {frozen ? `at ${copyWord}` : 'ago'}</div>
                      </>
                    ) : (
                      <span className="muted">no probe</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      <h4 className="subhead">Captures</h4>
      {captureRows.length === 0 ? (
        <p className="note muted">No captures declared.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Declared path</th>
              <th>Kind · scope</th>
              <th>Last result</th>
            </tr>
          </thead>
          <tbody>
            {captureRows.map((c) => (
              <tr key={c.path}>
                <td>
                  {c.path}
                  <div className="muted mt3 sans-sm">owner: {c.owners.join(', ')}</div>
                </td>
                <td className="nowrap">
                  {c.kind}
                  <div className="muted mt3 sans-sm">{c.scope}</div>
                </td>
                <td>
                  <span className="sans-sm">{c.result}</span>
                  <div className="muted mt3 sans-sm">per path not recorded</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h4 className="subhead">
        Secret files
      </h4>
      <SecretTable rows={detail.secrets} />

      {undeclaredUnits.length > 0 && (
        <>
          <h4 className="subhead">
            Observed units not in any deployment
          </h4>
          <div className="chips">
            {undeclaredUnits.map((u) => (
              <span key={u} className="pill muted-pill">
                {u} · {observedUnits[u]}
              </span>
            ))}
          </div>
        </>
      )}
    </Section>
  );
}

function DeploymentRow({ d }: { d: DeploymentDetail }) {
  const v = unitVerdict(d.unit, d.observed_state);
  return (
    <tr>
      <td>
        <span style={{ color: 'var(--ink)' }}>{d.name}</span>
        <div className="muted">
          {d.shape} · {d.exposure}
          {d.supervision && d.supervision !== 'n/a' ? ` · ${d.supervision}` : ''}
        </div>
        {d.unit && <div className="muted">unit {d.unit}</div>}
        {d.note && <div className="muted note-sm">{d.note}</div>}
      </td>
      <td>{d.unit ? d.observed_state ?? 'not in snapshot' : 'no unit'}</td>
      <td>
        <Verdict tone={v.tone}>{v.word}</Verdict>
      </td>
    </tr>
  );
}

function SecretTable({ rows }: { rows: SecretRow[] }) {
  if (rows.length === 0) return <p className="note muted">No secret files declared.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Path</th>
          <th>Owner · scope</th>
          <th>Declared → observed</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((s, i) => {
          const v = modeVerdict(s.mode, s.observed_mode);
          return (
            <tr key={`${s.path}:${s.owner}:${i}`}>
              <td>
                {s.path}
              </td>
              <td className="sans">
                {s.owner}
                <div className="muted" style={{ fontFamily: 'var(--mono)', fontSize: 11 }}>
                  {s.scope}
                  {s.service ? ` · ${s.service}` : ''}
                </div>
              </td>
              <td>
                <div>
                  {s.mode} → {s.observed_mode ?? '—'}
                </div>
                <div className="verdict-row">
                  <Verdict tone={v.tone}>{v.word}</Verdict>
                  {worldReadable(s.mode) && <span className="pill warn">readable by every local user</span>}
                </div>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function HostObserved({ detail }: { detail: NodeDetail }) {
  const o = detail.observation;
  if (!o) {
    return (
      <Section title="Host, as observed">
        <p className="note">No snapshot has been collected for this target, so nothing is observed on the host yet.</p>
      </Section>
    );
  }
  const pendingUpgrades = o.upgradable ?? [];
  return (
    <Section title="Host, as observed" asof={<>snapshot {utcStamp(o.collected_at)}</>}>
      <dl className="kv">
        <dt>OS</dt>
        <dd>{o.os ?? '—'}</dd>
        <dt>Kernel</dt>
        <dd>{o.kernel ?? '—'}</dd>
        <dt>Disk used</dt>
        <dd>{o.disk_used_percent != null ? `${o.disk_used_percent}%` : '—'}</dd>
        <dt>Reboot pending</dt>
        <dd>{o.reboot_required == null ? '—' : o.reboot_required ? 'yes' : 'no'}</dd>
        <dt>Upgradable</dt>
        <dd>{pendingUpgrades.length === 0 ? 'none' : `${pendingUpgrades.length}: ${pendingUpgrades.join(', ')}`}</dd>
        <dt>Firewall</dt>
        <dd>
          {o.firewall.backend} · {o.firewall.active ? 'active' : 'inactive'} · {o.firewall.default_incoming}
          {o.firewall.readable ? '' : ' · not readable'}
        </dd>
        <dt>Incoming allowed</dt>
        <dd>
          {o.firewall.incoming_allow.length === 0
            ? 'none'
            : o.firewall.incoming_allow.map((a) => `${a.port}/${a.protocol}`).join('  ')}
        </dd>
        <dt>etckeeper</dt>
        <dd>
          {o.etckeeper.installed ? `${o.etckeeper.autocommit}` : 'not installed'}
          {o.etckeeper.last_commit ? ` · last commit ${o.etckeeper.last_commit}` : ''}
        </dd>
      </dl>

      <h4 className="subhead">
        Listeners
      </h4>
      <table className="table">
        <thead>
          <tr>
            <th>Address</th>
            <th>Port</th>
            <th>Proto</th>
            <th>Reach</th>
          </tr>
        </thead>
        <tbody>
          {o.listeners.map((l, i) => {
            const wildcard = WILDCARD.has(l.address);
            const loopback = LOOPBACK.test(l.address);
            let tone: Tone = 'unknown';
            let word = 'bound to ' + l.address;
            if (loopback) {
              tone = 'match';
              word = 'loopback';
            } else if (wildcard && EXPECTED_PUBLIC.has(l.port)) {
              tone = 'match';
              word = 'public · expected';
            } else if (wildcard) {
              tone = 'differs';
              word = 'public · outside 22/80/443';
            }
            return (
              <tr key={`${l.address}:${l.port}:${l.protocol}:${i}`}>
                <td>{l.address}</td>
                <td>{l.port}</td>
                <td>{l.protocol}</td>
                <td>
                  <Verdict tone={tone}>{word}</Verdict>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="note muted">
        Reach is derived here from the rule in the repository: only 22, 80 and 443 may face the public. The drift verdict
        is the one in the health reasons above.
      </p>

      <h4 className="subhead">
        SSH (observed only — not declared)
      </h4>
      <dl className="kv">
        {Object.entries(o.sshd).map(([k, v]) => (
          <div key={k} style={{ display: 'contents' }}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </Section>
  );
}

function BackupHistory({ node, detail, now }: { node: FleetNode; detail: NodeDetail; now: number }) {
  const b = detail.backup ?? node.backup;
  if (!b) return <Section title="Backup">{<p className="note muted">No backup block for this target.</p>}</Section>;
  const due = nextDue(b.scheduled?.last_attempt, b.heartbeat_hours, now);
  const captureOk = b.state === 'ok';
  const scheduleOk = b.scheduled_state === 'ok';
  const dueHours = due ? Math.round(Math.abs(now - new Date(due.at).getTime()) / 3600_000) : null;

  let reading: string;
  if (captureOk && !scheduleOk) {
    reading = 'A capture succeeded, but the timer has not passed inside the limit. A manual capture that succeeded is not a schedule.';
  } else if (!captureOk && scheduleOk) {
    reading = 'The timer passed inside the limit, but no capture of any kind is inside it. Check the last result.';
  } else if (captureOk && scheduleOk) {
    reading = 'Both sides are inside the limit.';
  } else {
    reading = 'Neither a capture nor the timer has passed inside the limit.';
  }

  return (
    <Section
      title="Backup"
      asof={<>limit {b.limit_hours}h · {b.heartbeat_hours}h heartbeat</>}
    >
      <div className="split">
        <div className="split-cell">
          <div className="label">Last capture, any kind</div>
          <div className={`hw hc-${captureOk ? 'ok' : 'silent'} split-word`}>{b.state}</div>
          <div className="split-line">
            {b.last_success ? `${ageText(b.age, b.age_seconds)} old` : 'never recorded'}
          </div>
          <div className="split-line muted">{utcStamp(b.last_success)}</div>
          <div className="split-line muted">Manual or scheduled. Says nothing about the timer.</div>
        </div>
        <div className="split-cell">
          <div className="label">Scheduled timer</div>
          <div className={`hw hc-${scheduleOk ? 'ok' : 'silent'} split-word`}>{b.scheduled_state}</div>
          <div className="split-line">
            {b.scheduled_last_pass ? `${ageText(b.scheduled_age, b.scheduled_age_seconds)} old` : 'no timer pass recorded'}
          </div>
          <div className="split-line muted">{utcStamp(b.scheduled_last_pass)}</div>
          <div className="split-line muted">
            last result {b.scheduled?.last_result ?? '—'}
          </div>
        </div>
      </div>
      <p className="note" style={{ marginTop: 10 }}>{reading}</p>

      {due && (
        <div className={`due ${due.overdue ? 'due-over' : ''}`}>
          <span className="label">Next scheduled attempt</span>
          <span className="mono">
            due by {utcStamp(due.at)}
          </span>
          <span className="muted sans-sm">
            last attempt + {b.heartbeat_hours}h
            {due.overdue ? ` · overdue by ${dueHours}h` : ` · in ${dueHours}h`}
          </span>
        </div>
      )}

      <dl className="kv" style={{ marginTop: 12 }}>
        <dt>Last result</dt>
        <dd>
          {b.result ?? '—'}
          {b.error ? ` · ${b.error}` : ''}
        </dd>
        <dt>Repository check</dt>
        <dd>{b.check ? `${utcStamp(b.check.last_pass)} · ${b.check.last_result ?? '—'}` : 'never run'}</dd>
        <dt>Restore drill</dt>
        <dd>
          {b.drill
            ? `${utcStamp(b.drill.last_pass)} · ${b.drill.last_result ?? '—'}${
                b.drill.schema_objects != null ? ` · ${b.drill.schema_objects} schema objects` : ''
              }`
            : 'no drill recorded'}
        </dd>
        <dt>Added last run</dt>
        <dd>{fmtBytes(b.bytes_added)}</dd>
      </dl>
      <h4 className="subhead">Pushes</h4>
      <div className="chips">
        {node.statuses.pushes.map((p) => (
          <span key={p.name} className={`pill ${p.state === 'ok' ? '' : p.state === 'absent' ? 'muted-pill' : p.state === 'failed' ? 'bad' : 'warn'}`}>
            {p.name}: {pushWord(p.state)}
            {p.state !== 'absent' ? ` · ${ageText(p.age, p.age_seconds)}` : ''}
          </span>
        ))}
      </div>
    </Section>
  );
}

function ExternalBody({ node, payload }: { node: FleetNode; payload: FleetPayload }) {
  const probes = new Map(payload.statuses.routes.map((r) => [r.name, r]));
  const inbound = payload.edges.filter((e) => e.to === node.target);
  const outbound = payload.edges.filter((e) => e.from === node.target);
  const isRepo = node.target === 'repository';
  return (
    <>
      <Section title="What it is">
        <p className="note">{node.role}</p>
        <p className="note muted">
          This endpoint has no health of its own, so the console does not give it one. Its facts come from the targets
          that declare it.
        </p>
      </Section>
      {isRepo ? (
        <Section title="Captures into it">
          <table className="table">
            <thead>
              <tr>
                <th>From</th>
                <th>Declared</th>
              </tr>
            </thead>
            <tbody>
              {inbound.map((e) => (
                <tr key={`${e.from}:${e.kind}`}>
                  <td className="sans">{e.from}</td>
                  <td>{e.label}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {inbound.length === 0 && <p className="note muted">No target captures into this repository.</p>}
          <Callout title="Only off-box copy">
            The restic repository in object storage is the only durable copy. The LAN mirror on staging.example is a cache and
            is rebuilt by one command.
          </Callout>
        </Section>
      ) : (
        <Section title="Hostnames">
          <table className="table">
            <thead>
              <tr>
                <th>Host</th>
                <th>Probe</th>
                <th>Age</th>
              </tr>
            </thead>
            <tbody>
              {node.routes.map((h) => {
                const p = probes.get(h);
                return (
                  <tr key={h}>
                    <td>{h}</td>
                    <td>{p ? p.state : <span className="muted">no probe</span>}</td>
                    <td>{p ? ageText(p.age, p.age_seconds) : '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {outbound.length > 0 && (
            <p className="note muted">Routes to {outbound.map((e) => e.to).join(', ')}.</p>
          )}
        </Section>
      )}
    </>
  );
}
