import { useState } from "react";
import clsx from "clsx";
import { bitRate, bits, byteRate, bytes, duration, pct, text } from "../format";
import { api } from "../api";
import { useCalcSheet, useStore } from "../store";
import type { DataBlockResult, DataLinkResult, DataResult } from "../types";
import { DataTable, type Column } from "./DataTable";

const busy = (u: number | null, eol?: number | null) => (
  <span
    className={clsx(
      u !== null && u > 1 && "font-medium text-red-700",
      eol !== undefined && eol !== null && eol > 1 && !(u !== null && u > 1) && "text-amber-700",
    )}
  >
    {pct(u, 0)}
    {eol !== undefined && eol !== null && eol !== u && ` (EOL ${pct(eol, 0)})`}
  </span>
);

const linkColumns: Column<DataLinkResult>[] = [
  { accessorKey: "src_name", header: "From" },
  { accessorKey: "dst_name", header: "To" },
  { accessorKey: "label", header: "Label" },
  { accessorKey: "standard", header: "Interface" },
  {
    accessorKey: "payload",
    header: "Carries",
    cell: (c) =>
      c.getValue() === "none"
        ? "control line"
        : String(c.getValue()).replace("stage:", "after stage "),
  },
  { accessorKey: "rate", header: "Rate →", cell: (c) => bitRate(c.getValue() as number) },
  {
    id: "back",
    header: "Rate ←",
    accessorFn: (l) => l.back_rate + l.own_back,
    cell: (c) => ((c.getValue() as number) ? bitRate(c.getValue() as number) : ""),
  },
  {
    id: "own",
    header: "Own traffic → / ←",
    accessorFn: (l) => l.own_fwd + l.own_back,
    cell: (c) =>
      c.row.original.own_fwd || c.row.original.own_back
        ? `${bitRate(c.row.original.own_fwd)} / ${bitRate(c.row.original.own_back)}`
        : "",
  },
  {
    accessorKey: "capacity",
    header: "Usable capacity",
    cell: (c) => ((c.getValue() as number) ? bitRate(c.getValue() as number) : "on the block"),
  },
  {
    accessorKey: "util",
    header: "Busy",
    cell: (c) => (
      <span title={c.row.original.bus ? `shared bus ${c.row.original.bus}` : undefined}>
        {busy(c.getValue() as number | null)}
        {c.row.original.bus && <span className="text-slate-500"> bus {c.row.original.bus}</span>}
        {!c.row.original.bus && c.row.original.half_duplex && (
          <span className="text-slate-500"> half duplex</span>
        )}
      </span>
    ),
  },
  {
    accessorKey: "mission_avg",
    header: "Mission average",
    cell: (c) => bitRate(c.getValue() as number),
  },
];

/** What the role's figures come to, in one line (as the export's detail column). */
function detail(b: DataBlockResult): string {
  switch (b.role) {
    case "producer":
      return b.produced.map((c) => `${c.name} ${bitRate(c.rate)}`).join(", ");
    case "processor":
      return [
        `RAM ${bits(b.ram_int_need)} of ${b.ram_int ? bits(b.ram_int) : "–"}`,
        b.ram_blocks ? `${b.ram_blocks_need}/${b.ram_blocks} blocks` : "",
        b.ram_ext_need ? `external ${bits(b.ram_ext_need)}` : "",
        b.comp_cores ? `${b.comp_cores} compressor cores` : "",
        ...b.resources.map(
          (x) => `${x.what} ${x.avail ? pct(x.util, 0) : x.need.toLocaleString()}`,
        ),
      ]
        .filter(Boolean)
        .join(" · ");
    case "memory":
      return `${byteRate(b.mem_demand)} of ${byteRate(b.mem_usable)} usable (peak ${byteRate(b.mem_peak)}, packing ${pct(b.mem_packing)}) · buffers ${bits(b.mem_need)} of ${bits(b.mem_size)}`;
    case "storage":
      return [
        `${b.devices} × ${byteRate(b.sto_write_typ)}${b.sto_write_eol !== b.sto_write_typ ? ` (EOL ${byteRate(b.sto_write_eol)})` : ""}`,
        `needs ${Number(b.devices_typ.toPrecision(3))}${b.devices_eol !== b.devices_typ ? ` (EOL ${Number(b.devices_eol.toPrecision(3))})` : ""}`,
        `${bytes(b.capacity)} fills in ${duration(b.fill_s)}`,
        `${bytes(b.day_in)}/day in, ${bytes(Math.min(b.day_in, b.day_out))} out${b.days_to_full !== null ? `, full after ${Number(b.days_to_full.toPrecision(3))} days` : ""}`,
        `${Number(b.mission_writes.toPrecision(3))} mission writes${b.endurance ? ` of ${b.endurance}` : ""}`,
      ].join(" · ");
    case "config":
      return `${bits(b.cfg_need)} of ${bits(b.cfg_size)} · loads in ${b.cfg_time === null ? "–" : duration(b.cfg_time)}`;
    case "downlink":
      return `${bitRate(b.dl_capacity)} usable · live ${bitRate(b.dl_live)} · playback ${bitRate(b.dl_playback)}`;
    default:
      return "";
  }
}

