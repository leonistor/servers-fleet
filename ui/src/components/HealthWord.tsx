import { isHealthWord, NOT_MEASURED } from '../subjects';
import { NOT_MEASURED_MEANING } from '../content/vocabulary';

// The one health word, used everywhere: a word first, with a rule beside it whose
// width and dash repeat the state, so it reads without colour. The rule classes match
// the mock: contradicted solid 3px, silent dashed, degraded solid 2px, ok solid 1px,
// and a dotted rule for the state nothing can measure.
//
// This deliberately does not reuse the drawer's `.hw` class: that one is a bare word
// inside the existing detail tables, and adding a rule to it would shift them. One
// component, a different class; the merged drawer can adopt it when the detail surface
// is ported.

function ruleClass(health: string | null): string {
  if (health === null) return 'h-none';
  return isHealthWord(health) ? `h-${health}` : 'h-unknown';
}

export function HealthWord({ health }: { health: string | null }) {
  const title =
    health === null
      ? NOT_MEASURED_MEANING
      : isHealthWord(health)
        ? undefined
        : `“${health}” is a health word this interface does not know; it is not read as healthy.`;
  return (
    <span className={`hw-rule ${ruleClass(health)}`} title={title}>
      {health ?? NOT_MEASURED}
    </span>
  );
}

/** The figure colour for a health word, used by the glance band's headline. */
export function healthFigureClass(health: string | null): string {
  return health === null || health === '' ? '' : isHealthWord(health) ? `h-${health}` : 'h-unknown';
}
