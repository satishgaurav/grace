import * as Tabs from "@radix-ui/react-tabs";
import clsx from "clsx";
import { AlertTriangle, CircleAlert, Info } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { fit, fixed, hours, num, pct } from "../format";
import { useStore } from "../store";
import type {
  AnalyzeResponse,
  BlockReliability,
  BlockResult,
  FmecaRow,
  SuccessLevel,
} from "../types";
import { DataTable, type Column } from "./DataTable";

// ECharts is most of the bundle: load it only when the Reliability tab is shown
const ReliabilityChart = lazy(() =>
  import("./ReliabilityChart").then((m) => ({ default: m.ReliabilityChart })),
);

const powerColumns: Column<BlockResult>[] = [
  { accessorKey: "name", header: "Block" },
  { accessorKey: "kind", header: "Kind" },
  { accessorKey: "vin", header: "Vin [V]", cell: (c) => num(c.getValue() as number | null) },
  { accessorKey: "iin", header: "Iin [A]", cell: (c) => num(c.getValue() as number) },
  { accessorKey: "pin", header: "Pin [W]", cell: (c) => num(c.getValue() as number) },
  { accessorKey: "pout", header: "Passed on [W]", cell: (c) => num(c.getValue() as number) },
  { accessorKey: "pdiss", header: "Heat [W]", cell: (c) => num(c.getValue() as number) },
  {
    accessorKey: "p_iq",
    header: "…of which Iq [mW]",
    cell: (c) => num((c.getValue() as number) * 1e3),
  },
  { accessorKey: "eff", header: "Efficiency", cell: (c) => pct(c.getValue() as number | null) },
  {
    accessorKey: "tj",
    header: "Tj [°C]",
    cell: (c) => (c.row.original.kind === "source" ? "–" : fixed(c.getValue() as number | null)),
  },
  { accessorKey: "state", header: "State" },
  { accessorKey: "severity", header: "Status" },
];

const relColumns: Column<BlockReliability>[] = [
  { accessorKey: "name", header: "Block" },
  {
    accessorKey: "severity_label",
    header: "Severity",
    cell: (c) => {
      const b = c.row.original;
      return (
        <span
          className={clsx(
            b.critical_item && "font-medium text-red-700",
            b.worst_level > 2 && !b.critical_item && "text-slate-500",
          )}
          title="ECSS-Q-ST-30C: 1 propagation, 2 loss of mission, 3 major / 4 minor degradation; SP single point, R redundant"
        >
          {b.severity_label}
          {b.worst_level < b.severity && `, mode ${b.worst_level}`}
          {b.critical_item && " ⚠"}
        </span>
      );
    },
  },
  {
    accessorKey: "fit",
    header: "FIT (at Tj)",
    cell: (c) => (c.row.original.included ? fit(c.getValue() as number) : "–"),
  },
  {
    accessorKey: "mtbf",
    header: "MTBF [h]",
    cell: (c) =>
      c.row.original.included && c.getValue()
        ? Math.round(c.getValue() as number).toLocaleString()
        : "–",
  },
  {
    accessorKey: "tj",
    header: "Tj [°C]",
    cell: (c) => (c.row.original.included ? fixed(c.getValue() as number | null) : "–"),
  },
  {
    accessorKey: "af",
    header: "Accel. factor",
    cell: (c) => (c.row.original.included ? fixed(c.getValue() as number, 2) : "–"),
  },
  {
    accessorKey: "share",
    header: "Share of mission losses",
    cell: (c) => ((c.getValue() as number) > 0 ? pct(c.getValue() as number) : "–"),
  },
  { accessorKey: "note", header: "Note" },
];

