import type { ReactNode } from 'react';

/**
 * A filter toggle. It changes what is on the page and nothing else — the same
 * contract on the ledger and in the activity feed, and the same chip so the two
 * views read as one app.
 */
export function FilterChip({
  active,
  onClick,
  label,
  count,
  title,
}: {
  active: boolean;
  onClick: () => void;
  label: ReactNode;
  count?: number;
  title?: string;
}) {
  return (
    <button type="button" className="fchip" aria-pressed={active} onClick={onClick} title={title}>
      {label}
      {count !== undefined && <span className="n">{count}</span>}
    </button>
  );
}
