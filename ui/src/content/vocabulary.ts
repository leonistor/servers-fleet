// The fleet's words, in one place.
//
// The console shows five nouns, four risk classes, four health words, the ages
// they are judged by and the rule the whole app stands on. Two screens render
// them — the overview's short form and the help page's long form — so the copy
// lives here and nowhere else. A second copy would let the two screens drift
// apart, which is the one failure a vocabulary is supposed to prevent.
//
// Nothing here is a judgement: every meaning below is the fleet's own, moved
// from where it used to live. The health words and the risk classes were read
// by the legend's modal, which is gone; the not-measured sentence sat in the
// subject reader. They are here now, once, and the two screens below render
// this file rather than their own words.

import type { Health, Risk } from '../types';

export interface Term {
  term: string;
  meaning: string;
}

// --- the nouns ---------------------------------------------------------------

export const NOUNS: Term[] = [
  {
    term: 'target',
    meaning:
      'A declared place the fleet runs on, with its own risk class, its own routes and its own captures.',
  },
  {
    term: 'stack',
    meaning:
      'A self-hosted compose app, declared by its own directory: a compose file, a purpose and a marker beside it.',
  },
  {
    term: 'app',
    meaning: 'A deployment behind a route, declared with the purpose it serves and a note.',
  },
  {
    term: 'instrument',
    meaning:
      'A utility that runs on the workstation beside the fleet rather than in it. Nothing in the fleet observes it.',
  },
  {
    term: 'subject',
    meaning: 'Any one of the four above, listed together — the inventory the console reads.',
  },
];

// --- the health words --------------------------------------------------------

export const HEALTH_MEANING: Record<Health, string> = {
  contradicted: 'The target disagrees with the declaration (exposed, undeclared, missing, unbacked).',
  silent: 'Something that should have reported did not: a stale capture, a mirror, a heartbeat that never arrived.',
  degraded: 'It is what it says, with a clock on it: a pending reboot, upgradable packages, a full disk.',
  ok: 'Declared, observed, reporting. Nothing wrong that drift can see.',
};

export const NOT_MEASURED_MEANING =
  'Nothing observes an instrument — no snapshot, unit or capture — so it carries no health word. Not a fault.';

/**
 * The payload's own reason categories, in plain words.
 *
 * The overview names why something is wrong, but it shows no technical value
 * below the band: the payload's detail names the unit, the image or the port
 * that disagreed. The category says the same thing without the value, and the
 * subject's page still carries the detail in full.
 */
export const REASON_PHRASES: Record<string, string> = {
  // a subject's own comparison
  'declared-vs-observed': 'the declaration and the observation disagree',
  unobserved: 'nothing observed it',
  unobservable: 'nothing observes it',
  // a target's judgement, by the category the payload carries
  undeclared: 'the declaration does not name it',
  missing: 'it is declared, and it is not there',
  exposed: 'something it declares faces the outside',
  unbacked: 'its capture is not declared',
  unrendered: 'its capture was not rendered',
  unreachable: 'it could not be reached',
  stale: 'the record is older than it should be',
  absent: 'nothing arrived at all',
  failed: 'the last report was a failure',
  probe: 'the probe did not answer',
  reboot: 'a reboot is pending',
  upgrades: 'packages are upgradable',
  disk: 'the disk is filling up',
  security: 'a security check did not pass',
};

export const REASON_FALLBACK = 'the fleet flagged it';

// --- the risk classes --------------------------------------------------------

export const RISK_MEANING: Record<Risk, string> = {
  customer: 'The paying customer’s live site. Changes need approval in words. A plan is not approval.',
  internal: 'Our own targets. Changes are derived from reviewed deploy files and canaried on one target first.',
  scratch: 'Disposable. Changes are free; a rebuild is the recovery.',
  external: 'Not a target. A public endpoint or the off-box repository.',
};

// --- the ages ----------------------------------------------------------------

export const AGES: Term[] = [
  {
    term: 'A snapshot',
    meaning: 'Older than 24 hours is stale. A stale banner names the age on every screen, and it cannot be dismissed.',
  },
  {
    term: 'A capture',
    meaning: 'Older than 36 hours is silent: the target stopped reporting what it should.',
  },
  {
    term: 'A route probe',
    meaning: 'Older than 10 minutes is stale, and its result is then about the past.',
  },
  {
    term: 'A push heartbeat',
    meaning: 'Judged by its own window, which the payload carries. A heartbeat that never arrived is silent.',
  },
  {
    term: 'The other scheduled jobs',
    meaning:
      'Each is judged by its own limit: the mirror after 36 hours, the check after 8 days, the drill after 35 days, the second copy after 8 days and the security watch after 8 days.',
  },
];

// --- the rule ----------------------------------------------------------------

export const READ_ONLY =
  'Every change in the fleet comes from a reviewed deploy file, and a click in the console is not one.';

export const EXPLANATIONS: Term[] = [
  {
    term: 'A stack’s disk',
    meaning:
      'That stack’s own cost, not a fleet total: an image’s layers are shared by every stack that runs it.',
  },
  {
    term: 'A memory figure',
    meaning: 'A point sample taken when the console looked, not an average.',
  },
  {
    term: 'Not measured',
    meaning:
      'A state: nothing observes an instrument, so it has no health word to earn, and it is never counted as healthy.',
  },
];

export const RUNBOOKS = 'docs/runbooks/';

// --- the keys ----------------------------------------------------------------

export const KEYS: Term[] = [
  {
    term: '/',
    meaning:
      'focuses the ledger’s name filter, and only on the Subjects screen. It does nothing anywhere else.',
  },
  { term: 'esc', meaning: 'closes an open target drawer.' },
];

// --- what the two screens render ---------------------------------------------

/** The overview's one line of vocabulary. The names only; help holds the meanings. */
export const VOCABULARY_SHORT =
  'target · stack · app · instrument · subject · risk classes · health words';

export const PURPOSE_NOT_DECLARED = 'purpose not declared';

/**
 * What the overview says when the payload carries no subject at all.
 *
 * A payload written before subjects were projected — or an empty fleet — must
 * not read as a fleet that agrees with itself, so the overview says the payload
 * is empty and lists nothing. `null` means the payload carries subjects and the
 * normal screen is drawn.
 */
export function emptyPayloadSentence(payload: { subjects: readonly unknown[] }): string | null {
  if (payload.subjects.length > 0) return null;
  return 'This payload carries no subjects. Nothing is listed below the band because nothing was declared, not because nothing is wrong.';
}
