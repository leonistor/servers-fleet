import { cn } from 'cn';

/**
 * A filter toggle. It changes what is on the page and nothing else — the same
 * contract as the subjects view's filters, and the same chip so the two views
 * read as one app.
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
  label: string;
  count?: number;
  title?: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      title={title}
      className={cn(
        'rounded-md border px-2 py-0.5 font-mono text-[11px] transition-colors',
        active
          ? 'border-foreground/25 bg-foreground/10 text-foreground'
          : 'border-transparent text-muted-foreground hover:bg-foreground/5 hover:text-foreground',
      )}
    >
      {label}
      {count !== undefined && <span className="ml-1.5 text-muted-foreground/70">{count}</span>}
    </button>
  );
}
