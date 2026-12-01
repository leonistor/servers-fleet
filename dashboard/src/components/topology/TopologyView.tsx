import { useMemo } from 'react';
import type { FleetPayload } from '@/data';
import { parseFleetEdges, parseFleetNodes } from '@/fleet';
import { parseSubjects } from '@/subjects';
import { TopologyCanvas } from './TopologyCanvas';
import { TopologyLegend } from './TopologyLegend';
import { buildTopology, subjectRoute } from './graph';

/**
 * The topology: every declared subject, where it lives, and what the fleet
 * copies where.
 *
 * The machines and the relationships between them come from the console's own
 * `nodes` and `edges`. The stacks, apps and instruments come from `subjects`,
 * and the edge that ties one to its target is the subject's own `target` — a
 * value the declaration already holds. Nothing here is invented.
 */
export function TopologyView({
  payload,
  onSelect,
  onPaneClick,
  coveredWidth,
}: {
  payload: FleetPayload | null;
  onSelect: (kind: string, name: string) => void;
  onPaneClick: () => void;
  coveredWidth: number;
}) {
  const model = useMemo(() => {
    const nodes = parseFleetNodes(payload?.nodes);
    const edges = parseFleetEdges(payload?.edges);
    const subjects = parseSubjects(payload?.subjects).subjects;
    return buildTopology(nodes, edges, subjects);
  }, [payload]);

  const select = (id: string) => {
    const item = model.items.get(id);
    if (!item) return;
    const route = subjectRoute(item);
    // The two externals are not subjects — they are the internet and the
    // repository — so there is no sheet to open for them.
    if (!route) return;
    onSelect(route.kind, route.name);
  };

  if (model.nodes.length === 0) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center p-8">
        <p className="text-sm text-muted-foreground">
          The payload holds no nodes to draw — the declaration and the observation are both missing.
        </p>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <TopologyCanvas
          model={model}
          onSelect={select}
          onPaneClick={onPaneClick}
          coveredWidth={coveredWidth}
        />
      </div>
      <TopologyLegend />
    </div>
  );
}
