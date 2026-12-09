import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { loadFleet, loadMeta, loadNode, type Source } from './data';
import type { FleetPayload, Meta, NodeDetail } from './types';
import { buildGraph } from './graph';
import { Banner, bannerFor } from './components/Banner';
import { Canvas } from './components/Canvas';
import { Detail } from './components/Detail';
import { StatusStrip } from './components/StatusStrip';
import { Header } from './components/Header';
import { Landing, type HealthFilter, type KindFilter } from './components/Ledger';
import { Overview } from './components/Overview';
import { Help } from './components/Help';
import { SubjectPage } from './components/SubjectPage';
import { ActivityView } from './components/ActivityView';
import { isParamRoute, navigate, replaceHash, subjectsHash, subjectHash, targetHash, useHashRoute } from './router';
import { HealthWord } from './components/HealthWord';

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

export default function App() {
  const route = useHashRoute();
  const [fleet, setFleet] = useState<FleetState>({ status: 'loading' });
  const [details, setDetails] = useState<Record<string, DetailEntry>>({});
  const [now, setNow] = useState(() => Date.now());
  const [kindFilter, setKindFilter] = useState<KindFilter>('all');
  const [healthFilter, setHealthFilter] = useState<HealthFilter>('all');
  const [query, setQuery] = useState('');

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
  const meta = ready?.meta ?? null;

  const activeNode = useMemo(() => {
    if (!isParamRoute(route) || route.view !== 'target' || !payload) return null;
    return payload.nodes.find((node) => node.target === route.target) ?? null;
  }, [route, payload]);

  const activeTarget = activeNode?.target ?? null;
  const drawerOpen = activeNode !== null;

  // Fetch the per-target detail once that target's drawer is open. The node detail
  // comes from the same tier as the fleet payload, never another one.
  useEffect(() => {
    if (!activeNode || !activeTarget || activeNode.external || !ready) return;
    if (details[activeTarget]) return;
    let cancelled = false;
    setDetails((current) => ({ ...current, [activeTarget]: { status: 'loading' } }));
    loadNode(activeTarget, ready.source)
      .then((data) => {
        if (!cancelled) setDetails((current) => ({ ...current, [activeTarget]: { status: 'ready', data } }));
      })
      .catch((e: Error) => {
        if (!cancelled) setDetails((current) => ({ ...current, [activeTarget]: { status: 'error', error: e.message } }));
      });
    return () => {
      cancelled = true;
    };
    // `details` is read for the guard only; re-running on it would cancel the fetch
    // that just wrote the loading entry (the cleanup runs before the guard).
  }, [activeTarget, activeNode, ready]);

  // Two keys, and only two: `/` focuses the name filter on Subjects, and `esc`
  // closes the drawer. Row-by-row walking is deliberately absent — this app is
  // glanced at and closed, not kept open all day.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const typing =
        target !== null && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);
      if (event.metaKey || event.ctrlKey || event.altKey) return;

      if (event.key === '/' && !typing && route === 'subjects') {
        event.preventDefault();
        document.getElementById('q')?.focus();
        return;
      }
      if (event.key === 'Escape' && isParamRoute(route) && route.view === 'target') {
        replaceHash('#/targets');
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [route]);

  const closeDrawer = useCallback(() => replaceHash('#/targets'), []);
  const openTarget = useCallback((target: string) => navigate(targetHash(target)), []);

  if (fleet.status === 'loading') {
    return (
      <div className="app">
        <Header
          route={route}
          payload={null}
          source={null}
          now={now}
          onReload={() => void refresh()}
        />
        <div className="loading">LOADING FLEET</div>
      </div>
    );
  }

  if (!payload || !ready) {
    return (
      <div className="app">
        <Header
          route={route}
          payload={null}
          source={null}
          now={now}
          onReload={() => void refresh()}
        />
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
      </div>
    );
  }

  const info = bannerFor(payload, now, ready.source, meta);
  const model = buildGraph(payload.nodes, payload.edges, activeTarget);
  const entry = activeNode ? details[activeNode.target] : undefined;
  const subjectsHere = activeNode
    ? payload.subjects.filter((subject) => subject.target === activeNode.target && subject.kind !== 'target')
    : [];
  const targets = payload.nodes.filter((node) => !node.external).length;
  const externals = payload.nodes.length - targets;

  return (
    <div className="app">
      <Header
        route={route}
        payload={payload}
        source={ready.source}
        now={now}
        loadedAt={ready.loadedAt}
        onReload={() => void refresh()}
      />
      {info.level !== 'fresh' && <Banner info={info} />}

      {route === 'overview' && (
        <Overview
          payload={payload}
          now={now}
          onFilterHealth={(value) => {
            setHealthFilter(value);
            setKindFilter('all');
            navigate(subjectsHash);
          }}
        />
      )}

      {route === 'subjects' && (
        <Landing
          payload={payload}
          kind={kindFilter}
          onKind={setKindFilter}
          health={healthFilter}
          onHealth={setHealthFilter}
          onGlanceHealth={(value) => {
            setHealthFilter(value);
            setKindFilter('all');
          }}
          query={query}
          onQuery={setQuery}
        />
      )}

      {route === 'help' && <Help />}

      {isParamRoute(route) && route.view === 'subject' && (
        <SubjectPage payload={payload} kind={route.kind} name={route.name} />
      )}

      {(route === 'targets' || (isParamRoute(route) && route.view === 'target')) && (
        <div className="targets-view">
          <div className="viewhead">
            <div>
              <h1>Targets</h1>
              <p className="sub">
                The fleet as machines: what depends on what, and what each one says about itself. Click a node for its
                detail. The layout is derived — the same declaration gives the same positions, so a visual difference
                means a fleet difference.
              </p>
            </div>
            <div className="viewhead-right">
              <b>{targets}</b> targets · <b>{externals}</b> external
              <br />
              {payload.edges.length} edges · routes, captures, mirror
            </div>
          </div>

          <div className="main">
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
              <Canvas
                model={model}
                fitKey={drawerOpen ? 'drawer' : 'full'}
                onSelect={openTarget}
                onPaneClick={() => {
                  if (isParamRoute(route) && route.view === 'target') closeDrawer();
                }}
              />
            )}

            {activeNode && (
              <aside className="drawer" aria-label={`Detail for ${activeNode.target}`}>
                <div className="drawer-head">
                  <div className="drawer-title">
                    <h2>{activeNode.target}</h2>
                    <button type="button" className="btn drawer-close" onClick={closeDrawer} aria-label="Close detail">
                      Close <kbd>esc</kbd>
                    </button>
                  </div>
                  <div className="drawer-meta">
                    <span>
                      <b style={{ color: 'var(--ink)', fontWeight: 600 }}>{activeNode.risk}</b>
                    </span>
                    {activeNode.role && !activeNode.external && <span>{activeNode.role}</span>}
                    {activeNode.provider && (
                      <span className="mono">
                        {[activeNode.provider, activeNode.os, activeNode.arch].filter(Boolean).join(' · ')}
                      </span>
                    )}
                    {activeNode.resources && <span className="mono">{activeNode.resources}</span>}
                    {activeNode.address && <span className="mono">{activeNode.address}</span>}
                  </div>
                  {activeNode.mirror && (
                    <p className="note mirror-note" style={{ margin: 0 }}>
                      Mirror: a cache, not a copy. The object-storage repository is the only durable copy; this LAN mirror
                      is rebuilt by one command.
                    </p>
                  )}
                  {subjectsHere.length > 0 && (
                    <div className="drawer-subjects">
                      <span className="label">Subjects here</span>
                      <ul>
                        {subjectsHere.map((subject) => (
                          <li key={`${subject.kind}:${subject.name}`}>
                            <a href={subjectHash(subject.kind, subject.name)}>{subject.name}</a>
                            <span className="drawer-subject-kind">{subject.kind}</span>
                            <span className="drawer-subject-state">
                              <HealthWord health={subject.health} />
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
                <div style={{ minHeight: 0, display: 'flex', flexDirection: 'column', flex: 1 }}>
                  <Detail
                    node={activeNode}
                    payload={payload}
                    detail={entry?.data ?? null}
                    detailError={entry?.status === 'error' ? (entry.error ?? 'unknown error') : null}
                    detailLoading={!activeNode.external && (!entry || entry.status === 'loading')}
                    source={ready.source}
                    now={now}
                  />
                </div>
              </aside>
            )}
          </div>

          <StatusStrip payload={payload} source={ready.source} onSelect={openTarget} />
        </div>
      )}

      {route === 'activity' && <ActivityView source={ready.source} now={now} />}
    </div>
  );
}
