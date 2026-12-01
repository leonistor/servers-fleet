import * as dagre from '@dagrejs/dagre';
import type { Node } from '@xyflow/react';
import type { FleetEdge, FleetNode } from './types';

export const MACHINE_W = 272;
export const MACHINE_H = 150;
export const EXTERNAL_W = 208;
export const EXTERNAL_H = 96;

// Column gap. Wide enough that every label chip fits between two columns.
const RANKSEP = 210;
// Where an edge leaves or enters a machine card, measured from its centre line.
const STUB = 40;

export interface MachineData extends Record<string, unknown> {
  node: FleetNode;
  selected: boolean;
}

export type EdgeKind = 'routes' | 'capture' | 'mirror';

export interface EdgePath {
  id: string;
  kind: EdgeKind;
  /** SVG path data in flow coordinates. */
  d: string;
}

export interface EdgeChip {
  id: string;
  kind: EdgeKind;
  x: number;
  y: number;
  lines: string[];
}

export interface GraphModel {
  nodes: Node<MachineData>[];
  paths: EdgePath[];
  chips: EdgeChip[];
}

interface Box {
  name: string;
  left: number;
  right: number;
  cy: number;
}

// Positions come from dagre over the payload's own order, and the edge geometry is
// computed from those positions. The same declaration gives the same drawing (design:
// "a diff should mean a change in the fleet").
export function buildGraph(nodes: FleetNode[], edges: FleetEdge[], selected: string | null): GraphModel {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: 'LR', nodesep: 40, ranksep: RANKSEP, marginx: 24, marginy: 24 });
  g.setDefaultEdgeLabel(() => ({}));

  for (const n of nodes) {
    const size = n.external ? { width: EXTERNAL_W, height: EXTERNAL_H } : { width: MACHINE_W, height: MACHINE_H };
    g.setNode(n.target, size);
  }
  // A mirror is a cache of the repository, not a stage before it. Its capture edge
  // is drawn, but it is left out of the ranking so the mirror sits beside the
  // repository instead of one column past it.
  const mirrors = new Set(nodes.filter((n) => n.mirror).map((n) => n.target));
  for (const e of edges) {
    if (e.kind === 'capture' && mirrors.has(e.from)) continue;
    if (g.hasNode(e.from) && g.hasNode(e.to)) g.setEdge(e.from, e.to);
  }
  dagre.layout(g);

  const boxes = new Map<string, Box>();
  const rfNodes: Node<MachineData>[] = nodes.map((n) => {
    const p = g.node(n.target);
    const w = n.external ? EXTERNAL_W : MACHINE_W;
    const h = n.external ? EXTERNAL_H : MACHINE_H;
    boxes.set(n.target, { name: n.target, left: p.x - w / 2, right: p.x + w / 2, cy: p.y });
    return {
      id: n.target,
      type: n.external ? 'external' : 'target',
      position: { x: Math.round(p.x - w / 2), y: Math.round(p.y - h / 2) },
      data: { node: n, selected: n.target === selected },
      width: w,
      height: h,
      draggable: false,
      selectable: true,
      focusable: false,
    };
  });

  const paths: EdgePath[] = [];
  const chips: EdgeChip[] = [];
  const box = (name: string) => boxes.get(name)!;
  const byKind = (kind: EdgeKind) => edges.filter((e) => e.kind === kind && boxes.has(e.from) && boxes.has(e.to));

  // Routes: the internet fans into the machines on one shared trunk.
  for (const e of byKind('routes')) {
    const from = box(e.from);
    const to = box(e.to);
    const trunk = to.left - (to.left - from.right) / 2;
    paths.push({
      id: `routes:${e.from}>${e.to}`,
      kind: 'routes',
      d: `M ${from.right} ${from.cy} H ${trunk} V ${to.cy} H ${to.left}`,
    });
    chips.push({ id: `routes-chip:${e.to}`, kind: 'routes', x: (trunk + to.left) / 2, y: to.cy - 14, lines: [e.label] });
  }

  // Captures: the machines that the repository can restore from, one bus into it.
  // A source in the same column as the repository (the mirror) loops around it.
  const captures = byKind('capture');
  const bySink = new Map<string, FleetEdge[]>();
  for (const e of captures) bySink.set(e.to, [...(bySink.get(e.to) ?? []), e]);
  for (const [sink, group] of bySink) {
    const t = box(sink);
    const forward = group.filter((e) => box(e.from).right <= t.left);
    const looping = group.filter((e) => box(e.from).right > t.left);
    if (forward.length > 0) {
      const railX = Math.max(...forward.map((e) => box(e.from).right));
      const bus = railX + (t.left - railX) / 2;
      for (const e of forward) {
        const s = box(e.from);
        const y = s.cy + STUB;
        paths.push({ id: `capture:${e.from}>${sink}`, kind: 'capture', d: `M ${s.right} ${y} H ${bus} V ${t.cy} H ${t.left}` });
        chips.push({ id: `capture-chip:${e.from}`, kind: 'capture', x: (s.right + bus) / 2, y: y - 14, lines: [e.label] });
      }
    }
    for (const e of looping) {
      const s = box(e.from);
      const y = s.cy + STUB;
      const loopX = s.right + 34;
      paths.push({ id: `capture:${e.from}>${sink}`, kind: 'capture', d: `M ${s.right} ${y} H ${loopX} V ${t.cy} H ${t.right}` });
      chips.push({ id: `capture-chip:${e.from}`, kind: 'capture', x: loopX, y: (y + t.cy) / 2, lines: [e.label] });
    }
  }

  // Mirror: each cache feeds one trunk and the trunk enters the mirror once. The
  // three stubs are drawn separately so they read as three sources, and they meet
  // on the same trunk, so the relationship is one line with one label.
  const mirrorEdges = byKind('mirror');
  const mirrorSinks = new Map<string, FleetEdge[]>();
  for (const e of mirrorEdges) mirrorSinks.set(e.to, [...(mirrorSinks.get(e.to) ?? []), e]);
  for (const [sink, group] of mirrorSinks) {
    const t = box(sink);
    const railX = Math.max(...group.map((e) => box(e.from).right));
    const trunk = railX + (t.left - railX) * 0.93;
    const stubYs = group.map((e) => box(e.from).cy - STUB);
    for (const e of group) {
      const s = box(e.from);
      const y = s.cy - STUB;
      paths.push({ id: `mirror:${e.from}>${sink}`, kind: 'mirror', d: `M ${s.right} ${y} H ${trunk} V ${t.cy} H ${t.left}` });
    }
    // One label, above the highest stub, so it never sits on a stub or a capture bus.
    const top = Math.min(...stubYs);
    chips.push({
      id: `mirror-chip:${sink}`,
      kind: 'mirror',
      x: (railX + trunk) / 2,
      y: top - 28,
      lines: [`${group[0].label} ×${group.length}`, 'cache, not a copy'],
    });
  }

  return { nodes: rfNodes, paths, chips };
}
