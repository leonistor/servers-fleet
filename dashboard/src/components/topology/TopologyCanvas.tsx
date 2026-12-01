import { useEffect, useRef } from 'react';
import {
  Background,
  BackgroundVariant,
  FlowingerCore,
  ViewportPortal,
  a11yFeature,
  edgePathsFeature,
  eventsFeature,
  panKeyFeature,
  smoothFeature,
  useReactFlow,
  zoomKeyFeature,
} from 'flowinger';
import { cn } from 'cn';
import { nodeTypes } from './nodes';
import type { EdgeFamily, TopologyModel } from './graph';

/**
 * The canvas.
 *
 * `FlowingerCore` with the features this view needs and none of the ones it
 * does not: no dragging (a read-only graph), no connecting, no deleting, no
 * selection box, no editing. What is left is the pan, the zoom, the cards and
 * the accessibility — a fraction of the everything-on `ReactFlow` export, and
 * the reason the bundle does not carry features nothing here can reach.
 */
const FEATURES = [
  edgePathsFeature,
  eventsFeature,
  panKeyFeature,
  zoomKeyFeature,
  a11yFeature,
  smoothFeature,
];

// One colour and one stroke pattern per family. The pattern is what reads at a
// glance: solid is routing, a long dash is a copy into the only durable store,
// a dotted teal is a cache, and a fine dotted thread is a subject hanging off
// a target. The mirror's own words are on the edge, because "cache, not a
// copy" is a difference and not a decoration.
const STYLE: Record<
  EdgeFamily,
  { stroke: string; dash?: string; width: number; cap: 'butt' | 'round'; marker: string }
> = {
  routes: { stroke: 'var(--edge-routes)', width: 1.5, cap: 'butt', marker: 'arrow-routes' },
  capture: { stroke: 'var(--edge-capture)', dash: '7 5', width: 1.5, cap: 'butt', marker: 'arrow-capture' },
  mirror: { stroke: 'var(--edge-mirror)', dash: '2 4', width: 2.25, cap: 'round', marker: 'arrow-mirror' },
  'runs-on': { stroke: 'var(--edge-runs-on)', dash: '1 4', width: 1.5, cap: 'round', marker: 'arrow-runs-on' },
};

export function TopologyCanvas({
  model,
  onSelect,
  onPaneClick,
  coveredWidth,
}: {
  model: TopologyModel;
  onSelect: (id: string) => void;
  onPaneClick: () => void;
  /** How much of the canvas the sheet covers, so the graph can be framed clear of it. */
  coveredWidth: number;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);

  return (
    <div ref={wrapRef} className="relative h-full w-full overflow-hidden" aria-label="Fleet topology">
      <FlowingerCore
        features={FEATURES}
        nodes={model.nodes}
        edges={[]}
        nodeTypes={nodeTypes}
        minZoom={0.2}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag
        zoomOnDoubleClick={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => onSelect(node.id)}
        onPaneClick={onPaneClick}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="var(--border)" />
        {/* The relationships are ours, not the renderer's: hand-computed SVG in
            flow coordinates, drawn above the cards so a label is never covered
            by a node and never depends on the renderer's own routing. */}
        <ViewportPortal>
          <svg className="topology-edge-layer" width="1" height="1" aria-hidden="true">
            <defs>
              {(Object.keys(STYLE) as EdgeFamily[]).map((family) => (
                <marker
                  key={family}
                  id={STYLE[family].marker}
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 0 L 10 5 L 0 10 z" fill={STYLE[family].stroke} />
                </marker>
              ))}
            </defs>
            {model.edges.map((edge) => {
              const style = STYLE[edge.family];
              return (
                <path
                  key={edge.id}
                  d={edge.d}
                  fill="none"
                  stroke={style.stroke}
                  strokeWidth={style.width}
                  strokeDasharray={style.dash}
                  strokeLinecap={style.cap}
                  markerEnd={`url(#${style.marker})`}
                />
              );
            })}
          </svg>
          {model.chips.map((chip) => (
            <div
              key={chip.id}
              className={cn('topology-chip', `topology-chip-${chip.family}`)}
              style={{ transform: `translate(${chip.x}px, ${chip.y}px) translate(-50%, -50%)` }}
            >
              {chip.lines.map((line) => (
                <span key={line}>{line}</span>
              ))}
            </div>
          ))}
        </ViewportPortal>
        <Refit bounds={model.bounds} wrapRef={wrapRef} coveredWidth={coveredWidth} />
      </FlowingerCore>
    </div>
  );
}

/**
 * The graph is framed in the part of the canvas the sheet does not cover.
 *
 * The console refits when its drawer opens, because the drawer takes width
 * from the canvas. The dashboard's sheet is an overlay: the canvas keeps its
 * size and the sheet covers its right, so the same need is met by framing the
 * graph into what is still visible — otherwise half of it sits under the
 * sheet. The bounds are the layout's own, so the framing does not depend on
 * the renderer having measured anything.
 */
function Refit({
  bounds,
  wrapRef,
  coveredWidth,
}: {
  bounds: { x: number; y: number; width: number; height: number };
  wrapRef: React.RefObject<HTMLDivElement | null>;
  coveredWidth: number;
}) {
  const flow = useReactFlow();

  useEffect(() => {
    const element = wrapRef.current;
    if (!element) return;
    let timer = 0;

    const frame = () => {
      const width = element.clientWidth;
      const height = element.clientHeight;
      if (width < 40 || height < 40) return;
      const visible = Math.max(320, width - coveredWidth);
      const margin = 36;
      const zoom = Math.max(
        0.2,
        Math.min((visible - margin) / Math.max(bounds.width, 1), (height - margin) / Math.max(bounds.height, 1), 1.1),
      );
      const cx = bounds.x + bounds.width / 2;
      const cy = bounds.y + bounds.height / 2;
      void flow.setViewport(
        { x: visible / 2 - cx * zoom, y: height / 2 - cy * zoom, zoom },
        { duration: 240, interpolate: 'smooth' },
      );
    };

    const observer = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(frame, 220);
    });
    observer.observe(element);
    timer = window.setTimeout(frame, 160);

    return () => {
      observer.disconnect();
      window.clearTimeout(timer);
    };
  }, [flow, wrapRef, bounds, coveredWidth]);

  return null;
}
