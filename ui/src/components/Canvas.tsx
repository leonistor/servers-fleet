import { Background, BackgroundVariant, ReactFlow, ViewportPortal, useReactFlow, type Node } from '@xyflow/react';
import { useEffect, useRef, type RefObject } from 'react';
import { ExternalNode, MachineNode } from './nodes';
import type { EdgeKind, GraphModel, MachineData } from '../graph';

// Declared outside the component so React Flow never sees a new object.
const nodeTypes = { target: MachineNode, external: ExternalNode };

interface Props {
  model: GraphModel;
  // Changing this remounts the flow so it fits the width it actually has.
  fitKey: string;
  onSelect: (target: string, open: boolean) => void;
  onPaneClick: () => void;
}

// One colour and one stroke pattern per relationship. The pattern is what reads at a
// glance: solid is routing, dashed is a copy into the only durable store, dotted teal
// is a cache. The mirror label says "cache, not a copy" so the difference is printed too.
const STYLE: Record<EdgeKind, { stroke: string; dash?: string; width: number; marker: string }> = {
  routes: { stroke: '#8d96a6', width: 1.5, marker: 'arrow-routes' },
  capture: { stroke: '#7b8394', dash: '7 5', width: 1.5, marker: 'arrow-capture' },
  mirror: { stroke: '#5fbdb4', dash: '2 4', width: 2.25, marker: 'arrow-mirror' },
};

export function Canvas({ model, fitKey, onSelect, onPaneClick }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);

  return (
    <div className="canvas" ref={wrapRef} aria-label="Fleet topology">
      <ReactFlow<Node<MachineData>>
        key={fitKey}
        nodes={model.nodes}
        edges={[]}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.06, minZoom: 0.7, maxZoom: 1 }}
        minZoom={0.5}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag
        zoomOnDoubleClick={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => onSelect(node.id, true)}
        onPaneClick={onPaneClick}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#22262e" />
        {/* Edges and their labels live in flow coordinates, above the cards, so a label
            is never covered by a node and never depends on React Flow's own routing. */}
        <ViewportPortal>
          <svg className="edge-layer" width="1" height="1" aria-hidden="true">
            <defs>
              {(Object.keys(STYLE) as EdgeKind[]).map((kind) => (
                <marker
                  key={kind}
                  id={STYLE[kind].marker}
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="7"
                  markerHeight="7"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 0 L 10 5 L 0 10 z" fill={STYLE[kind].stroke} />
                </marker>
              ))}
            </defs>
            {model.paths.map((p) => (
              <path
                key={p.id}
                d={p.d}
                fill="none"
                stroke={STYLE[p.kind].stroke}
                strokeWidth={STYLE[p.kind].width}
                strokeDasharray={STYLE[p.kind].dash}
                strokeLinecap={p.kind === 'mirror' ? 'round' : 'butt'}
                markerEnd={`url(#${STYLE[p.kind].marker})`}
              />
            ))}
          </svg>
          {model.chips.map((c) => (
            <div
              key={c.id}
              className={`edge-chip edge-chip-${c.kind}`}
              style={{ transform: `translate(${c.x}px, ${c.y}px) translate(-50%, -50%)` }}
            >
              {c.lines.map((line) => (
                <span key={line}>{line}</span>
              ))}
            </div>
          ))}
        </ViewportPortal>
        <Refit wrapRef={wrapRef} />
      </ReactFlow>
    </div>
  );
}

// The drawer takes width from the canvas. Refit whenever the canvas changes size,
// after React Flow has measured it, so the topology stays whole.
function Refit({ wrapRef }: { wrapRef: RefObject<HTMLDivElement | null> }) {
  const rf = useReactFlow();
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    let timer = 0;
    const observer = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void rf.fitView({ padding: 0.06, minZoom: 0.7, maxZoom: 1, duration: 200 }), 300);
    });
    observer.observe(el);
    return () => {
      observer.disconnect();
      window.clearTimeout(timer);
    };
  }, [rf, wrapRef]);
  return null;
}
