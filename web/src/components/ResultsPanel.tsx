import * as Tabs from "@radix-ui/react-tabs";
import clsx from "clsx";
import { AlertTriangle, CircleAlert, Info } from "lucide-react";
import { lazy, Suspense, useState, type ReactNode } from "react";
import { fit, fixed, hours, num, pct } from "../format";
import { useStore, useView } from "../store";
import type {
  AnalyzeResponse,
  BlockReliability,
  BlockResult,
  FmecaRow,
  SuccessLevel,
} from "../types";
import { CriticalityMatrix } from "./CriticalityMatrix";
import { DataPanel } from "./DataPanel";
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

// in the order of an ECSS-Q-ST-30-02 FMECA worksheet, then the criticality numbers
const fmecaColumns: Column<FmecaRow>[] = [
  { accessorKey: "block_name", header: "Item" },
  { accessorKey: "function", header: "Function" },
  { accessorKey: "mode", header: "Failure mode" },
  { accessorKey: "cause", header: "Cause" },
  {
    accessorKey: "share",
    header: "Share",
    cell: (c) => `${Number(((c.getValue() as number) * 100).toPrecision(3))} %`,
  },
  { accessorKey: "fit", header: "Mode FIT", cell: (c) => fit(c.getValue() as number) },
  { accessorKey: "local_effect", header: "Local effect" },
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
  { accessorKey: "detection", header: "Detection" },
  { accessorKey: "provisions", header: "Compensating provisions" },
  { accessorKey: "remarks", header: "Remarks" },
];

/** Mission profile: the share of the mission spent in each system state (Base included). Blocks that are off
 * in a state count as dormant there. Shares are normalised, so they needn't add up to 100. */
function MissionProfile() {
  const states = useStore((st) => st.project.system_states);
  const s = useStore((st) => st.project.settings);
  const edit = useStore((st) => st.edit);
  const shares = (s.state_shares ?? {}) as Record<string, number>;
  const total = ["", ...states].reduce((t, k) => t + (Number(shares[k]) || 0), 0);
  const setShare = (k: string, v: number) =>
    edit((p) => ({
      ...p,
      settings: {
        ...p.settings,
        state_shares: { ...((p.settings.state_shares ?? {}) as object), [k]: v },
      },
    }));
  if (!states.length)
    return (
      <p className="text-[11px] text-slate-400">
        Mission profile: add system states (toolbar) to say how the mission time splits between
        them.
      </p>
    );
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-slate-600">
      <span
        className="text-slate-400"
        title="Share of the mission spent in each system state. A block off in a state fails at the dormant rate (above) there; on or idle, at that state's temperature. All 0 = the whole mission in the active state."
      >
        Mission profile:
      </span>
      {["", ...states].map((k) => (
        <label key={k} className="flex items-center gap-1">
          {k || "Base"}
          <input
            type="number"
            min={0}
            step="any"
            className="w-12 rounded border border-slate-300 bg-white px-1 text-right"
            value={Number(shares[k]) || 0}
            onChange={(e) => setShare(k, Math.max(Number(e.target.value) || 0, 0))}
          />
          %
        </label>
      ))}
      {total > 0 && Math.abs(total - 100) > 1e-6 && (
        <span className="text-amber-700" title="The shares are scaled to add up to 100 %">
          sum {Number(total.toPrecision(4))} % (scaled)
        </span>
      )}
    </div>
  );
}

