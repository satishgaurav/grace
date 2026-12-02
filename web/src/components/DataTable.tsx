import {
  createSortedRowModel,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
  type ColumnDef,
  type RowData,
  type SortingState,
} from "@tanstack/react-table";
import clsx from "clsx";
import { useState } from "react";

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});

export type Column<T extends RowData> = ColumnDef<typeof features, T>;

/** Sortable results table (click a header to sort). ``columns`` and ``data`` must be stable references. */
export function DataTable<T extends RowData>({
  columns,
  data,
  onRowClick,
  rowClass,
}: {
  columns: Column<T>[];
  data: T[];
  onRowClick?: (row: T) => void;
  rowClass?: (row: T) => string | undefined;
}) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const table = useTable({
    features,
    columns,
    data,
    state: { sorting },
    onSortingChange: setSorting,
  });
  return (
    <div className="h-full overflow-auto">
      <table className="w-full border-collapse text-xs">
        <thead className="sticky top-0 z-10 bg-slate-100">
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header) => {
                const dir = header.column.getIsSorted();
                return (
                  <th
                    key={header.id}
                    onClick={header.column.getToggleSortingHandler()}
                    className="cursor-pointer border-b border-slate-300 px-2 py-1 text-left font-medium whitespace-nowrap text-slate-600 select-none hover:text-slate-900"
                  >
                    {header.isPlaceholder ? null : <table.FlexRender header={header} />}
                    {dir === "asc" ? " ▲" : dir === "desc" ? " ▼" : ""}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr
              key={row.id}
              onClick={onRowClick ? () => onRowClick(row.original) : undefined}
              className={clsx(
                "border-b border-slate-100 hover:bg-blue-50",
                onRowClick && "cursor-pointer",
                rowClass?.(row.original),
              )}
            >
              {row.getAllCells().map((cell) => (
                <td key={cell.id} className="px-2 py-0.5 whitespace-nowrap tabular-nums">
                  <table.FlexRender cell={cell} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
