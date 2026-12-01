import { FilterChip } from '@/components/FilterChip';
import { SUBJECT_KINDS, type SubjectKind } from '@/subjects';

export interface KindCounts {
  total: number;
  byKind: Record<string, number>;
}

/**
 * A filter over the kinds, and a name filter. Both are reading aids: they
 * narrow what is on the page and change nothing in the fleet. Neither sorts —
 * the fleet's order survives the filter.
 */
export function SubjectFilters({
  counts,
  kind,
  onKind,
  query,
  onQuery,
}: {
  counts: KindCounts;
  kind: SubjectKind | 'all';
  onKind: (kind: SubjectKind | 'all') => void;
  query: string;
  onQuery: (query: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by kind">
        <FilterChip active={kind === 'all'} onClick={() => onKind('all')} label="all" count={counts.total} />
        {SUBJECT_KINDS.map((value) => (
          <FilterChip
            key={value}
            active={kind === value}
            onClick={() => onKind(value)}
            label={value}
            count={counts.byKind[value] ?? 0}
          />
        ))}
      </div>
      <label className="flex items-center gap-2 text-[11px] text-muted-foreground">
        <span className="tracking-wider uppercase">name</span>
        <input
          type="search"
          value={query}
          placeholder="filter by name"
          onChange={(event) => onQuery(event.target.value)}
          className="w-48 rounded-md border border-border bg-transparent px-2 py-1 font-mono text-xs text-foreground outline-none placeholder:text-muted-foreground/60 focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
        />
      </label>
    </div>
  );
}
