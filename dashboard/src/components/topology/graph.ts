import * as dagre from '@dagrejs/dagre';
import type { Node } from 'flowinger';
import type { FleetEdge, FleetNode } from '@/fleet';
import type { Subject, SubjectKind } from '@/subjects';

/**
 * The fleet's shape, drawn.
 *
 * Four families of edge, and the difference between them is the point:
 *
 *   routes    traffic reaches a target from the internet
 *   capture   a target's data is copied into the repository — the only copy
 *   mirror    a target's data is copied into the *mirror*, which is a cache
 *   runs on   a stack, app or instrument lives on a target
 *
 * The first three come from the payload's own `edges`. The fourth is the
 * subject's own `target` — a value the declaration already holds, not a thing
 * invented here.
 *
 * The layout is dagre over the payload's own order, so the same declaration
 * draws the same picture: a change in the drawing means a change in the fleet.
 * The edges are hand-computed SVG in flow coordinates, drawn in a
 * `ViewportPortal` above the cards — the renderer draws the cards and the
 * pan/zoom, and the relationships are ours.
 */

export type EdgeFamily = 'routes' | 'capture' | 'mirror' | 'runs-on';

export const EDGE_FAMILIES: EdgeFamily[] = ['routes', 'capture', 'mirror', 'runs-on'];

export interface TopologyItem {
  id: string;
  type: 'target' | 'subject' | 'external';
  name: string;
  /** The subject kind, for the route the sheet opens on. */
  subjectKind: SubjectKind | null;
  /** For a subject: the target it runs on. */
  runsOn: string | null;
  health: string | null;
  risk: string | null;
  role: string | null;
  external: boolean;
  measured: boolean;
  mirror: boolean;
  subject: Subject | null;
  node: FleetNode | null;
  width: number;
  height: number;
}

export interface TopologyEdge {
  id: string;
  family: EdgeFamily;
  from: string;
  to: string;
  label: string | null;
  /** SVG path data, in flow coordinates. */
  d: string;
}

export interface TopologyChip {
  id: string;
  family: EdgeFamily;
  x: number;
  y: number;
  lines: string[];
}

export interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
  cx: number;
  cy: number;
}

export interface TopologyModel {
  nodes: Node[];
  edges: TopologyEdge[];
  chips: TopologyChip[];
  bounds: { x: number; y: number; width: number; height: number };
  items: Map<string, TopologyItem>;
}

export const TARGET_W = 252;
export const TARGET_H = 108;
export const SUBJECT_W = 204;
export const SUBJECT_H = 64;
export const EXTERNAL_W = 188;
export const EXTERNAL_H = 64;

// How far above or below a card's centre line a stub leaves it. The two
// families that share a source leave on opposite sides, so a capture and a
// mirror out of the same target never overlap.
const STUB = 17;

export function subjectId(kind: SubjectKind, name: string): string {
  return `${kind}:${name}`;
}

/** The route the sheet opens on for a node. */
export function subjectRoute(item: TopologyItem): { kind: SubjectKind; name: string } | null {
  if (item.subjectKind === null) return null;
  return { kind: item.subjectKind, name: item.name };
}