const blockColumns: Column<DataBlockResult>[] = [
  { accessorKey: "name", header: "Block" },
  { accessorKey: "role", header: "Role" },
  { accessorKey: "state", header: "State" },
  { accessorKey: "rate_in", header: "In", cell: (c) => byteRate((c.getValue() as number) / 8) },
  { accessorKey: "rate_out", header: "Out", cell: (c) => byteRate((c.getValue() as number) / 8) },
  {
    accessorKey: "util",
    header: "Busy / used",
    cell: (c) => busy(c.getValue() as number | null, c.row.original.util_eol),
  },
  { id: "detail", header: "Detail", accessorFn: detail },
  {
    accessorKey: "mission_avg_in",
    header: "Mission avg in",
    cell: (c) => byteRate((c.getValue() as number) / 8),
  },
];

/** The checks' settings: how rates read, the utilisation margin and the longest run the storage must hold. */
function DataSettings() {
  const s = useStore((st) => st.project.settings);
  const edit = useStore((st) => st.edit);
  const set = (key: string, v: number) =>
    edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }));
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
      <label
        className="flex items-center gap-1"
        title="How rates read everywhere on the Data page: networks quote bit/s (Gbit/s), storage and computers B/s (MB/s, GB/s). 1 B = 8 bit."
      >
        Rates in
        <select
          className="rounded border border-slate-300 bg-white px-1"
          value={text(s.rate_unit, "auto")}
          onChange={(e) =>
            edit((p) => ({ ...p, settings: { ...p.settings, rate_unit: e.target.value } }))
          }
        >
          <option value="auto">Auto (links bit/s, storage B/s)</option>
          <option value="bit">bit/s (Mbit/s, Gbit/s)</option>
          <option value="byte">B/s (MB/s, GB/s)</option>
        </select>
      </label>
      <label
        className="flex items-center gap-1"
        title="Warn when a link, memory, storage or RAM is busier than this (100 = only when over capacity)"
      >
        Margin: busy ≤
        <input
          type="number"
          min={0}
          max={100}
          step="any"
          className="w-14 rounded border border-slate-300 bg-white px-1 text-right"
          value={Number((Number(s.data_max_util ?? 0.8) * 100).toPrecision(6))}
          onChange={(e) =>
            set("data_max_util", Math.min(Math.max(Number(e.target.value) || 0, 0), 100) / 100)
          }
        />
        %
      </label>
      <label
        className="flex items-center gap-1"
        title="Longest continuous run (e.g. imaging pass) the storage must hold without offloading (0 = no check)"
      >
        Longest run
        <input
          type="number"
          min={0}
          step="any"
          className="w-16 rounded border border-slate-300 bg-white px-1 text-right"
          value={Number(s.data_run_s ?? 0)}
          onChange={(e) => set("data_run_s", Math.max(Number(e.target.value) || 0, 0))}
        />
        s
      </label>
      {(
        [
          ["seu_config", "SEU config", 9.18e-12, "Configuration-memory upsets per bit per day"],
          ["seu_uram", "UltraRAM", 5.29e-9, "UltraRAM upsets per bit per day"],
        ] as const
      ).map(([key, label, def, tip]) => (
        <label
          key={key}
          className="flex items-center gap-1"
          title={`${tip}, for the FPGA candidates in the calculation sheet. Default: GEO solar minimum behind 100 mil Al, 16 nm UltraScale+ (the CIS125 workbook) - use your orbit's and the family's figures.`}
        >
          {label}
          <input
            type="number"
            min={0}
            step="any"
            className="w-20 rounded border border-slate-300 bg-white px-1 text-right"
            value={Number(s[key] ?? def)}
            onChange={(e) => set(key, Math.max(Number(e.target.value) || 0, 0))}
          />
          /bit/day
        </label>
      ))}
      <span className="text-slate-400">
        Rates for the active system state; mission figures use the mission profile (Reliability
        tab).
      </span>
    </div>
  );
}

