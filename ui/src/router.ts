// One address space for the merged app.
//
// The hash is the route. A link is a plain anchor, so the browser's back button and
// a pasted address behave the way a reader expects; nothing here pushes state by
// hand except the one redirect below.
//
// The console's retired `#/node/<target>` is not broken: it is rewritten to
// `#/target/<target>` in the same history entry. `replaceState` changes the spelling
// of the entry the reader is already on, so an old bookmark lands on the machine it
// names without adding a step they did not take.

import { useEffect, useState } from 'react';

/** The addresses the app serves. */
export const overviewHash = '#/';
export const subjectsHash = '#/subjects';
export const helpHash = '#/help';

/**
 * The two routes that carry something: a subject's kind and name, a target's name.
 * Every other route is its own name, so `parseHash('#/')` is `overview` and a
 * reader who asks what a hash means gets a word, not a shape.
 */
export type Route =
  | 'overview'
  | 'subjects'
  | 'help'
  | 'targets'
  | 'activity'
  | { view: 'subject'; kind: string; name: string }
  | { view: 'target'; target: string };

export function isParamRoute(route: Route): route is { view: 'subject'; kind: string; name: string } | { view: 'target'; target: string } {
  return typeof route === 'object';
}

function decode(value: string): string | null {
  try {
    const decoded = decodeURIComponent(value);
    return decoded.length > 0 ? decoded : null;
  } catch {
    return null;
  }
}

export function targetHash(target: string): string {
  return `#/target/${encodeURIComponent(target)}`;
}

export function subjectHash(kind: string, name: string): string {
  return `#/subject/${encodeURIComponent(kind)}/${encodeURIComponent(name)}`;
}

/**
 * The route a hash names. Total: every hash gets a route, and a hash nothing
 * claims opens the overview, so no reader lands on a blank screen.
 */
export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#/, '');

  if (raw.startsWith('/subject/')) {
    const rest = raw.slice('/subject/'.length);
    const slash = rest.indexOf('/');
    if (slash > 0) {
      const kind = decode(rest.slice(0, slash));
      const name = decode(rest.slice(slash + 1));
      if (kind !== null && name !== null) {
        return { view: 'subject', kind, name };
      }
    }
  }

  if (raw.startsWith('/node/')) {
    const target = decode(raw.slice('/node/'.length));
    if (target !== null) return { view: 'target', target };
  }

  if (raw.startsWith('/target/')) {
    const target = decode(raw.slice('/target/'.length));
    if (target !== null) return { view: 'target', target };
  }

  if (raw === '/subjects' || raw === '/subjects/') return 'subjects';

  if (raw === '/help' || raw === '/help/') return 'help';

  if (raw === '/targets' || raw === '/targets/') return 'targets';

  if (raw === '/activity' || raw === '/activity/') return 'activity';

  return 'overview';
}

/**
 * Whether the hash is the retired `#/node/<target>` spelling. The route it names
 * is the same one; only the address in the bar is rewritten.
 */
export function isLegacyTargetHash(hash: string): boolean {
  return hash.replace(/^#/, '').startsWith('/node/');
}

function readRoute(): Route {
  const parsed = parseHash(window.location.hash);
  if (isLegacyTargetHash(window.location.hash) && isParamRoute(parsed) && parsed.view === 'target') {
    window.history.replaceState(null, '', targetHash(parsed.target));
  }
  return parsed;
}

export function useHashRoute(): Route {
  const [route, setRoute] = useState<Route>(readRoute);

  useEffect(() => {
    const onChange = () => setRoute(readRoute());
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);

  return route;
}

/** A normal navigation: one new history entry, exactly as a clicked anchor would. */
export function navigate(hash: string): void {
  if (window.location.hash !== hash) window.location.hash = hash;
}

/**
 * Rewrite the current entry and tell the route reader about it. `replaceState` fires
 * no `hashchange`, so the event is dispatched explicitly; without it the address and
 * the screen would disagree.
 */
export function replaceHash(hash: string): void {
  if (window.location.hash === hash) return;
  window.history.replaceState(null, '', hash);
  window.dispatchEvent(new Event('hashchange'));
}
