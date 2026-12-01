import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { loadFleet, loadMeta, loadNode, type Source } from './data';
import type { FleetPayload, Meta, NodeDetail } from './types';
import { buildGraph } from './graph';
import { ageText, secondsToHours, sinceText, utcStamp } from './format';
import { Banner, bannerFor } from './components/Banner';
import { Canvas } from './components/Canvas';
import { Detail } from './components/Detail';
import { Legend } from './components/Legend';
import { StatusStrip } from './components/StatusStrip';

const REFRESH_MS = 60_000;

type FleetState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; payload: FleetPayload; source: Source; loadedAt: number; meta: Meta | null };

interface DetailEntry {
  status: 'loading' | 'ready' | 'error';
  data?: NodeDetail;
  error?: string;
}

function targetFromHash(): string | null {
  const m = /^#\/node\/(.+)$/.exec(window.location.hash);
  return m ? decodeURIComponent(m[1]) : null;
}

export default function App() {
  const [fleet, setFleet] = useState<FleetState>({ status: 'loading' });
  const [selected, setSelected] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [legendOpen, setLegendOpen] = useState(false);
  const [details, setDetails] = useState<Record<string, DetailEntry>>({});
  const [now, setNow] = useState(() => Date.now());
  const hashApplied = useRef(false);

  const sourceRef = useRef<Source | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { payload, source } = await loadFleet();
      // The declaration rides on the payload; /api/meta is consulted only when the
      // payload predates the field and the live service is the one answering.
      const meta = source === 'live' && !payload.declaration ? await loadMeta() : null;
      sourceRef.current = source;
      setFleet({ status: 'ready', payload, source, loadedAt: Date.now(), meta });
      // Details are re-fetched after each fleet load so both come from one moment.
      setDetails({});
    } catch (e) {
      setFleet((prev) => (prev.status === 'ready' ? prev : { status: 'error', message: (e as Error).message }));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const poll = window.setInterval(() => {
      if (sourceRef.current === 'live') void refresh();
    }, REFRESH_MS);
    const clock = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => {
      window.clearInterval(poll);
      window.clearInterval(clock);
    };
  }, [refresh]);

  const ready = fleet.status === 'ready' ? fleet : null;
  const payload = ready?.payload ?? null;
  const source: Source = ready?.source ?? 'live';
  const meta = ready?.meta ?? null;

  const nodeOrder = useMemo(() => payload?.nodes.map((n) => n.target) ?? [], [payload]);

  // Deep link: #/node/<target> selects and opens. Applied once, after the first load.
  useEffect(() => {
    if (!payload || hashApplied.current) return;
    hashApplied.current = true;
    const t = targetFromHash();
    if (t && payload.nodes.some((n) => n.target === t)) {
      setSelected(t);
      setDrawerOpen(true);
    }
  }, [payload]);

  // A hash change in an open tab (pasted link, back button) selects the node too.
  useEffect(() => {
    function onHash() {
      const t = targetFromHash();
      if (t) {
        setSelected(t);
        setDrawerOpen(true);
      } else {
        setDrawerOpen(false);
      }
    }
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  // Keep the hash in step with an open detail, so a view can be pointed at.
  useEffect(() => {
    if (!hashApplied.current) return;
    const want = drawerOpen && selected ? `#/node/${encodeURIComponent(selected)}` : '';
    if (window.location.hash !== want) {
      window.history.replaceState(null, '', want || window.location.pathname + window.location.search);
    }
  }, [drawerOpen, selected]);

  const selectNode = useCallback((target: string, open: boolean) => {
    setSelected(target);
    if (open) setDrawerOpen(true);
  }, []);

  // Fetch the per-node detail once the drawer is open on a target.
  const activeNode = payload?.nodes.find((n) => n.target === selected) ?? null;
  useEffect(() => {
    if (!drawerOpen || !activeNode || activeNode.external || !ready) return;
    const target = activeNode.target;
    if (details[target]) return;
    let cancelled = false;
    setDetails((d) => ({ ...d, [target]: { status: 'loading' } }));
    loadNode(target, ready.source)
      .then((data) => {
        if (!cancelled) setDetails((d) => ({ ...d, [target]: { status: 'ready', data } }));
      })
      .catch((e: Error) => {
        if (!cancelled) setDetails((d) => ({ ...d, [target]: { status: 'error', error: e.message } }));
      });
    return () => {
      cancelled = true;
    };
    // details is read for the guard only; re-running on it would refetch in a loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawerOpen, activeNode?.target, ready?.loadedAt]);

  // Keyboard: j/k move, enter opens, esc closes, ? shows the legend.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (nodeOrder.length === 0) return;

      const move = (dir: 1 | -1) => {
        const i = selected ? nodeOrder.indexOf(selected) : -1;
        const next = i < 0 ? (dir === 1 ? 0 : nodeOrder.length - 1) : (i + dir + nodeOrder.length) % nodeOrder.length;
        setSelected(nodeOrder[next]);
      };

      switch (e.key) {
        case 'j':
        case 'ArrowDown':
          e.preventDefault();
          move(1);
          break;
        case 'k':
        case 'ArrowUp':
          e.preventDefault();
          move(-1);
          break;
        case 'Enter':
          if (selected && !drawerOpen && !legendOpen) setDrawerOpen(true);
          break;
        case 'Escape':
          if (legendOpen) setLegendOpen(false);
          else if (drawerOpen) setDrawerOpen(false);
          break;
        case '?':
          setLegendOpen((o) => !o);
          break;
        default:
          break;
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [nodeOrder, selected, drawerOpen, legendOpen]);

  if (fleet.status === 'loading') {
    return (
      <div className="app">
        <div />
        <div />
        <div className="loading">LOADING FLEET</div>
        <div />
      </div>
    );
  }

  if (!payload) {
    return (
      <div className="app">
        <Header source={null} payload={null} onReload={refresh} onLegend={() => setLegendOpen(true)} />
        <div />
        <div className="empty">
          <div className="empty-card" role="alert">
            <h2>No fleet data</h2>
            <p className="note" style={{ margin: 0 }}>
              Neither the live service nor an exported bundle answered here, and the dev sample is not in this build.
            </p>
            <ul>
              <li>
                Error: <code>{fleet.status === 'error' ? fleet.message : ''}</code>
              </li>
              <li>
                Start the service on loopback (<code>uv run python console_server.py --port 8770</code>), then reload.
              </li>
              <li>
                For the interface alone, run <code>bun run dev</code> and start the service; <code>/api</code> is proxied
                to port 8770.
              </li>
            </ul>
          </div>
        </div>
        <div />
      </div>
    );
  }

  const info = bannerFor(payload, now, source, meta);
  const model = buildGraph(payload.nodes, payload.edges, selected);
  const selectedNode = activeNode;
  const entry = selectedNode ? details[selectedNode.target] : undefined;

  return (
    <div className="app">
      <Header source={source} payload={payload} onReload={refresh} onLegend={() => setLegendOpen(true)} loadedAt={ready?.loadedAt} now={now} />
      <Banner info={info} />

      <main className="main">
        {payload.nodes.length === 0 ? (
          <div className="empty">
            <div className="empty-card">
              <h2>The declaration has no nodes</h2>
              <p className="note" style={{ margin: 0 }}>
                The payload arrived with no targets. Run <code>python3 surface.py --validate</code>.
              </p>
            </div>
          </div>
        ) : (
          <Canvas model={model} fitKey={drawerOpen ? 'drawer' : 'full'} onSelect={selectNode} onPaneClick={() => setDrawerOpen(false)} />
        )}

        {drawerOpen && selectedNode && (
          <aside className="drawer" aria-label={`Detail for ${selectedNode.target}`}>
            <div className="drawer-head">
              <div className="drawer-title">
                <h2>{selectedNode.target}</h2>
                <button type="button" className="btn drawer-close" onClick={() => setDrawerOpen(false)} aria-label="Close detail">
                  Close <kbd>esc</kbd>
                </button>
              </div>
              <div className="drawer-meta">
                <span>
                  <b style={{ color: 'var(--ink)', fontWeight: 600 }}>{selectedNode.risk}</b>
                </span>
                {selectedNode.role && !selectedNode.external && <span>{selectedNode.role}</span>}
                {selectedNode.provider && (
                  <span className="mono">
                    {[selectedNode.provider, selectedNode.os, selectedNode.arch].filter(Boolean).join(' · ')}
                  </span>
                )}
                {selectedNode.resources && <span className="mono">{selectedNode.resources}</span>}
                {selectedNode.address && <span className="mono">{selectedNode.address}</span>}
              </div>
              {selectedNode.mirror && (
                <p className="note" style={{ margin: 0, color: 'var(--mirror)' }}>
                  Mirror: a cache, not a copy. The object-storage repository is the only durable copy; this LAN mirror is
                  rebuilt by one command.
                </p>
              )}
            </div>
            <div style={{ minHeight: 0, display: 'flex', flexDirection: 'column', flex: 1 }}>
              <Detail
                node={selectedNode}
                payload={payload}
                detail={entry?.data ?? null}
                detailError={entry?.status === 'error' ? entry.error ?? 'unknown error' : null}
                detailLoading={!selectedNode.external && (!entry || entry.status === 'loading')}
                source={source}
                now={now}
              />
            </div>
          </aside>
        )}
      </main>

      <StatusStrip payload={payload} source={source} onSelect={(t) => selectNode(t, false)} />

      {legendOpen && <Legend onClose={() => setLegendOpen(false)} />}
    </div>
  );
}

function Header({
  source,
  payload,
  onReload,
  onLegend,
  loadedAt,
  now,
}: {
  source: Source | null;
  payload: FleetPayload | null;
  onReload: () => void;
  onLegend: () => void;
  loadedAt?: number;
  now?: number;
}) {
  const f = payload?.freshness;
  const targets = payload?.nodes.filter((n) => !n.external).length ?? 0;
  const externals = payload?.nodes.filter((n) => n.external).length ?? 0;
  const loadedAgo = loadedAt && now ? Math.max(0, Math.round((now - loadedAt) / 1000)) : null;

  return (
    <header className="header">
      <div className="wordmark">
        Fleet <span>console</span>
      </div>
      <SourceChip source={source} payload={payload} now={now} />
      <div className="source-line" title={payload ? `generated ${utcStamp(payload.generated_at)}` : undefined}>
        {payload && f ? (
          <>
            <b>{targets}</b> targets · <b>{externals}</b> external · declaration <b>{f.sources.declaration.commit ?? '—'}</b>{' '}
            · snapshots <b>{f.sources.snapshots.newest_age ?? '—'}–{f.sources.snapshots.oldest_age ?? '—'}</b> · statuses{' '}
            <b>
              {f.sources.statuses.state} · {f.sources.statuses.state === 'unreadable' ? '—' : ageText(f.sources.statuses.age, f.sources.statuses.age_seconds)}
            </b>{' '}
            · generated{' '}
            <b>{utcStamp(payload.generated_at)}</b>
            {source === 'live' && loadedAgo != null && (
              <> · loaded {loadedAgo < 60 ? `${loadedAgo}s` : `${Math.round(loadedAgo / 60)}m`} ago</>
            )}
            {f.thresholds && <span className="muted"> · snapshot limit {secondsToHours(f.thresholds.snapshot_seconds)}</span>}
          </>
        ) : (
          <span className="muted">no payload</span>
        )}
      </div>
      <div className="header-actions">
        <button type="button" className="btn" onClick={onReload}>
          Reload
        </button>
        <button type="button" className="btn" onClick={onLegend} aria-label="Show legend">
          Legend <kbd>?</kbd>
        </button>
      </div>
    </header>
  );
}

// Names the tier in use, so a copy is never read as the live fleet.
function SourceChip({ source, payload, now }: { source: Source | null; payload: FleetPayload | null; now?: number }) {
  if (source === 'live') {
    return (
      <span className="chip-live" title="Served by the running console service.">
        <i aria-hidden="true" />
        LIVE
      </span>
    );
  }
  if (source === 'bundle') {
    const age = payload && now ? sinceText(payload.generated_at, now) : null;
    return (
      <span className="chip-bundle" title="A static copy written by console_server.py export. It does not update.">
        EXPORTED BUNDLE
        {payload && <span className="chip-sub">generated {utcStamp(payload.generated_at)}{age ? ` · ${age} old` : ''}</span>}
      </span>
    );
  }
  if (source === 'mock') {
    return (
      <span className="chip-mock" title="No live service and no bundle answered. This is the committed sample.">
        MOCK DATA
      </span>
    );
  }
  return null;
}