const fmecaColumns: Column<FmecaRow>[] = [
  { accessorKey: "block_name", header: "Item" },
  { accessorKey: "mode", header: "Failure mode" },
  {
    accessorKey: "share",
    header: "Share",
    cell: (c) => `${Number(((c.getValue() as number) * 100).toPrecision(3))} %`,
  },
  { accessorKey: "fit", header: "Mode FIT", cell: (c) => fit(c.getValue() as number) },
  { accessorKey: "end_effect", header: "End effect" },
  {
    accessorKey: "severity_label",
    header: "Severity",
    cell: (c) => (
      <span className={clsx(c.row.original.critical_item && "font-medium text-red-700")}>
        {c.getValue() as string}
      </span>
    ),
  },
  {
    accessorKey: "probability",
    header: "P(mission)",
    cell: (c) => (c.getValue() as number).toExponential(2),
  },
  {
    accessorKey: "pn",
    header: "PN",
    cell: (c) => `${c.getValue() as number} (${c.row.original.pn_name})`,
  },
  { accessorKey: "cn", header: "CN" },
  {
    accessorKey: "critical_item",
    header: "Critical item",
    cell: (c) => (c.getValue() ? <span className="text-red-700">yes</span> : ""),
  },
  { accessorKey: "detection", header: "Detection / provisions" },
];

const tabCls =
  "shrink-0 border-b-2 border-transparent px-3 py-1.5 text-xs whitespace-nowrap text-slate-600 hover:text-slate-900 data-[state=active]:border-blue-600 data-[state=active]:font-medium data-[state=active]:text-slate-900";

function Level({ name, level, mission }: { name: string; level: SuccessLevel; mission: string }) {
  return (
    <div className="rounded border border-slate-200 bg-white px-2 py-1">
      <div className="text-[10px] tracking-wide text-slate-500 uppercase">{name}</div>
      <div className="text-xs">
        <b>MTBF</b> {hours(level.mtbf)} · <b>{fit(level.fit)}</b> FIT · <b>R({mission})</b>{" "}
        {level.r_mission === null ? "n/a" : `${(level.r_mission * 100).toFixed(3)} %`}
      </div>
    </div>
  );
}