const STEP_STYLE: Record<string, string> = {
  producer: "border-sky-300 bg-sky-50",
  processor: "border-violet-300 bg-violet-50",
  memory: "border-amber-300 bg-amber-50",
  storage: "border-emerald-300 bg-emerald-50",
  downlink: "border-blue-300 bg-blue-50",
  none: "border-slate-300 bg-slate-50",
};

/** The data's life, path by path: where it is made, what processes it, where it is buffered and stored, and
 * where it is downlinked - with the rate reaching each step. A path's beginning that is the same as the one above
 * shows as "⋯", so branches (two NAND controllers, two PHYs, two bands) read as branches; a few paths show at
 * first. */
function Lifecycle({ data }: { data: DataResult }) {
  const select = useStore((s) => s.select);
  const [all, setAll] = useState(false);
  if (!data.paths.length) return null;
  const FIRST = 4;
  const paths = all ? data.paths : data.paths.slice(0, FIRST);
  const same = (i: number) => {
    // how many steps path i shares with the one before it
    if (i === 0) return 0;
    const [p, q] = [data.paths[i - 1], data.paths[i]];
    let k = 0;
    while (
      k < Math.min(p.length, q.length) - 1 &&
      p[k].block_id === q[k].block_id &&
      p[k].name === q[k].name
    )
      k++;
    return k;
  };
  return (
    <div className="max-h-32 shrink-0 space-y-0.5 overflow-auto text-[11px]">
      {paths.map((path, i) => {
        const k = same(i);
        return (
          <div key={i} className="flex flex-wrap items-center gap-0.5">
            {k > 0 && (
              // the shared beginning, down to the step it branches from
              <span
                className="px-1 text-slate-400"
                title={path
                  .slice(0, k)
                  .map((h) => h.name)
                  .join(" → ")}
              >
                ⋯ {path[k - 1].name}
              </span>
            )}
            {path.slice(k).map((h, j) => (
              <span key={j} className="flex items-center gap-0.5">
                {(j > 0 || k > 0) && (
                  <span
                    className="px-0.5 text-slate-400"
                    title={[h.label, h.via].filter(Boolean).join(" · ")}
                  >
                    → <span className="text-slate-500">{bitRate(h.rate)}</span> →
                  </span>
                )}
                <button
                  className={clsx("rounded border px-1.5 hover:brightness-95", STEP_STYLE[h.role])}
                  onClick={() => select([h.block_id])}
                  title={h.note || h.role}
                >
                  <b>{h.name}</b>
                  {h.note && <span className="text-slate-500"> {h.note}</span>}
                </button>
              </span>
            ))}
          </div>
        );
      })}
      {data.paths.length > FIRST && (
        <button className="text-sky-700 hover:underline" onClick={() => setAll(!all)}>
          {all ? "show fewer" : `show all ${data.paths.length} paths`}
        </button>
      )}
    </div>
  );
}

/** The data budget's findings - over capacity, over the margin, wiring that is probably not meant - in one
 * line that opens into the list; a finding selects its block. */
