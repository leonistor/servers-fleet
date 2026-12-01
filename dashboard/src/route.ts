// The dashboard's address, in the console's own idiom (`ui/src/App.tsx` uses
// `#/node/<target>`). A subject is linkable, and the back button closes the
// sheet because every navigation is a history entry.
//
//   #/subjects              the subject list
//   #/topology              the topology
//   #/logs                  the event feed
//   #/subject/<kind>/<name> a subject, with its sheet open
//
// A subject's address does not name the view it is opened over: the sheet is
// an overlay, and the reader stays where they were. A link pasted from
// elsewhere lands on the subject list, which is the default view.
//
// Nothing here reaches the service. A route says what the page is looking at,
// and the page only ever reads.

export type View = 'subjects' | 'topology' | 'logs';

export interface SubjectRef {
  kind: string;
  name: string;
}

export interface Route {
  view: View;
  subject: SubjectRef | null;
}

const SUBJECT_PREFIX = '/subject/';

function decode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    // A hand-typed address is not worth crashing over.
    return value;
  }
}

export function parseHash(hash: string): Route {
  const raw = hash.startsWith('#') ? hash.slice(1) : hash;
  if (raw.startsWith(SUBJECT_PREFIX)) {
    const rest = raw.slice(SUBJECT_PREFIX.length);
    const slash = rest.indexOf('/');
    if (slash > 0) {
      return {
        view: 'subjects',
        subject: { kind: decode(rest.slice(0, slash)), name: decode(rest.slice(slash + 1)) },
      };
    }
    return { view: 'subjects', subject: null };
  }
  if (raw === '/topology') return { view: 'topology', subject: null };
  if (raw === '/logs') return { view: 'logs', subject: null };
  return { view: 'subjects', subject: null };
}

export function hashFor(route: Route): string {
  if (route.subject) {
    return `#${SUBJECT_PREFIX}${encodeURIComponent(route.subject.kind)}/${encodeURIComponent(route.subject.name)}`;
  }
  return `#/${route.view}`;
}

/** The address the list lives at — the one before the hash. */
export function listUrl(): string {
  return window.location.pathname + window.location.search;
}
