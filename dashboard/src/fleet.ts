// The fleet payload's own nodes and edges, read the way the topology needs them.
//
// The dashboard's `subjects` key carries every declared subject; the console's
// `nodes` and `edges` carry the machines and the relationships between them.
// Both come from `/api/fleet` and neither is derived here.

export interface FleetNode {
  target: string;
  health: string | null;
  risk: string | null;
  role: string | null;
  resources: string | null;
  external: boolean;
  measured: boolean;
  mirror: boolean;
  findingsTotal: number;
  routes: number;
  deployments: number;
  observationAge: string | null;
  observationAgeSeconds: number | null;
  captureState: string | null;
  captureAge: string | null;
  captureAgeSeconds: number | null;
  reasons: { state: string; detail: string; category: string }[];
}

export type FleetEdgeKind = 'routes' | 'capture' | 'mirror';

export interface FleetEdge {
  from: string;
  to: string;
  kind: FleetEdgeKind;
  label: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function readNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function parseNode(raw: unknown): FleetNode | null {
  if (!isRecord(raw)) return null;
  const target = readString(raw.target);
  if (target === null) return null;
  const observation = isRecord(raw.observation) ? raw.observation : null;
  const backup = isRecord(raw.backup) ? raw.backup : null;
  const findings = isRecord(raw.findings) ? raw.findings : null;
  return {
    target,
    health: readString(raw.health),
    risk: readString(raw.risk),
    role: readString(raw.role),
    resources: readString(raw.resources),
    external: raw.external === true,
    measured: raw.measured !== false,
    mirror: raw.mirror === true,
    findingsTotal: readNumber(findings?.total) ?? 0,
    routes: Array.isArray(raw.routes) ? raw.routes.length : 0,
    deployments: Array.isArray(raw.deployments) ? raw.deployments.length : 0,
    observationAge: readString(observation?.age),
    observationAgeSeconds: readNumber(observation?.age_seconds),
    captureState: readString(backup?.state),
    captureAge: readString(backup?.age),
    captureAgeSeconds: readNumber(backup?.age_seconds),
    reasons: Array.isArray(raw.reasons)
      ? raw.reasons.filter(isRecord).map((reason) => ({
          state: readString(reason.state) ?? 'unknown',
          detail: readString(reason.detail) ?? '',
          category: readString(reason.category) ?? 'unknown',
        }))
      : [],
  };
}

function parseEdge(raw: unknown): FleetEdge | null {
  if (!isRecord(raw)) return null;
  const from = readString(raw.from);
  const to = readString(raw.to);
  const kind = readString(raw.kind);
  if (from === null || to === null) return null;
  if (kind !== 'routes' && kind !== 'capture' && kind !== 'mirror') return null;
  return { from, to, kind, label: readString(raw.label) ?? '' };
}

export function parseFleetNodes(raw: unknown): FleetNode[] {
  if (!Array.isArray(raw)) return [];
  return raw.map(parseNode).filter((node): node is FleetNode => node !== null);
}

export function parseFleetEdges(raw: unknown): FleetEdge[] {
  if (!Array.isArray(raw)) return [];
  return raw.map(parseEdge).filter((edge): edge is FleetEdge => edge !== null);
}
