import { cn } from 'cn';
import { HEALTH_WORDS, type Health } from '@/subjects';

// The fleet's five words, and the colour each one wears. The colour repeats
// the word; it never replaces it. The rule's shape repeats it too — solid for
// a disagreement, dashed for an absence — the way the console draws it.
const HEALTH_TEXT: Record<Health, string> = {
  contradicted: 'text-contra',
  silent: 'text-silent',
  degraded: 'text-degraded',
  ok: 'text-ok',
};

const HEALTH_RULE: Record<Health, string> = {
  contradicted: 'border-l-[3px] border-l-contra',
  silent: 'border-l-[2px] border-l-dashed border-l-silent',
  degraded: 'border-l-[2px] border-l-degraded',
  ok: 'border-l-[1px] border-l-ok',
};

export function isHealthWord(value: string): value is Health {
  return (HEALTH_WORDS as readonly string[]).includes(value);
}

export function healthTextClass(health: string): string {
  return isHealthWord(health) ? HEALTH_TEXT[health] : 'text-muted-foreground';
}

/**
 * The rule that encodes a health word on the side of a thing — the console's
 * outline encoding, as a border: solid for a disagreement, dashed for an
 * absence, and the width says how loud it is.
 */
export function healthRuleClass(health: string): string {
  return isHealthWord(health) ? HEALTH_RULE[health] : 'border-l-[1px] border-l-muted-foreground/40';
}

/**
 * The health word, as a word. The rule beside it is the console's outline
 * encoding — width and dash for the state — so the page can be read by shape
 * as well as by hue.
 */
export function HealthWord({ health }: { health: string }) {
  const known = isHealthWord(health);
  return (
    <span className="inline-flex items-center gap-2">
      <span
        aria-hidden="true"
        className={cn('inline-block h-4 w-[3px] rounded-[1px] border-l', known ? HEALTH_RULE[health] : 'border-l-muted-foreground/40')}
      />
      <span className={cn('font-mono text-xs tracking-wide', healthTextClass(health))}>{health}</span>
    </span>
  );
}

/** The small marker a reason carries, coloured by the reason's own state. */
export function StateDot({ state }: { state: string }) {
  const colour =
    state === 'contradicted'
      ? 'bg-contra'
      : state === 'silent'
        ? 'bg-silent'
        : state === 'degraded'
          ? 'bg-degraded'
          : 'bg-ok';
  return <span aria-hidden="true" className={cn('mt-1 inline-block size-1.5 shrink-0 rounded-[1px]', colour)} />;
}
