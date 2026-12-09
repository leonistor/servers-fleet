import type { FleetPayload } from '../types';
import type { Source } from '../data';
import { sinceText, utcStamp } from '../format';
import { helpHash, overviewHash, subjectsHash, type Route } from '../router';

const NAV = [
  { id: 'overview', label: 'Overview', href: overviewHash },
  { id: 'subjects', label: 'Subjects', href: subjectsHash },
  { id: 'targets', label: 'Targets', href: '#/targets' },
  { id: 'activity', label: 'Activity', href: '#/activity' },
] as const;

function activeNav(route: Route): (typeof NAV)[number]['id'] | null {
  if (route === 'overview') return 'overview';
  if (route === 'subjects') return 'subjects';
  if (route === 'targets') return 'targets';
  if (route === 'activity') return 'activity';
  if (typeof route === 'object') {
    if (route.view === 'subject') return 'subjects';
    if (route.view === 'target') return 'targets';
  }
  return null;
}

export function Header({
  route,
  payload,
  source,
  now,
  loadedAt,
  onReload,
}: {
  route: Route;
  payload: FleetPayload | null;
  source: Source | null;
  now: number;
  loadedAt?: number;
  onReload: () => void;
}) {
  const active = activeNav(route);
  const f = payload?.freshness;
  const targets = payload?.nodes.filter((n) => !n.external).length ?? 0;
  const loadedAgo = loadedAt && now ? Math.max(0, Math.round((now - loadedAt) / 1000)) : null;

  return (
    <header className="header">
      <div className="wordmark">
        {/* The agreed mark, inlined so it costs no request. Its two blues are the
            file's own: they say what the mark is, and they are not the health hues. */}
        <a className="wordmark-link" href={overviewHash}>
          <svg className="wordmark-mark" width="24" height="24" viewBox="0 0 128 128" aria-hidden="true" focusable="false">
            <g fill="none" stroke="#3c82f7" strokeOpacity="0.55" strokeWidth="4.5" strokeLinecap="round">
              <path d="M64 64 36 36M64 64l28-28M64 64 36 92M64 64l28 28" />
            </g>
            <g fill="#3c82f7">
              <circle cx="36" cy="36" r="10.5" />
              <circle cx="92" cy="36" r="10.5" />
              <circle cx="36" cy="92" r="10.5" />
              <circle cx="92" cy="92" r="10.5" />
            </g>
            <rect x="55.5" y="55.5" width="17" height="17" rx="3" transform="rotate(45 64 64)" fill="#38bdf8" />
          </svg>
          <span className="wordmark-text">Fleet</span>
          <span className="wordmark-sub">read-only</span>
        </a>
      </div>

      <nav className="nav" aria-label="Sections">
        {NAV.map((item) => (
          <a key={item.id} href={item.href} className={active === item.id ? 'on' : undefined} aria-current={active === item.id ? 'page' : undefined}>
            {item.label}
          </a>
        ))}
      </nav>

      <div className="header-spacer" />

      <div className="source-line" title={payload ? `generated ${utcStamp(payload.generated_at)}` : undefined}>
        {payload && f ? (
          <>
            <b>{payload.subjects.length}</b> subjects · <b>{targets}</b> targets · declaration{' '}
            <b>{f.sources.declaration.commit ?? '—'}</b> · generated <b>{utcStamp(payload.generated_at)}</b>
            {source === 'live' && loadedAgo != null && (
              <> · loaded {loadedAgo < 60 ? `${loadedAgo}s` : `${Math.round(loadedAgo / 60)}m`} ago</>
            )}
          </>
        ) : (
          <span className="muted">no payload</span>
        )}
      </div>

      <div className="header-actions">
        <SourceChip source={source} payload={payload} now={now} />
        <button type="button" className="btn" onClick={onReload}>
          Reload
        </button>
        <a className="btn" href={helpHash}>
          Help
        </a>
      </div>
    </header>
  );
}

// Names the tier in use, so a copy is never read as the live fleet.
function SourceChip({ source, payload, now }: { source: Source | null; payload: FleetPayload | null; now: number }) {
  if (source === 'live') {
    return (
      <span className="chip-live" title="Served by the running console service.">
        <i aria-hidden="true" />
        LIVE
      </span>
    );
  }
  if (source === 'bundle') {
    const age = payload ? sinceText(payload.generated_at, now) : null;
    return (
      <span className="chip-bundle" title="A static copy written by console_server.py export. It does not update.">
        EXPORTED BUNDLE
        {payload && (
          <span className="chip-sub">
            generated {utcStamp(payload.generated_at)}
            {age ? ` · ${age} old` : ''}
          </span>
        )}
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