export function buildTopology(
  fleetNodes: FleetNode[],
  fleetEdges: FleetEdge[],
  subjects: Subject[],
): TopologyModel {
  const items: TopologyItem[] = [];

  for (const node of fleetNodes) {
    items.push({
      id: node.target,
      type: node.external ? 'external' : 'target',
      name: node.target,
      subjectKind: node.external ? null : 'target',
      runsOn: null,
      health: node.health,
      risk: node.risk,
      role: node.role,
      external: node.external,
      measured: node.measured,
      mirror: node.mirror,
      subject: null,
      node,
      width: node.external ? EXTERNAL_W : TARGET_W,
      height: node.external ? EXTERNAL_H : TARGET_H,
    });
  }

  for (const subject of subjects) {
    if (subject.kind === 'target') {
      // A target's card is the payload node's; the subject row is what the
      // sheet opens on. The node's health word wins, so the two payloads
      // cannot disagree about a target in the picture.
      const item = items.find((entry) => entry.id === subject.name);
      if (item) item.subject = subject;
      continue;
    }
    items.push({
      id: subjectId(subject.kind, subject.name),
      type: 'subject',
      name: subject.name,
      subjectKind: subject.kind,
      runsOn: subject.target,
      health: subject.health,
      risk: null,
      role: null,
      external: false,
      measured: true,
      mirror: false,
      subject,
      node: null,
      width: SUBJECT_W,
      height: SUBJECT_H,
    });
  }

  const byId = new Map(items.map((item) => [item.id, item]));

  // --- the layout ---------------------------------------------------------

  const graph = new dagre.graphlib.Graph();
  graph.setGraph({ rankdir: 'LR', nodesep: 26, ranksep: 190, marginx: 40, marginy: 40 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const item of items) graph.setNode(item.id, { width: item.width, height: item.height });

  // A mirror is a cache of the repository, not a stage before it. Its capture
  // edge is drawn, but it is left out of the ranking so the mirror sits beside
  // the repository instead of one column past it. (The console's rule.)
  const mirrors = new Set(items.filter((item) => item.mirror).map((item) => item.id));
  for (const edge of fleetEdges) {
    if (edge.kind === 'capture' && mirrors.has(edge.from)) continue;
    if (graph.hasNode(edge.from) && graph.hasNode(edge.to)) graph.setEdge(edge.from, edge.to);
  }
  // The runs-on edge: the subject lives on its target, so the subject is the
  // source and the target is the sink.
  for (const item of items) {
    if (item.type !== 'subject' || item.runsOn === null) continue;
    if (graph.hasNode(item.id) && graph.hasNode(item.runsOn)) graph.setEdge(item.id, item.runsOn);
  }
  dagre.layout(graph);

  const boxes = new Map<string, Box>();
  const flowNodes: Node[] = items.map((item) => {
    const point = graph.node(item.id);
    const x = Math.round(point.x - item.width / 2);
    const y = Math.round(point.y - item.height / 2);
    boxes.set(item.id, {
      left: x,
      right: x + item.width,
      top: y,
      bottom: y + item.height,
      cx: point.x,
      cy: point.y,
    });
    return {
      id: item.id,
      type: item.type,
      position: { x, y },
      data: { item },
      width: item.width,
      height: item.height,
      draggable: false,
      selectable: false,
      focusable: false,
    };
  });

  // --- the edges ----------------------------------------------------------

  const edges: TopologyEdge[] = [];
  const chips: TopologyChip[] = [];
  const box = (id: string): Box => boxes.get(id)!;

  const known = (edge: FleetEdge) => boxes.has(edge.from) && boxes.has(edge.to);

  // Routes: the internet fans into the machines. Each leaves the internet on
  // its own line, so three routes read as three.
  const routeEdges = fleetEdges.filter((edge) => edge.kind === 'routes' && known(edge));
  const routesBySource = new Map<string, FleetEdge[]>();
  for (const edge of routeEdges) routesBySource.set(edge.from, [...(routesBySource.get(edge.from) ?? []), edge]);
  for (const [source, group] of routesBySource) {
    const from = box(source);
    group.forEach((edge, index) => {
      const to = box(edge.to);
      const y = from.cy + (index - (group.length - 1) / 2) * 15;
      const mid = (from.right + to.left) / 2;
      edges.push({
        id: `routes:${edge.from}>${edge.to}`,
        family: 'routes',
        from: edge.from,
        to: edge.to,
        label: edge.label,
        d: `M ${from.right} ${y} H ${mid} V ${to.cy} H ${to.left}`,
      });
      chips.push({
        id: `routes-chip:${edge.to}`,
        family: 'routes',
        x: (from.right + mid) / 2,
        y: y - 13,
        lines: edge.label ? [edge.label] : [],
      });
    });
  }

  // Captures: every target that the repository can restore from, one bus into
  // it. The bus is the middle of the gap, so it never touches the mirror's
  // trunk further right. A source in the repository's own column — the
  // mirror — loops around it, because there is no side to come in from.
  const captureEdges = fleetEdges.filter((edge) => edge.kind === 'capture' && known(edge));
  for (const [sink, group] of groupBySink(captureEdges)) {
    const to = box(sink);
    const forward = group.filter((edge) => box(edge.from).right <= to.left);
    const looping = group.filter((edge) => box(edge.from).right > to.left);
    if (forward.length > 0) {
      const rail = Math.max(...forward.map((edge) => box(edge.from).right));
      const bus = rail + (to.left - rail) / 2;
      for (const edge of forward) {
        const from = box(edge.from);
        const y = from.cy + STUB;
        edges.push({
          id: `capture:${edge.from}>${sink}`,
          family: 'capture',
          from: edge.from,
          to: sink,
          label: edge.label,
          d: `M ${from.right} ${y} H ${bus} V ${to.cy} H ${to.left}`,
        });
        chips.push({
          id: `capture-chip:${edge.from}`,
          family: 'capture',
          x: (from.right + bus) / 2,
          y: y - 13,
          lines: edge.label ? [edge.label] : [],
        });
      }
    }
    for (const edge of looping) {
      const from = box(edge.from);
      const y = from.cy + STUB;
      const loop = from.right + 40;
      edges.push({
        id: `capture:${edge.from}>${sink}`,
        family: 'capture',
        from: edge.from,
        to: sink,
        label: edge.label,
        d: `M ${from.right} ${y} H ${loop} V ${to.cy} H ${to.right}`,
      });
      chips.push({
        id: `capture-chip:${edge.from}`,
        family: 'capture',
        x: loop,
        y: (y + to.cy) / 2,
        lines: edge.label ? [edge.label] : [],
      });
    }
  }

  // Mirrors: the caches of the repository. One trunk per sink, the stubs
  // leaving above the centre line, and one label for the whole group — the
  // words "cache, not a copy" are the difference the console insists on.
  const mirrorEdges = fleetEdges.filter((edge) => edge.kind === 'mirror' && known(edge));
  for (const [sink, group] of groupBySink(mirrorEdges)) {
    const to = box(sink);
    const rail = Math.max(...group.map((edge) => box(edge.from).right));
    const trunk = rail + (to.left - rail) * 0.88;
    const stubYs: number[] = [];
    for (const edge of group) {
      const from = box(edge.from);
      const y = from.cy - STUB;
      stubYs.push(y);
      edges.push({
        id: `mirror:${edge.from}>${sink}`,
        family: 'mirror',
        from: edge.from,
        to: sink,
        label: edge.label,
        d: `M ${from.right} ${y} H ${trunk} V ${to.cy} H ${to.left}`,
      });
    }
    chips.push({
      id: `mirror-chip:${sink}`,
      family: 'mirror',
      x: (rail + trunk) / 2,
      y: Math.min(...stubYs) - 26,
      lines: [`${group[0]?.label ?? 'mirror'} ×${group.length}`, 'cache, not a copy'],
    });
  }

  // Runs on: the subject points at the target it lives on. A curve, not an
  // elbow: a dozen elbows in the same gap would draw one bus and read as a
  // chain, and these are a dozen separate relationships. No label either —
  // there are a dozen of them and the legend names the family.
  for (const item of items) {
    if (item.type !== 'subject' || item.runsOn === null) continue;
    const from = box(item.id);
    const to = box(item.runsOn);
    const reach = Math.max(40, (to.left - from.right) / 2);
    edges.push({
      id: `runs-on:${item.id}>${item.runsOn}`,
      family: 'runs-on',
      from: item.id,
      to: item.runsOn,
      label: null,
      d: `M ${from.right} ${from.cy} C ${from.right + reach} ${from.cy}, ${to.left - reach} ${to.cy}, ${to.left} ${to.cy}`,
    });
  }

  // --- the bounds ---------------------------------------------------------

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const item of items) {
    const b = box(item.id);
    minX = Math.min(minX, b.left);
    minY = Math.min(minY, b.top);
    maxX = Math.max(maxX, b.right);
    maxY = Math.max(maxY, b.bottom);
  }
  if (!Number.isFinite(minX)) {
    minX = 0;
    minY = 0;
    maxX = 0;
    maxY = 0;
  }

  return {
    nodes: flowNodes,
    edges,
    chips,
    bounds: { x: minX, y: minY, width: maxX - minX, height: maxY - minY },
    items: byId,
  };
}

function groupBySink(edges: FleetEdge[]): Map<string, FleetEdge[]> {
  const groups = new Map<string, FleetEdge[]>();
  for (const edge of edges) groups.set(edge.to, [...(groups.get(edge.to) ?? []), edge]);
  return groups;
}
