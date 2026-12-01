import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { loadFleet, type FleetPayload, type Source } from '@/data';
import { AppShell, type NavView } from '@/components/shell/AppShell';
import { LogsView } from '@/components/logs/LogsView';
import { TopologyView } from '@/components/topology/TopologyView';
import { SubjectFilters } from '@/components/subjects/SubjectFilters';
import { SubjectGrid } from '@/components/subjects/SubjectGrid';
import { SubjectSheet, SHEET_WIDTH } from '@/components/subjects/SubjectSheet';
import { HealthWord } from '@/components/subjects/HealthWord';
import {
  HEALTH_MEANING,
  HEALTH_WORDS,
  isDisagreement,
  parseSubjects,
  type Subject,
  type SubjectKind,
} from '@/subjects';
import { hashFor, listUrl, parseHash, type Route } from '@/route';

// The three payload states, kept apart the way the console keeps them apart:
// a fetch that failed, a payload with no `subjects` key, and a payload whose
// `subjects` key is there — including an empty one, which is zero subjects
// and not a missing key.
type State =
  | { status: 'loading' }
  | { status: 'ready'; payload: FleetPayload; source: Source }
  | { status: 'error'; message: string };

export default function App() {
  const [state, setState] = useState<State>({ status: 'loading' });
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  const [kind, setKind] = useState<SubjectKind | 'all'>('all');
  const [query, setQuery] = useState('');
  // The address we were at before the sheet pushed its own history entry, so
  // closing the sheet pops that entry instead of stacking another one.
  const beforePushRef = useRef<string | null>(null);

  useEffect(() => {
    let alive = true;
    loadFleet()
      .then(({ payload, source }) => {
        if (alive) setState({ status: 'ready', payload, source });
      })
      .catch((error: unknown) => {
        if (alive) setState({ status: 'error', message: (error as Error).message });
      });
    return () => {
      alive = false;
    };
  }, []);

  // The address is the state: a pasted link, the back button and the forward
  // button all land here. A subject's address does not name the view it is
  // opened over, so the view stays where the reader left it.
  useEffect(() => {
    function onRoute() {
      beforePushRef.current = null;
      const parsed = parseHash(window.location.hash);
      setRoute((previous) => (parsed.subject ? { ...parsed, view: previous.view } : parsed));
    }
    window.addEventListener('hashchange', onRoute);
    window.addEventListener('popstate', onRoute);
    return () => {
      window.removeEventListener('hashchange', onRoute);
      window.removeEventListener('popstate', onRoute);
    };
  }, []);

  const parsed = useMemo(
    () => (state.status === 'ready' && Array.isArray(state.payload.subjects) ? parseSubjects(state.payload.subjects) : null),
    [state],
  );

  const openRoute = useCallback(
    (kind: string, name: string) => {
      const next: Route = { view: route.view, subject: { kind, name } };
      beforePushRef.current = window.location.href;
      window.history.pushState(null, '', hashFor(next));
      setRoute(next);
    },
    [route.view],
  );

  const openSubject = useCallback(
    (subject: Subject) => openRoute(subject.kind, subject.name),
    [openRoute],
  );

  const closeSheet = useCallback(() => {
    if (beforePushRef.current !== null) {
      // The sheet pushed its own entry; popping it is what the back button
      // would have done, so the history does not grow a second time.
      beforePushRef.current = null;
      window.history.back();
      return;
    }
    const next: Route = { view: route.view, subject: null };
    window.history.replaceState(null, '', hashFor(next) || listUrl());
    setRoute(next);
  }, [route.view]);

  const navigate = useCallback(
    (view: NavView) => {
      if (route.view === view && route.subject === null) return;
      const next: Route = { view, subject: null };
      window.history.pushState(null, '', hashFor(next) || listUrl());
      setRoute(next);
    },
    [route],
  );

  const selected =
    route.subject !== null && parsed
      ? (parsed.subjects.find(
          (subject) => subject.kind === route.subject!.kind && subject.name === route.subject!.name,
        ) ?? null)
      : null;

  return (
    <AppShell
      route={route}
      onNavigate={navigate}
      footer={state.status === 'ready' ? <Footer source={state.source} /> : null}
    >
      {route.view === 'topology' && (
        <>
          <ViewHeader
            title="Topology"
            subtitle="What depends on what — the shape of the fleet, not the state of one subject."
            right={state.status === 'ready' ? <PayloadNote payload={state.payload} /> : null}
          />
          <TopologyView
            payload={state.status === 'ready' ? state.payload : null}
            onSelect={openRoute}
            onPaneClick={closeSheet}
            coveredWidth={route.subject !== null ? SHEET_WIDTH : 0}
          />
        </>
      )}

      {route.view === 'logs' && (
        <>
          <ViewHeader
            title="Logs"
            subtitle="What happened, and when — the fleet's event feed."
            right={state.status === 'ready' ? <PayloadNote payload={state.payload} /> : null}
          />
          <LogsView />
        </>
      )}

      {route.view !== 'topology' && route.view !== 'logs' && (
        <>
          <ViewHeader
            title="Subjects"
            subtitle="Every subject the fleet declares, beside what was observed of it."
            right={state.status === 'ready' ? <PayloadNote payload={state.payload} /> : null}
          />
          <Subjects
            state={state}
            parsed={parsed}
            kind={kind}
            onKind={setKind}
            query={query}
            onQuery={setQuery}
            onSelect={openSubject}
          />
        </>
      )}

      <SubjectSheet
        subject={selected}
        open={route.subject !== null}
        onOpenChange={(open) => {
          if (!open) closeSheet();
        }}
      />
    </AppShell>
  );
}