/** The requirement and design rules the results are checked against (project settings). */
function RelSettings() {
  const s = useStore((st) => st.project.settings);
  const edit = useStore((st) => st.edit);
  const set = (key: string, v: number) =>
    edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }));
  const pctField = (key: string, label: string, tip: string, fallback: number) => (
    <label className="flex items-center gap-1" title={tip}>
      {label}
      <input
        type="number"
        min={0}
        max={100}
        step="any"
        className="w-16 rounded border border-slate-300 bg-white px-1 text-right"
        value={Number((Number(s[key] ?? fallback) * 100).toPrecision(6))}
        onChange={(e) => set(key, Math.min(Math.max(Number(e.target.value) || 0, 0), 100) / 100)}
      />
      %
    </label>
  );
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
      {pctField(
        "target_r",
        "Requirement R ≥",
        "Required loss-of-mission reliability over the mission (0 = none)",
        0,
      )}
      {pctField(
        "switch_p",
        "Switch-over success",
        "Probability that switching to a standby supply or branch works (100 = perfect); a redundancy group can set its own",
        1,
      )}
      {pctField(
        "dormant_ratio",
        "Dormant rate",
        "Failure rate of a part while unpowered (off in the mission profile, or a cold spare waiting to be switched in), as a share of its reference rate",
        0.1,
      )}
      <span className="text-slate-400">Derating:</span>
      <label
        className="flex items-center gap-1"
        title="Warn when a block runs hotter than this (0 = no check)"
      >
        Tj ≤
        <input
          type="number"
          min={0}
          className="w-14 rounded border border-slate-300 bg-white px-1 text-right"
          value={Number(s.derate_tj_c ?? 110)}
          onChange={(e) => set("derate_tj_c", Math.max(Number(e.target.value) || 0, 0))}
        />
        °C
      </label>
      {pctField(
        "derate_i",
        "I ≤",
        "Warn when a current is above this share of its rating (0 = no check)",
        0.75,
      )}
    </div>
  );
}

/** The settings, folded to a one-line summary so the results keep the room (open while editing). */
function RelSettingsBox() {
  const s = useStore((st) => st.project.settings);
  const states = useStore((st) => st.project.system_states);
  const [open, setOpen] = useState(false);
  const pc = (v: unknown, d: number) => `${Number((Number(v ?? d) * 100).toPrecision(4))} %`;
  const shares = (s.state_shares ?? {}) as Record<string, number>;
  const profile = ["", ...states].filter((k) => Number(shares[k]) > 0);
  const parts = [
    Number(s.target_r) > 0 ? `requirement R ≥ ${pc(s.target_r, 0)}` : "no requirement",
    `switch-over ${pc(s.switch_p, 1)}`,
    `dormant ${pc(s.dormant_ratio, 0.1)}`,
    `derating Tj ≤ ${Number(s.derate_tj_c ?? 110) || "off"}${Number(s.derate_tj_c ?? 110) ? " °C" : ""}, I ≤ ${Number(s.derate_i ?? 0.75) ? pc(s.derate_i, 0.75) : "off"}`,
    profile.length
      ? `profile ${profile.map((k) => `${k || "Base"} ${Number(shares[k])} %`).join(", ")}`
      : "no mission profile",
  ];
  return (
    <details
      open={open}
      onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}
      className="text-[11px] text-slate-600"
    >
      <summary className="cursor-pointer truncate text-slate-500 hover:text-slate-800">
        <span className="font-medium text-slate-700">Settings</span> · {parts.join(" · ")}
      </summary>
      <div className="mt-1 space-y-1 rounded border border-slate-200 bg-slate-50 p-1.5">
        <RelSettings />
        <MissionProfile />
      </div>
    </details>
  );
}

/** Whether the loss-of-mission figure meets the requirement, if one is set. */
function Requirement({ r, target }: { r: number | null; target: number }) {
  if (!(target > 0) || r === null) return null;
  const met = r >= target;
  return (
    <span
      className={clsx(
        "ml-1 rounded px-1 text-[10px] font-medium",
        met ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800",
      )}
      title={`Requirement R ≥ ${(target * 100).toPrecision(6)} %`}
    >
      {met ? "meets" : "below"} {(target * 100).toPrecision(6).replace(/\.?0+$/, "")} %
    </span>
  );
}

const tabCls =
  "shrink-0 border-b-2 border-transparent px-3 py-1.5 text-xs whitespace-nowrap text-slate-600 hover:text-slate-900 data-[state=active]:border-blue-600 data-[state=active]:font-medium data-[state=active]:text-slate-900";

