import { HealthWord } from '@/components/subjects/HealthWord';
import { HEALTH_WORDS } from '@/subjects';
import type { EdgeFamily } from './graph';

const FAMILY_WORD: Record<EdgeFamily, { title: string; detail: string }> = {
  routes: { title: 'routes', detail: 'traffic reaches a target' },
  capture: { title: 'capture', detail: 'a copy into the repository — the only copy' },
  mirror: { title: 'mirror', detail: 'a cache of the repository, not a copy of it' },
  'runs-on': { title: 'runs on', detail: 'a subject lives on a target' },
};

// The same strokes the canvas draws, so the legend is a key to the picture and
// not a description of it.
const SAMPLE: Record<EdgeFamily, { dash?: string; width: number; colour: string }> = {
  routes: { width: 1.5, colour: 'var(--edge-routes)' },
  capture: { dash: '7 5', width: 1.5, colour: 'var(--edge-capture)' },
  mirror: { dash: '2 4', width: 2.25, colour: 'var(--edge-mirror)' },
  'runs-on': { dash: '1 4', width: 1.5, colour: 'var(--edge-runs-on)' },
};

/**
 * The key to the picture: the four families of edge and the four health words.
 *
 * It is a strip under the canvas and not a panel over it — a legend that
 * covers a card is a legend that hides the thing it names.
 */
export function TopologyLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-border px-5 py-2">
      {(Object.keys(FAMILY_WORD) as EdgeFamily[]).map((family) => (
        <div key={family} className="flex items-center gap-2">
          <svg width="30" height="8" aria-hidden="true" className="shrink-0 overflow-visible">
            <line
              x1="1"
              y1="4"
              x2="29"
              y2="4"
              stroke={SAMPLE[family].colour}
              strokeWidth={SAMPLE[family].width}
              strokeDasharray={SAMPLE[family].dash}
              strokeLinecap={family === 'routes' ? 'butt' : 'round'}
            />
          </svg>
          <span className="flex flex-col leading-tight">
            <span className="font-mono text-[10px] text-foreground/90">{FAMILY_WORD[family].title}</span>
            <span className="text-[10px] text-muted-foreground">{FAMILY_WORD[family].detail}</span>
          </span>
        </div>
      ))}
      <div className="flex items-center gap-3 border-l border-border pl-6">
        {HEALTH_WORDS.map((health) => (
          <HealthWord key={health} health={health} />
        ))}
      </div>
    </div>
  );
}