function ViewHeader({
  title,
  subtitle,
  right,
}: {
  title: string;
  subtitle: string;
  right?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-x-8 gap-y-2 border-b border-border px-5 py-4">
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-lg leading-none font-semibold tracking-tight">{title}</h1>
        <p className="text-xs text-muted-foreground">{subtitle}</p>
      </div>
      {right}
    </header>
  );
}

// Which tier answered, drawn the console's way: the tier is named, and anything
// that is not the running service says so rather than passing for it.
function Tier({ source }: { source: Source }) {
  const live = source === 'live';
  const cls = live ? 'border-border text-muted-foreground' : 'border-destructive text-destructive';
  return (
    <span className={`rounded-md border px-1.5 py-0.5 font-mono text-[10px] tracking-wider uppercase ${cls}`}>
      {live ? 'live' : `${source} — not live`}
    </span>
  );
}

// The age of the payload itself: every figure on the page is as of then, and
// the declaration it was read against.
function PayloadNote({ payload }: { payload: FleetPayload }) {
  const generatedAt = typeof payload.generated_at === 'string' ? payload.generated_at : null;
  const freshness = payload.freshness as { stale?: boolean } | undefined;
  const declaration = payload.declaration as { commit?: string | null } | undefined;
  if (!generatedAt) return null;
  const at = new Date(generatedAt);
  const stamp = Number.isNaN(at.getTime())
    ? generatedAt
    : at.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
  return (
    <span className="font-mono text-[11px] text-muted-foreground">
      {freshness?.stale ? 'stale · ' : ''}
      {stamp}
      {declaration?.commit ? ` · declaration ${declaration.commit}` : ''}
    </span>
  );
}

function Footer({ source }: { source: Source }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Tier source={source} />
      <p className="font-mono text-[10px] leading-tight text-muted-foreground/70">
        read-only · every state change comes from a reviewed deploy file
      </p>
    </div>
  );
}