function Level({
  name,
  level,
  mission,
  target = 0,
}: {
  name: string;
  level: SuccessLevel;
  mission: string;
  target?: number;
}) {
  return (
    <div className="rounded border border-slate-200 bg-white px-2 py-1">
      <div className="text-[10px] tracking-wide text-slate-500 uppercase">{name}</div>
      <div className="text-xs">
        <b>MTBF</b> {hours(level.mtbf)} · <b>{fit(level.fit)}</b> FIT · <b>R({mission})</b>{" "}
        {level.r_mission === null ? "n/a" : `${(level.r_mission * 100).toFixed(3)} %`}
        <Requirement r={level.r_mission} target={target} />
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
  const target = Number(useStore((s) => s.project.settings.target_r) ?? 0);
  const [criticalOnly, setCriticalOnly] = useState(false);
  const [showMatrix, setShowMatrix] = useState(false);
  const [cell, setCell] = useState<{ sn: number; pn: number } | null>(null);
  // the Data view brings the Data tab forward (and leaving it, the power table)
  const wires = useView((s) => s.wires);
  const [tab, setTab] = useState(wires === "data" ? "data" : "power");
  const [seenWires, setSeenWires] = useState(wires);
  if (seenWires !== wires) {
    setSeenWires(wires); // the view changed: follow it
    setTab(wires === "data" ? "data" : tab === "data" ? "power" : tab);
  }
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
  const d = data?.data;
  const issues = [...(a?.issues ?? []), ...(d?.issues ?? [])];
  const errors = issues.filter((i) => i.severity === "error").length;
  const dataFlags = d?.issues.filter((i) => i.severity !== "info").length ?? 0;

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
    <Tabs.Root value={tab} onValueChange={setTab} className="flex h-full flex-col">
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
        <Tabs.Trigger value="data" className={tabCls}>
          Data{dataFlags ? ` (${dataFlags})` : ""}
        </Tabs.Trigger>
        <Tabs.Trigger value="issues" className={tabCls}>
          Issues{issues.length ? ` (${issues.length})` : ""}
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
      <Tabs.Content value="rel" className="min-h-0 flex-1 overflow-auto">
        {r && (
          // minmax(0, ...): the columns keep their 3:2 split - a wide table scrolls inside its own column
          // instead of pushing over the chart and the properties panel. Small screens stack them.
          <div className="grid h-full grid-cols-1 min-[900px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <div className="flex min-h-0 min-w-0 flex-col gap-1 p-2">
              <RelSettingsBox />
              <div className="grid gap-1 lg:grid-cols-3">
                <Level
                  name="Loss of mission (severity 1-2)"
                  level={r.loss_of_mission}
                  mission={r.mission_label}
                  target={target}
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
              <div className="min-h-0 min-w-0 flex-1 rounded border border-slate-200 bg-white">
                <DataTable
                  columns={relColumns}
                  data={relRows}
                  onRowClick={(b) => select([b.block_id])}
                />
              </div>
            </div>
            <div className="min-w-0 p-2">
              <Suspense fallback={<div className="p-2 text-xs text-slate-400">Loading chart…</div>}>
                <ReliabilityChart
                  curve={r.loss_of_mission.curve}
                  missionH={r.mission_h}
                  missionLabel={r.mission_label}
                />
              </Suspense>
            </div>
          </div>
        )}
      </Tabs.Content>
      <Tabs.Content value="fmeca" className="flex min-h-0 flex-1 flex-col">
        {r && (
          <>
            <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-2 py-1 text-[11px] text-slate-600">
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={criticalOnly}
                  onChange={(e) => setCriticalOnly(e.target.checked)}
                />
                Critical items only ({nCritical})
              </label>
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={showMatrix}
                  onChange={(e) => {
                    setShowMatrix(e.target.checked);
                    if (!e.target.checked) setCell(null);
                  }}
                />
                Criticality matrix
              </label>
              {cell && (
                <button
                  className="rounded bg-blue-50 px-1.5 text-blue-800 hover:bg-blue-100"
                  onClick={() => setCell(null)}
                >
                  SN {cell.sn} × PN {cell.pn} ✕
                </button>
              )}
            </div>
            <div className="flex min-h-0 flex-1">
              {showMatrix && (
                <div className="shrink-0 border-r border-slate-100 p-2">
                  <CriticalityMatrix rows={r.fmeca} pick={cell} onPick={setCell} />
                </div>
              )}
              <div className="min-w-0 flex-1">
                <DataTable
                  columns={fmecaColumns}
                  data={r.fmeca.filter(
                    (m) =>
                      (!criticalOnly || m.critical_item) &&
                      (!cell || (m.sn === cell.sn && m.pn === cell.pn)),
                  )}
                  onRowClick={(m) => select([m.block_id])}
                />
              </div>
            </div>
          </>
        )}
      </Tabs.Content>
      <Tabs.Content value="data" className="min-h-0 flex-1 overflow-auto">
        <DataPanel data={d} />
      </Tabs.Content>
      <Tabs.Content value="issues" className="min-h-0 flex-1 overflow-auto">
        <ul className="divide-y divide-slate-100 text-xs">
          {[
            ...issues,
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
