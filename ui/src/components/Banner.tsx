import type { Meta, FleetPayload } from '../types';
import type { Source } from '../data';
import { secondsToHours, sinceText, utcStamp } from '../format';

export type BannerLevel = 'fresh' | 'stale' | 'bad';

export interface BannerInfo {
  level: BannerLevel;
  tag: string;
  text: string;
}

interface Reason {
  level: Exclude<BannerLevel, 'fresh'>;
  tag: string;
  text: string;
}

const LEVEL_RANK: Record<BannerLevel, number> = { fresh: 0, stale: 1, bad: 2 };

// Derived from the payload's own freshness and declaration blocks, the tier the page
// came from, and the browser's clock. Reasons are listed in priority order: the first
// one names the banner. The caller renders it unconditionally; there is no dismiss.
export function bannerFor(p: FleetPayload, nowMs: number, source: Source, meta: Meta | null): BannerInfo {
  // The payload being rendered is the primary source, on every tier.
  const f = p.freshness;
  const snaps = f.sources.snapshots;
  const statuses = f.sources.statuses;
  const decl = f.sources.declaration;
  const reasons: Reason[] = [];

  if (source === 'mock') {
    reasons.push({
      level: 'bad',
      tag: 'MOCK DATA',
      text: 'This is the committed sample, not this fleet. Nothing here is live, and the ages are from the sample’s day.',
    });
  }

  const declaration = p.declaration ?? meta?.declaration ?? null;
  if (declaration && declaration.valid === false) {
    reasons.push({
      level: 'bad',
      tag: 'DECLARATION INVALID',
      text: `surface.py does not validate, so the topology below may not match the declaration${
        declaration.error ? `: ${declaration.error.replace(/\.?$/, '.')}` : '.'
      }`,
    });
  }

  if (statuses.state === 'unreadable') {
    reasons.push({
      level: 'bad',
      tag: 'UNREADABLE',
      text: `The prober is unreadable${statuses.error ? `: ${statuses.error}` : ''}. Route and heartbeat states are unknown, not absent.`,
    });
  } else if (
    statuses.age_seconds != null &&
    f.thresholds.status_seconds != null &&
    statuses.age_seconds > f.thresholds.status_seconds
  ) {
    // The statuses block carries no stale flag of its own; the threshold is in the payload.
    reasons.push({
      level: 'stale',
      tag: 'STALE',
      text: `Route and heartbeat statuses were fetched ${statuses.age ?? '?'} ago, past the ${Math.round(
        f.thresholds.status_seconds / 60,
      )} min limit.`,
    });
  }

  if (snaps.stale) {
    const times = Object.values(snaps.targets).map((t) => t.collected_at).sort();
    const range =
      times.length > 0 ? `collected ${utcStamp(times[0])} to ${utcStamp(times[times.length - 1])}` : 'no snapshot time';
    reasons.push({
      level: 'stale',
      tag: 'STALE',
      text: `Snapshots are ${snaps.newest_age ?? '?'} to ${snaps.oldest_age ?? '?'} old, past the ${secondsToHours(
        f.thresholds.snapshot_seconds,
      )} limit (${range}). Health, drift and backup ages describe collection time, not now.`,
    });
  }

  if (decl.state !== 'current' && decl.state !== 'fresh') {
    reasons.push({ level: 'stale', tag: 'STALE', text: `Declaration state is ${decl.state}.` });
  }

  if (source === 'bundle') {
    reasons.push({
      level: 'stale',
      tag: 'EXPORTED BUNDLE',
      text: `This is a copy written at ${utcStamp(p.generated_at)}, ${sinceText(p.generated_at, nowMs)} ago. It does not update. Run the console for live data.`,
    });
  }

  const minutes = Math.floor((nowMs - new Date(p.generated_at).getTime()) / 60000);
  if (!Number.isNaN(minutes) && minutes >= 5 && source !== 'bundle') {
    reasons.push({
      level: 'stale',
      tag: 'STALE',
      text: `This screen shows a payload generated ${sinceText(p.generated_at, nowMs)} ago. Reload for a newer one.`,
    });
  }

  if (reasons.length === 0) {
    return {
      level: 'fresh',
      tag: 'FRESH',
      text: `All sources within their limits. Data as of ${utcStamp(p.generated_at)}.`,
    };
  }

  const level = reasons.reduce<BannerLevel>((worst, r) => (LEVEL_RANK[r.level] > LEVEL_RANK[worst] ? r.level : worst), 'fresh');
  return { level, tag: reasons[0].tag, text: reasons.map((r) => r.text).join(' ') };
}

export function Banner({ info }: { info: BannerInfo }) {
  return (
    <div className="banner" data-level={info.level === 'fresh' ? undefined : info.level} role="status">
      <span className="banner-tag">{info.tag}</span>
      <span className="banner-text">{info.text}</span>
    </div>
  );
}
