import { useMemo } from 'react';
import { useTable, type ColumnDef } from '@tanstack/react-table';
import {
  DataGrid,
  DataGridContainer,
  dataGridFeatures,
  type DataGridFeatures,
} from '@/components/reui/data-grid/data-grid';
import { DataGridScrollArea } from '@/components/reui/data-grid/data-grid-scroll-area';
import { DataGridTable } from '@/components/reui/data-grid/data-grid-table';
import { type Subject } from '@/subjects';
import {
  CaptureCell,
  CostCell,
  HealthCell,
  KindCell,
  PairsCell,
  StateCell,
  SubjectCell,
} from './cells';

// The row is the subject. The fleet's order arrives already computed — the
// projection sorts disagreements first — so this table never sorts: every
// column is unsortable, no sorting state is held, and the rows are handed to
// TanStack in the order they came. A reader who filters still sees the fleet's
// order, narrowed.
function buildColumns(onSelect: (subject: Subject) => void): ColumnDef<DataGridFeatures, Subject>[] {
  return [
    {
      id: 'kind',
      header: 'kind',
      size: 74,
      enableSorting: false,
      cell: ({ row }) => <KindCell subject={row.original} />,
    },
    {
      id: 'subject',
      header: 'subject',
      size: 146,
      enableSorting: false,
      cell: ({ row }) => <SubjectCell subject={row.original} onSelect={onSelect} />,
    },
    {
      id: 'health',
      header: 'health',
      size: 166,
      enableSorting: false,
      cell: ({ row }) => <HealthCell subject={row.original} />,
    },
    {
      id: 'pairs',
      header: 'declared beside observed',
      size: 710,
      enableSorting: false,
      cell: ({ row }) => <PairsCell subject={row.original} />,
    },
    {
      id: 'state',
      header: 'state',
      size: 142,
      enableSorting: false,
      cell: ({ row }) => <StateCell subject={row.original} />,
    },
    {
      id: 'cost',
      header: 'cost',
      size: 176,
      enableSorting: false,
      cell: ({ row }) => <CostCell subject={row.original} />,
    },
    {
      id: 'capture',
      header: 'capture',
      size: 140,
      enableSorting: false,
      cell: ({ row }) => <CaptureCell subject={row.original} />,
    },
  ];
}

export function SubjectGrid({
  rows,
  onSelect,
}: {
  rows: Subject[];
  onSelect: (subject: Subject) => void;
}) {
  const columns = useMemo(() => buildColumns(onSelect), [onSelect]);
  const table = useTable({
    features: dataGridFeatures,
    columns,
    data: rows,
    getRowId: (row: Subject) => `${row.kind}:${row.name}`,
    // The page shows every subject: the v9 paginated row model always slices,
    // so a grid that renders every row asks for the pagination to be manual.
    manualPagination: true,
    rowCount: rows.length,
  });

  return (
    <DataGrid
      table={table}
      recordCount={rows.length}
      onRowClick={(row) => onSelect(row)}
      tableLayout={{
        dense: true,
        headerBackground: true,
        headerSticky: true,
        headerBorder: true,
        rowBorder: true,
        width: 'fixed',
      }}
      tableClassNames={{
        base: 'min-w-[1555px]',
        header: 'text-[11px] tracking-wider text-muted-foreground uppercase',
        headerRow: 'hover:bg-transparent',
      }}
    >
      <DataGridContainer>
        <DataGridScrollArea>
          <DataGridTable />
        </DataGridScrollArea>
      </DataGridContainer>
    </DataGrid>
  );
}