function Findings({ data }: { data: DataResult }) {
  const select = useStore((s) => s.select);
  const [open, setOpen] = useState(false);
  if (!data.issues.length)
    return <div className="text-[11px] text-emerald-700">✓ All data checks pass</div>;
  const order = { error: 0, warn: 1, info: 2 } as const;
  const list = [...data.issues].sort((a, b) => order[a.severity] - order[b.severity]);
  const n = (sev: string) => data.issues.filter((i) => i.severity === sev).length;
  const parts = [
    n("error") && <span className="font-medium text-red-700">{n("error")} errors</span>,
    n("warn") && <span className="text-amber-700">{n("warn")} warnings</span>,
    n("info") && <span className="text-slate-500">{n("info")} notes</span>,
  ].filter(Boolean);
  return (
    <div className="shrink-0 text-[11px]">
      <button className="flex items-center gap-1.5 hover:underline" onClick={() => setOpen(!open)}>
        <span className="text-slate-500">{open ? "▾" : "▸"} Findings:</span>
        {parts.map((p, i) => (
          <span key={i}>
            {i > 0 && <span className="text-slate-400">· </span>}
            {p}
          </span>
        ))}
      </button>
      {open && (
        <ul className="mt-0.5 max-h-40 space-y-px overflow-auto rounded border border-slate-200 bg-white p-1">
          {list.map((i, k) => (
            <li key={k}>
              <button
                className={clsx(
                  "w-full rounded px-1 text-left hover:bg-slate-50",
                  i.severity === "error"
                    ? "text-red-700"
                    : i.severity === "warn"
                      ? "text-amber-800"
                      : "text-slate-600",
                )}
                onClick={() => i.block_id && select([i.block_id])}
              >
                {i.severity === "error" ? "✕" : i.severity === "warn" ? "!" : "i"} {i.message}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ExampleButton({ name, label }: { name: "data" | "smallsat"; label: string }) {
  const load = useStore((s) => s.load);
  const dirty = useStore((s) => s.dirty);
  return (
    <button
      className="rounded border border-sky-300 bg-sky-50 px-2 py-0.5 text-sky-800 hover:bg-sky-100"
      onClick={() =>
        (!dirty || window.confirm("Discard the changes to the open project?")) &&
        void api.example(name).then((p) => load(p, `${name}-example.json`))
      }
    >
      {label}
    </button>
  );
}

export function DataPanel({ data }: { data?: DataResult }) {
  const select = useStore((s) => s.select);
  const selectEdge = useStore((s) => s.selectEdge);
  if (!data) return null;
  if (!data.links.length)
    return (
      <div className="space-y-1 p-3 text-xs text-slate-600">
        <p>
          No data links yet. To budget data rates: give blocks a <b>Data role</b> (properties panel:
          producer, processor, memory, storage, downlink), switch the canvas to the <b>Data</b> view
          (top left) and draw links between them (bottom ◆ to top ◆), then pick each link's
          interface (SpaceWire, CAN, UART, SPI, Camera Link, JESD204, SERDES…).
        </p>
        <p className="flex flex-wrap items-center gap-1 text-slate-500">
          Or start from an example:
          <ExampleButton name="data" label="Push-broom imager → FPGA → DDR4 + NAND" />
          <ExampleButton name="smallsat" label="Frame camera + SDR → eMMC → X-band downlink" />
        </p>
        <DataSettings />
      </div>
    );
  const rowClass = (r: { severity: string }) =>
    r.severity === "error" ? "text-red-700" : r.severity === "warn" ? "text-amber-700" : undefined;
  return (
    // the whole panel scrolls when it is short, so the tables never shrink to nothing
    <div className="flex h-full min-h-0 flex-col gap-1 overflow-auto p-2">
      <DataSettings />
      <div className="flex items-center gap-2 text-[11px] text-slate-700">
        <button
          className="rounded border border-sky-300 bg-sky-50 px-2 py-0.5 font-medium text-sky-800 hover:bg-sky-100"
          onClick={() => useCalcSheet.getState().show()}
        >
          Calculation sheet
        </button>
        <span>
          <b>{data.state ?? "Base"}</b>: produced {byteRate(data.total_produced / 8)} · into storage{" "}
          {byteRate(data.total_stored / 8)} · per day: produced {bytes(data.day_produced)},
          downlinked {data.day_downlinked ? bytes(data.day_downlinked) : "–"} · stored over the
          mission {bytes(data.mission_stored)}
        </span>
      </div>
      <Findings data={data} />
      <Lifecycle data={data} />
      <div className="grid min-h-[16rem] flex-1 grid-cols-1 gap-1 min-[1800px]:grid-cols-2">
        <div className="min-h-[8rem] min-w-0 rounded border border-slate-200 bg-white">
          <DataTable
            columns={linkColumns}
            data={data.links}
            onRowClick={(l) => selectEdge(`link:${l.link_id}`)}
            rowClass={rowClass}
          />
        </div>
        <div className="min-h-[8rem] min-w-0 rounded border border-slate-200 bg-white">
          <DataTable
            columns={blockColumns}
            data={data.blocks}
            onRowClick={(b) => select([b.block_id])}
            rowClass={rowClass}
          />
        </div>
      </div>
    </div>
  );
}