// The fleet's four health words, with what each one means. The colour beside
// each word repeats it; the words carry the meaning on their own.
function Vocabulary() {
  return (
    <dl className="grid grid-cols-2 gap-x-8 gap-y-1 border-b border-border pb-3 lg:grid-cols-4">
      {HEALTH_WORDS.map((health) => (
        <div key={health} className="flex flex-col gap-0.5">
          <dt>
            <HealthWord health={health} />
          </dt>
          <dd className="text-[11px] leading-tight text-muted-foreground">{HEALTH_MEANING[health]}</dd>
        </div>
      ))}
    </dl>
  );
}

function Subjects({
  state,
  parsed,
  kind,
  onKind,
  query,
  onQuery,
  onSelect,
}: {
  state: State;
  parsed: ReturnType<typeof parseSubjects> | null;
  kind: SubjectKind | 'all';
  onKind: (kind: SubjectKind | 'all') => void;
  query: string;
  onQuery: (query: string) => void;
  onSelect: (subject: Subject) => void;
}) {
  if (state.status === 'loading') {
    return <p className="px-5 py-4 text-sm text-muted-foreground">Loading…</p>;
  }
  if (state.status === 'error') {
    return <p className="px-5 py-4 text-sm text-destructive">Could not read /api/fleet — {state.message}</p>;
  }
  // The key's absence is its own state: "not in this payload" is not zero
  // subjects and is not an error.
  if (!Array.isArray(state.payload.subjects)) {
    return <p className="px-5 py-4 text-sm text-muted-foreground">subjects not in this payload</p>;
  }

  const subjects = parsed?.subjects ?? [];
  const unreadable = parsed?.unreadable ?? 0;

  if (subjects.length === 0 && unreadable === 0) {
    return (
      <p className="px-5 py-4 text-sm text-muted-foreground">
        No subjects declared — the declaration holds no target, stack, app or instrument.
      </p>
    );
  }

  // The filter narrows the fleet's order; it never re-orders it.
  const visible = subjects.filter((subject) => {
    if (kind !== 'all' && subject.kind !== kind) return false;
    if (query && !subject.name.toLowerCase().includes(query.trim().toLowerCase())) return false;
    return true;
  });

  const counts = useMemo(() => {
    const byKind: Record<string, number> = {};
    for (const subject of subjects) byKind[subject.kind] = (byKind[subject.kind] ?? 0) + 1;
    return { total: subjects.length, byKind };
  }, [subjects]);

  const disagreeing = subjects.filter(isDisagreement).length;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden p-5">
      <Vocabulary />

      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
        <p className="text-xs text-muted-foreground">
          <span className="font-mono text-foreground">{subjects.length}</span> subjects
          <span className="mx-2 text-muted-foreground/40">·</span>
          <span className="font-mono">{disagreeing}</span> disagreeing
          <span className="mx-2 text-muted-foreground/40">·</span>
          ordered by the fleet&apos;s own rank, disagreements first
        </p>
        {unreadable > 0 && (
          <p className="text-xs text-silent">
            {unreadable} row{unreadable === 1 ? '' : 's'} in the payload could not be read
          </p>
        )}
      </div>

      <SubjectFilters counts={counts} kind={kind} onKind={onKind} query={query} onQuery={onQuery} />

      {visible.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No subject matches this filter — {subjects.length} declared.
        </p>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-hidden">
            <SubjectGrid rows={visible} onSelect={onSelect} />
          </div>
          <Footnote />
        </>
      )}
    </div>
  );
}

// What the cost figures are, said once, where the numbers are.
function Footnote() {
  return (
    <p className="max-w-[80ch] text-[11px] leading-relaxed text-muted-foreground">
      A stack&apos;s disk is a per-stack cost, not a fleet total: an image&apos;s layers are shared by every
      stack that runs it, and the parts are the bind directory, the image and the container&apos;s writable
      layer. A memory figure is a point sample — one moment of <span className="font-mono">docker stats
      --no-stream</span>, not an average. Click a subject for it in full. This page reads only: every state
      change in the fleet comes from a reviewed deploy file, and nothing here changes one.
    </p>
  );
}
