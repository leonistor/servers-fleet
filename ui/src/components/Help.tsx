import { Fragment } from 'react';
import {
  AGES,
  EXPLANATIONS,
  HEALTH_MEANING,
  KEYS,
  NOUNS,
  NOT_MEASURED_MEANING,
  READ_ONLY,
  RISK_MEANING,
  RUNBOOKS,
  type Term,
} from '../content/vocabulary';

// Help: one page, no tabs.
//
// It replaces the legend's modal, which was a dialog over a screen rather than a
// place of its own, and it answers the questions the overview asks out loud: what
// the health words mean, what the risk classes permit, how old is too old, what
// the nouns are, and what the two keys do.
//
// Every word below comes from the vocabulary module, so this page and the
// overview's short form cannot disagree.

function Definitions({ terms }: { terms: Term[] }) {
  return (
    <dl className="help-defs">
      {terms.map((entry) => (
        <Fragment key={entry.term}>
          <dt>{entry.term}</dt>
          <dd>{entry.meaning}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

const HEALTH_TERMS: Term[] = [
  { term: 'contradicted', meaning: HEALTH_MEANING.contradicted },
  { term: 'silent', meaning: HEALTH_MEANING.silent },
  { term: 'degraded', meaning: HEALTH_MEANING.degraded },
  { term: 'ok', meaning: HEALTH_MEANING.ok },
  { term: 'not measured', meaning: NOT_MEASURED_MEANING },
];

const RISK_TERMS: Term[] = [
  { term: 'customer', meaning: RISK_MEANING.customer },
  { term: 'internal', meaning: RISK_MEANING.internal },
  { term: 'scratch', meaning: RISK_MEANING.scratch },
  { term: 'external', meaning: RISK_MEANING.external },
];

export function Help() {
  return (
    <div className="view">
      <div className="help">
        <div className="viewhead">
          <div>
            <h1>How to read this</h1>
            <p className="sub">
              The console shows what the declaration says, what the last snapshot recorded, and how old each of
              those is. These are the words it uses and what each one permits.
            </p>
          </div>
        </div>

        <div className="help-body">
          <section className="help-section">
            <h2>Health</h2>
            <p className="note">
              A health word is a verdict the fleet reached by comparing what was declared with what was observed.
              The order is fixed: a disagreement outranks an absence, and an absence outranks nothing.
            </p>
            <Definitions terms={HEALTH_TERMS} />
            <p className="note muted">
              Degraded is not a failure. It says the thing is what it claims to be, with something on a clock, so
              it is counted as pending work rather than listed as an error.
            </p>
          </section>

          <section className="help-section">
            <h2>Risk classes</h2>
            <p className="note">The class of a target decides what may be done to it, and who must say yes first.</p>
            <Definitions terms={RISK_TERMS} />
          </section>

          <section className="help-section">
            <h2>Ages</h2>
            <p className="note">
              Every age is printed on the panel it describes, and each is judged against its own limit. A banner
              names anything stale, and it cannot be dismissed.
            </p>
            <Definitions terms={AGES} />
          </section>

          <section className="help-section">
            <h2>The nouns</h2>
            <Definitions terms={NOUNS} />
          </section>

          <section className="help-section">
            <h2>Read-only</h2>
            <p className="note">{READ_ONLY}</p>
            <Definitions terms={EXPLANATIONS} />
          </section>

          <section className="help-section">
            <h2>Runbooks</h2>
            <p className="note">
              The operator steps live in the repository, under <span className="mono">{RUNBOOKS}</span>. Every
              subject's own page names the runbook that belongs to it.
            </p>
          </section>

          <section className="help-section">
            <h2>Keys</h2>
            <p className="note">
              Two keys, and only two. Row-by-row keyboard navigation is deliberately absent: this app is read in a
              glance, not kept open all day.
            </p>
            <div className="help-keys">
              {KEYS.map((entry) => (
                <Fragment key={entry.term}>
                  <kbd>{entry.term}</kbd>
                  <span>{entry.meaning}</span>
                </Fragment>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
