// Shapes of the payloads served by console_server.py, as observed in
// public/mock/*.json. Field names are the API's; nothing here is invented.

import type { Subject } from './subjects';

export type { Subject } from './subjects';

export type Health = 'ok' | 'degraded' | 'silent' | 'contradicted';
export type Risk = 'customer' | 'internal' | 'scratch' | 'external';
export type SourceState = 'current' | 'fresh' | 'stale' | 'unreadable' | string;

export interface Reason {
  state: Health;
  detail: string;
  category: string;
}

export interface Run {
  last_attempt: string | null;
  last_pass: string | null;
  last_result: string | null;
}

// Two sides, never one badge: `state` is the last successful capture of any kind
// (manual or scheduled); `scheduled_state` is the timer's own record.
export interface Backup {
  state: 'ok' | 'silent' | 'unrecorded' | string;
  last_success: string | null;
  age_seconds: number | null;
  age: string | null;
  limit_hours: number;
  scheduled_state: 'ok' | 'silent' | 'unrecorded' | string;
  scheduled_last_pass: string | null;
  scheduled_age_seconds: number | null;
  scheduled_age: string | null;
  /** Hours after a scheduled attempt by which the next one is due. */
  heartbeat_hours: number;
  result: string | null;
  error: string | null;
  bytes_added?: number | null;
  scheduled: Run | null;
  check: Run | null;
  drill: (Run & { schema_objects?: number; snapshot_id?: string }) | null;
}

export interface RouteStatus {
  name: string;
  state: string;
  success: boolean | null;
  last_result: string | null;
  age: string | null;
  age_seconds: number | null;
  stale_after_seconds: number;
}

export interface PushStatus {
  name: string;
  state: 'ok' | 'stale' | 'absent' | 'failed' | string;
  success: boolean | null;
  last_result: string | null;
  age: string | null;
  age_seconds: number | null;
  stale_after_seconds: number;
}

export interface FleetNode {
  target: string;
  external: boolean;
  mirror: boolean;
  risk: Risk;
  role: string;
  provider: string | null;
  os: string | null;
  arch: string | null;
  resources: string | null;
  address: string | null;
  /** null, with measured false, for externals: they have no health of their own. */
  health: Health | null;
  measured: boolean;
  reasons: Reason[];
  deployments: string[];
  routes: string[];
  backup: Backup | null;
  statuses: { routes: RouteStatus[]; pushes: PushStatus[] };
  observation: {
    collected_at: string | null;
    age_seconds: number | null;
    age: string | null;
    disk_used_percent: number | null;
    reboot_required: boolean | null;
    upgradable: string[];
    kernel: string | null;
  };
  findings: { total: number; by_category: Record<string, number> };
}

export interface FleetEdge {
  from: string;
  to: string;
  kind: 'routes' | 'capture' | 'mirror' | string;
  label: string;
}

// One row of the fleet's subject inventory (D46–D49): a target, a stack, an app or
// an instrument. Its full shape lives in `subjects.ts`, beside the reader that parses
// it; it is re-exported above under this module's name.

export interface SnapshotTarget {
  collected_at: string;
  age_seconds: number;
  age: string;
  stale: boolean;
}

export interface Freshness {
  generated_at: string;
  stale: boolean;
  thresholds: { snapshot_seconds: number; status_seconds: number };
  sources: {
    declaration: { state: SourceState; commit: string | null; age_seconds: number | null; age: string | null; stale: boolean };
    snapshots: {
      state: SourceState;
      stale: boolean;
      newest_age_seconds: number | null;
      oldest_age_seconds: number | null;
      newest_age: string | null;
      oldest_age: string | null;
      targets: Record<string, SnapshotTarget>;
    };
    statuses: {
      state: SourceState;
      error: string | null;
      fetched_at: string | null;
      age_seconds: number | null;
      age: string | null;
    };
  };
}

// The event feed's own health, carried on the fleet payload so the landing screen
// stays one request: how many scheduled jobs are overdue, and the window the feed
// covers. The events themselves live on /api/events and are not in this payload.
export interface FeedCoverage {
  since: string | null;
  last_refresh: string | null;
  refreshes: number | null;
  covers_seconds: number | null;
  retention_days: number | null;
  partial?: string[];
}

export interface Feed {
  coverage: FeedCoverage | null;
  overdue: number | null;
}

// The declaration's soundness. Carried on the fleet payload, so an exported bundle
// (which has no target) still says when the declaration it was built from is broken.
export interface Declaration {
  commit: string | null;
  valid: boolean;
  error: string | null;
}

// Older services answer /api/meta with the same block; used only as a fallback.
export interface Meta {
  schema_version: number;
  generated_at: string;
  declaration?: Declaration;
}

export interface FleetPayload {
  schema_version: number;
  generated_at: string;
  /** Absent on payloads that predate it: the state is then hidden, not assumed sound. */
  declaration?: Declaration | null;
  freshness: Freshness;
  nodes: FleetNode[];
  edges: FleetEdge[];
  /** Server-ordered, health first. `data.ts` fills an absent key with an empty list. */
  subjects: Subject[];
  /** Absent on a payload written before the feed block; the band says so. */
  feed?: Feed | null;
  statuses: { routes: (RouteStatus & { target: string; kind: string })[]; pushes: (PushStatus & { target: string; kind: string })[] };
}

// /api/nodes/{target}

export interface DeploymentDetail {
  name: string;
  shape: string;
  exposure: string;
  supervision: string;
  unit: string | null;
  note: string | null;
  observed_state: string | null;
  state: string;
  captures: { path: string; kind: string; shared_with: string | null; note?: string }[];
  secret_files: { path: string; mode: string }[];
}

export interface RouteDetail {
  host: string;
  upstream: { kind: string; value: string | number };
  paths: { path: string; upstream: { kind: string; value: string | number }; allow_from?: string[]; methods?: string[]; credential?: string }[];
  /** What the snapshot saw being served. Declared routes are declared by construction. */
  observed_served: boolean;
}

export interface SecretRow {
  service?: string;
  path: string;
  mode: string;
  observed_mode: string | null;
  owner: string;
  scope: string;
}

export interface Listener {
  address: string;
  port: number;
  protocol: string;
}

export interface Observation {
  collected_at: string;
  disk_used_percent: number | null;
  kernel: string | null;
  os: string | null;
  reboot_required: boolean | null;
  served_hosts: string[];
  upgradable: string[];
  units: Record<string, string>;
  listeners: Listener[];
  env_files: Record<string, string>;
  firewall: {
    active: boolean;
    backend: string;
    default_incoming: string;
    incoming_allow: { port: number; protocol: string }[];
    readable: boolean;
    rules: number;
  };
  sshd: Record<string, string>;
  etckeeper: { installed: boolean; repo: boolean; autocommit: string; last_commit: string | null };
}

export interface NodeDetail {
  schema_version: number;
  generated_at: string;
  target: string;
  declaration: {
    risk: Risk;
    role: string;
    provider: string | null;
    os: string | null;
    arch: string | null;
    resources: string | null;
    address: string | null;
    mirror: boolean;
  };
  health: Health;
  reasons: Reason[];
  deployments: DeploymentDetail[];
  routes: RouteDetail[];
  captures: { path: string; kind: string; owner: string; scope: string }[];
  secrets: SecretRow[];
  observation: Observation | null;
  backup: Backup | null;
  statuses: { routes: RouteStatus[]; pushes: PushStatus[] };
  findings: unknown[];
}