export function ResultsPanel({
  data,
  error,
  loading,
}: {
  data?: AnalyzeResponse;
  error?: Error | null;
  loading: boolean;
}) {
  const select = useStore((s) => s.select);
  const a = data?.analysis;
  const r = data?.reliability;
  const blocks = a ? a.order.map((id) => a.blocks[id]).filter(Boolean) : [];
  const relRows = r
    ? [...r.blocks].sort(
        (x, y) =>
          Number(!x.included) - Number(!y.included) ||
          x.worst_level - y.worst_level ||
          y.share - x.share,
      )
    : [];
  const nCritical = r?.fmeca.filter((m) => m.critical_item).length ?? 0;
  const errors = a?.issues.filter((i) => i.severity === "error").length ?? 0;

  let status: ReactNode = null;
  if (error) status = <span className="text-red-700">Analysis failed: {error.message}</span>;
  else if (a)
    status = (
      <span className="text-slate-600">
        Source {num(a.summary.p_source)} W · load {num(a.summary.p_load)} W · converter/switch loss{" "}
        {num(a.summary.p_conv_loss)} W (Iq {num(a.summary.p_iq * 1e3)} mW) · system efficiency{" "}
        {pct(a.summary.eff)}
        {loading && " · updating…"}
      </span>
    );

  return (
    <Tabs.Root defaultValue="power" className="flex h-full flex-col">
      <Tabs.List className="flex items-center overflow-x-auto border-b border-slate-200 bg-slate-50 px-2">
        <Tabs.Trigger value="power" className={tabCls}>
          Power &amp; heat
        </Tabs.Trigger>
        <Tabs.Trigger value="rel" className={tabCls}>
          Reliability
        </Tabs.Trigger>
        <Tabs.Trigger value="fmeca" className={tabCls}>
          FMECA{nCritical ? ` (${nCritical} critical)` : ""}
        </Tabs.Trigger>
        <Tabs.Trigger value="issues" className={tabCls}>
          Issues{a?.issues.length ? ` (${a.issues.length})` : ""}
          {errors > 0 && (
            <span className="ml-1 rounded bg-red-600 px-1 text-[10px] text-white">{errors}</span>
          )}
        </Tabs.Trigger>
        <div className="ml-auto min-w-0 truncate pl-4 text-[11px] max-[899px]:hidden">{status}</div>
      </Tabs.List>
      <Tabs.Content value="power" className="min-h-0 flex-1">
        <DataTable
          columns={powerColumns}
          data={blocks}
          onRowClick={(b) => select([b.block_id])}
          rowClass={(b) =>
            b.severity === "error"
              ? "text-red-700"
              : b.severity === "warn"
                ? "text-amber-700"
                : undefined
          }
        />
      </Tabs.Content>
      <Tabs.Content value="rel" className="min-h-0 flex-1">
        {r && (
          <div className="grid h-full grid-cols-[3fr_2fr]">
            <div className="flex min-h-0 flex-col gap-1 p-2">
              <div className="grid gap-1 lg:grid-cols-3">
                <Level
                  name="Loss of mission (severity 1-2)"
                  level={r.loss_of_mission}
                  mission={r.mission_label}
                />
                {r.no_major && (
                  <Level
                    name="No major degradation (1-3)"
                    level={r.no_major}
                    mission={r.mission_label}
                  />
                )}
                {r.full && (
                  <Level name="Full capability (all)" level={r.full} mission={r.mission_label} />
                )}
              </div>
              {r.redundancy_groups.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {r.redundancy_groups.map((g) => (
                    <div
                      key={g.name}
                      className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] text-blue-900"
                      title={g.branches
                        .map(
                          (b, i) =>
                            `Branch ${i + 1}: ${b.join(" → ")} - R ${(g.r_branches[i] * 100).toFixed(2)} %`,
                        )
                        .join("\n")}
                    >
                      <b>{g.name}</b> {g.k}-of-{g.n} {g.mode} · R({r.mission_label}){" "}
                      {(g.r_mission * 100).toFixed(2)} % · branches{" "}
                      {g.r_branches.map((x) => `${(x * 100).toFixed(1)} %`).join(" / ")}
                    </div>
                  ))}
                </div>
              )}
              <div className="min-h-0 flex-1 rounded border border-slate-200 bg-white">
                <DataTable
                  columns={relColumns}
                  data={relRows}
                  onRowClick={(b) => select([b.block_id])}
                />
              </div>
            </div>
            <div className="p-2">
              <Suspense fallback={<div className="p-2 text-xs text-slate-400">Loading chart…</div>}>
                <ReliabilityChart rel={r} />
              </Suspense>
            </div>
          </div>
        )}
      </Tabs.Content>
      <Tabs.Content value="fmeca" className="min-h-0 flex-1">
        {r && (
          <DataTable
            columns={fmecaColumns}
            data={r.fmeca}
            onRowClick={(m) => select([m.block_id])}
          />
        )}
      </Tabs.Content>
      <Tabs.Content value="issues" className="min-h-0 flex-1 overflow-auto">
        <ul className="divide-y divide-slate-100 text-xs">
          {[
            ...(a?.issues ?? []),
            ...(r?.notes ?? []).map((n) => ({
              severity: "info" as const,
              block_id: null,
              message: n,
            })),
          ].map((i, k) => (
            <li
              key={k}
              className={clsx(
                "flex items-center gap-2 px-3 py-1",
                i.block_id && "cursor-pointer hover:bg-blue-50",
              )}
              onClick={() => i.block_id && select([i.block_id])}
            >
              {i.severity === "error" ? (
                <CircleAlert size={13} className="text-red-600" />
              ) : i.severity === "warn" ? (
                <AlertTriangle size={13} className="text-amber-600" />
              ) : (
                <Info size={13} className="text-blue-600" />
              )}
              {i.message}
            </li>
          ))}
        </ul>
      </Tabs.Content>
    </Tabs.Root>
  );
}
