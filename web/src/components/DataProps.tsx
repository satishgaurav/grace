import clsx from "clsx";
import { ArrowDown, ArrowUp, GripVertical, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { bitRate, bits, byteRate, bytes, duration, num, pct, text } from "../format";
import {
  addRoute,
  copyFunctions,
  fnNodeId,
  linksOf,
  pasteFunctions,
  reverseLink,
  suggestStandard,
  removeRoute,
  removeStage,
  routesOf,
  setRouteShare,
  setStages,
  stagesOf,
  updateBlock,
  updateLink,
  updateStage,
} from "../project";
import { useAnalysis } from "../hooks";
import { useCalcSheet, useStore } from "../store";
import type { Block, DataSchema, FieldSpec, Params, SignalLink } from "../types";
import { FieldRows } from "./Field";
import { Section } from "./Section";

type Item = Record<string, unknown>;

/** Which of a role's fields apply, given the values already chosen (e.g. NAND timing only for NAND). */
function shown(specs: FieldSpec[], v: Params): FieldSpec[] {
  const hide = new Set<string>();
  // the line rate only matters to line-scan channels
  const lineScan = ((v.data_channels as Item[] | undefined) ?? []).some(
    (c) => (c.type ?? "image") === "image",
  );
  if (!lineScan) ["line_rate_mode", "line_rate", "orbit_alt", "gsd"].forEach((k) => hide.add(k));
  else if (v.line_rate_mode === "orbit") hide.add("line_rate");
  else ["orbit_alt", "gsd"].forEach((k) => hide.add(k));
  if (v.mem_drain_mode !== "a set rate") hide.add("mem_drain");
  if (v.dl_mode === "modcod") hide.add("dl_rate");
  else ["dl_symrate", "dl_mod", "dl_code"].forEach((k) => hide.add(k));
  if (v.dl_contacts !== "passes") ["dl_passes", "dl_pass_min"].forEach((k) => hide.add(k));
  if ((v.sto_type ?? "NAND") === "NAND") hide.add("sto_write");
  else specs.filter((f) => f.key.startsWith("nand_")).forEach((f) => hide.add(f.key));
  return specs.filter((f) => !hide.has(f.key));
}

/** The fields each channel type uses (the rest stay hidden). */
const CHANNEL_KEYS: Record<string, string[]> = {
  image: ["pixels", "rows", "bits", "line_div"],
  frame: ["pixels", "rows", "fps", "bits"],
  samples: ["adc_ch", "sps", "bits"],
  fixed: ["rate"],
};
const CHANNEL_ONLY = new Set(Object.values(CHANNEL_KEYS).flat());

function itemFields(specs: FieldSpec[], it: Item): FieldSpec[] {
  if (specs.some((f) => f.key === "ratio")) {
    // a pipeline stage: a share dropped / added, or a ratio
    const kind = text(it.kind, "reduce");
    return specs.filter((f) =>
      f.key === "ratio"
        ? kind === "reduce"
        : f.key === "pct"
          ? kind === "discard" || kind === "add"
          : f.key === "split"
            ? kind !== "control" // a control IP passes no data to split
            : true,
    );
  }
  if (specs.some((f) => f.key === "pixels")) {
    const keys = CHANNEL_KEYS[text(it.type, "image")] ?? CHANNEL_KEYS.image;
    return specs.filter((f) => !CHANNEL_ONLY.has(f.key) || keys.includes(f.key));
  }
  return specs.filter(
    (f) => f.key !== "channel" || !["kbit", "Mbit"].includes(text(it.unit, "lines")),
  );
}

const iconBtn =
  "rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 disabled:opacity-30";

/** An editable list of small records (a producer's channels, a processor's stages and buffers), in order:
 * drag a row by its handle, or use the arrows, to move it. ``moved[i]`` (on a move or a removal) is where old
 * row i went - its new index, or null. */
function ItemList({
  title,
  specs,
  items,
  onChange,
  addLabel,
  noun,
}: {
  title: string;
  specs: FieldSpec[];
  items: Item[];
  onChange: (items: Item[], moved?: (number | null)[]) => void;
  addLabel: string;
  noun: string;
}) {
  const defaults = Object.fromEntries(specs.map((f) => [f.key, f.default]));
  const [dragged, setDragged] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const move = (from: number, to: number) => {
    if (from === to || to < 0 || to >= items.length) return;
    const order = items.map((_, i) => i);
    order.splice(to, 0, ...order.splice(from, 1)); // order[new] = old
    const moved = items.map((_, old) => order.indexOf(old));
    onChange(
      order.map((old) => items[old]),
      moved,
    );
  };
  const remove = (i: number) =>
    onChange(
      items.filter((_, j) => j !== i),
      items.map((_, j) => (j === i ? null : j < i ? j : j - 1)),
    );
  const many = items.length > 1;
  return (
    <div className="mt-2">
      <div className="mb-1 text-[11px] font-medium text-slate-600">{title}</div>
      <div className="space-y-1">
        {items.map((it, i) => (
          <div
            key={i}
            className={clsx(
              "relative rounded border border-slate-200 bg-slate-50 p-1 pr-5",
              many && "pl-5",
              dragged === i && "opacity-40",
              over === i &&
                dragged !== null &&
                dragged !== i &&
                (dragged > i
                  ? "shadow-[inset_0_2px_0_0_#2563eb]"
                  : "shadow-[inset_0_-2px_0_0_#2563eb]"),
            )}
            onDragOver={(e) => {
              if (dragged === null) return;
              e.preventDefault();
              setOver(i);
            }}
            onDrop={(e) => {
              e.preventDefault();
              if (dragged !== null) move(dragged, i);
              setDragged(null);
              setOver(null);
            }}
          >
            {many && (
              <div className="absolute top-1 left-0.5 flex flex-col items-center text-slate-400">
                <span
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("text/plain", String(i));
                    setDragged(i);
                  }}
                  onDragEnd={() => {
                    setDragged(null);
                    setOver(null);
                  }}
                  className="cursor-grab hover:text-slate-700"
                  title="Drag to reorder"
                  aria-label={`Drag ${noun} ${i + 1}`}
                >
                  <GripVertical size={12} />
                </span>
                <span className="text-[10px] tabular-nums">{i + 1}</span>
              </div>
            )}
            <FieldRows
              specs={itemFields(specs, it)}
              values={it}
              onChange={(k, v) => onChange(items.map((x, j) => (j === i ? { ...x, [k]: v } : x)))}
            />
            <div className="absolute top-1 right-0.5 flex flex-col">
              <button
                className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                title="Remove"
                aria-label={`Remove ${text(it.name)}`}
                onClick={() => remove(i)}
              >
                <Trash2 size={12} />
              </button>
              {many && (
                <>
                  <button
                    className={iconBtn}
                    disabled={i === 0}
                    title="Move up"
                    aria-label={`Move ${noun} ${i + 1} up`}
                    onClick={() => move(i, i - 1)}
                  >
                    <ArrowUp size={12} />
                  </button>
                  <button
                    className={iconBtn}
                    disabled={i === items.length - 1}
                    title="Move down"
                    aria-label={`Move ${noun} ${i + 1} down`}
                    onClick={() => move(i, i + 1)}
                  >
                    <ArrowDown size={12} />
                  </button>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
      <button
        className="mt-1 flex items-center gap-1 rounded border border-slate-300 px-1.5 py-0.5 text-[11px] hover:bg-slate-50"
        onClick={() => onChange([...items, { ...defaults }])}
      >
        <Plus size={12} /> {addLabel}
      </button>
    </div>
  );
}

const Line = ({ k, v, bad }: { k: string; v: string; bad?: boolean }) => (
  <>
    <span className="text-slate-500">{k}</span>
    <span className={bad ? "font-medium text-red-700" : "text-slate-800"}>{v}</span>
  </>
);

/** The block's results from the data-rate budget, under its settings. */
function DataSummary({ id }: { id: string }) {
  const d = useAnalysis().data?.data;
  const r = d?.blocks.find((x) => x.block_id === id);
  if (!r) return null;
  const over = (u: number | null) => u !== null && u > 1;
  const rows: [string, string, boolean?][] = [];
  if (r.role === "producer")
    rows.push(...r.produced.map((c): [string, string] => [c.name || "channel", bitRate(c.rate)]), [
      "Line rate",
      r.line_rate ? `${Number(r.line_rate.toPrecision(5))} lines/s` : "–",
    ]);
  if (r.rate_in > 0 || r.role !== "producer") rows.push(["In", byteRate(r.rate_in / 8)]);
  if (r.role === "producer" || r.role === "processor" || r.role === "none")
    rows.push(["Out", byteRate(r.rate_out / 8)]);
  if (r.role === "processor") {
    rows.push([
      "Internal RAM",
      `${bits(r.ram_int_need)} of ${r.ram_int ? bits(r.ram_int) : "–"}${r.ram_blocks ? ` (${r.ram_blocks_need}/${r.ram_blocks} blocks)` : ""}`,
      over(r.util),
    ]);
    if (r.ram_ext_need) rows.push(["External buffers", bits(r.ram_ext_need)]);
    if (r.comp_cores) rows.push(["Compressor cores", String(r.comp_cores)]);
    for (const x of r.resources)
      rows.push([
        x.what,
        `${x.need.toLocaleString()}${x.avail ? ` of ${x.avail.toLocaleString()} (${pct(x.util)})` : ""}`,
        over(x.util),
      ]);
    if (r.areas.length > 1)
      for (const a of r.areas)
        rows.push([
          `  ${a.name}`,
          `${a.functions.length} fn · ${a.links} links · ${bitRate(a.rate_in)} in${a.lut ? ` · ${a.lut.toLocaleString()} LUT` : ""}`,
        ]);
  }
  if (r.role === "config")
    rows.push(
      ...r.cfg_for.map((x): [string, string] => [
        `Configures ${x.name}`,
        `${bits(x.bits)} over ${x.standard} in ${x.time === null ? "–" : duration(x.time)}`,
      ]),
      ["Images x bitstream", `${bits(r.cfg_need)} of ${bits(r.cfg_size)}`, over(r.util)],
    );
  if (r.role === "memory")
    rows.push(
      ["Bandwidth", `${byteRate(r.mem_demand)} of ${byteRate(r.mem_usable)}`, over(r.util)],
      ["Busy", pct(r.util), over(r.util)],
      ["Pixel packing", pct(r.mem_packing)],
      ["Buffers", `${bits(r.mem_need)} of ${bits(r.mem_size)}`, r.mem_need > r.mem_size],
      ...(r.drain !== null || r.drain_eol !== null
        ? ([
            [
              "Read back at most",
              `${r.drain === null ? "as written" : byteRate(r.drain / 8)} (EOL ${r.drain_eol === null ? "as written" : byteRate(r.drain_eol / 8)})`,
            ],
            [
              "Fills at",
              `${byteRate(r.fill_rate / 8)} (EOL ${byteRate(r.fill_rate_eol / 8)})`,
              r.fill_rate > 0,
            ],
            [
              "Full after",
              `${r.overflow_s === null ? "never" : duration(r.overflow_s)} (EOL ${r.overflow_eol_s === null ? "never" : duration(r.overflow_eol_s)})`,
              r.overflow_s !== null,
            ],
            ...(d!.run_s > 0
              ? [
                  [
                    `Held after the ${duration(d!.run_s)} run`,
                    `${bytes(r.run_fill)} (EOL ${bytes(r.run_fill_eol)}) of ${bytes(r.mem_free)}`,
                    r.run_fill > r.mem_free,
                  ],
                ]
              : []),
          ] as [string, string, boolean?][])
        : []),
    );
  if (r.role === "downlink")
    rows.push(
      ["Usable", bitRate(r.dl_capacity)],
      ["Live", bitRate(r.dl_live), over(r.util)],
      ["Playback", bitRate(r.dl_playback)],
    );
  if (r.role === "storage")
    rows.push(
      [
        "Write speed",
        `${r.devices} × ${byteRate(r.sto_write_typ)}${r.sto_write_eol !== r.sto_write_typ ? ` (EOL ${byteRate(r.sto_write_eol)})` : ""}`,
      ],
      [
        "Busy",
        `${pct(r.util)}${r.util_eol !== r.util ? ` (EOL ${pct(r.util_eol)})` : ""}`,
        over(r.util),
      ],
      [
        "Devices needed",
        `${Number(r.devices_typ.toPrecision(3))}${r.devices_eol !== r.devices_typ ? ` (EOL ${Number(r.devices_eol.toPrecision(3))})` : ""}`,
        r.devices_eol > r.devices,
      ],
      ...(r.rate_out > 0
        ? [
            ["Played back", `${byteRate(r.rate_out / 8)} (${pct(r.read_util)} of read)`] as [
              string,
              string,
            ],
          ]
        : []),
      ["Capacity", bytes(r.capacity)],
      ["Time to fill", duration(r.fill_s)],
      [
        "Per day in / out",
        `${bytes(r.day_in)} / ${bytes(Math.min(r.day_in, r.day_out))}`,
        r.days_to_full !== null && r.day_out > 0,
      ],
      // played back through the FPGA / OBC: what each downlink can send a day
      ...r.playback_via.map(
        (v) =>
          [
            `  via ${v.name}`,
            `${bitRate(v.rate)} × ${duration(v.contact_s)}/day = ${bytes((v.rate * v.contact_s) / 8)}`,
          ] as [string, string],
      ),
      ...(r.days_to_full !== null
        ? [
            ["Full after", `${num(r.days_to_full)} days`, r.day_out > 0] as [
              string,
              string,
              boolean,
            ],
          ]
        : []),
      ...(d!.run_s > 0
        ? [
            [`Longest run (${duration(d!.run_s)})`, bytes(r.run_need), r.run_need > r.capacity] as [
              string,
              string,
              boolean,
            ],
          ]
        : []),
      [
        "Mission writes",
        `${Number(r.mission_writes.toPrecision(3))}${r.endurance ? ` of ${r.endurance} P/E` : ""}`,
        r.endurance > 0 && r.mission_writes > r.endurance,
      ],
    );
  return (
    <div
      className={`mt-2 grid grid-cols-[minmax(0,1fr)_auto] gap-x-2 rounded border px-1.5 py-1 text-[11px] ${
        r.severity === "error"
          ? "border-red-200 bg-red-50"
          : r.severity === "warn"
            ? "border-amber-200 bg-amber-50"
            : "border-sky-200 bg-sky-50"
      }`}
    >
      {rows.map(([k, v, bad]) => (
        <Line key={k} k={k} v={v} bad={bad} />
      ))}
      {r.state !== "on" && (
        <span className="col-span-2 text-slate-500">{r.state}: no data in this state</span>
      )}
    </div>
  );
}

/** A block's part in the data-rate budget: its role and the figures that role needs. */
export function DataSection({ schema, block: b }: { schema: DataSchema; block: Block }) {
  const edit = useStore((s) => s.edit);
  const project = useStore((s) => s.project);
  const set = (patch: Params) =>
    edit((p) => updateBlock(p, b.id, (x) => ({ ...x, params: { ...x.params, ...patch } })));
  const role = text(b.params.data_role, "none");
  const v = b.params;
  const onRoleField = (k: string, val: unknown) => {
    if (k === "mem_standard") set({ ...schema.memory_standards[String(val)] });
    else if (k === "fpga_part") set({ ...(schema.fpga_parts[String(val)] ?? { fpga_part: val }) });
    else if (k === "nand_if") set({ nand_if: val, nand_mts: schema.nand_interfaces[String(val)] });
    else set({ [k]: val });
  };
  const nLinks = linksOf(project).filter(
    (l) => l.data && (l.provider === b.id || l.dependent === b.id),
  ).length;
  const specs = {
    producer: schema.producer_fields,
    processor: schema.processor_fields,
    memory: schema.memory_fields,
    storage: schema.storage_fields,
    downlink: schema.downlink_fields,
    config: schema.config_fields,
  }[role];
  return (
    <Section title="Data">
      <FieldRows specs={schema.block_fields} values={v} onChange={(k, val) => set({ [k]: val })} />
      {specs && (
        <div className="mt-1">
          <FieldRows specs={shown(specs, v)} values={v} onChange={onRoleField} />
        </div>
      )}
      {role === "producer" && (
        <ItemList
          title="Channels"
          specs={schema.channel_fields}
          items={(v.data_channels as Item[]) ?? []}
          onChange={(items) => set({ data_channels: items })}
          noun="channel"
          addLabel="Add channel"
        />
      )}
      {role === "processor" && (
        <ItemList
          title="Functions inside (in the Data view: draw routes between them, square to square)"
          specs={schema.stage_fields}
          items={stagesOf(v)}
          // links taking the data after a stage follow it when stages move or go
          onChange={(items, moved) => edit((p) => setStages(p, b.id, items, moved))}
          noun="stage"
          addLabel="Add stage"
        />
      )}
      {role === "processor" && (
        <ItemList
          title="Buffers"
          specs={schema.buffer_fields}
          items={(v.data_buffers as Item[]) ?? []}
          onChange={(items) => set({ data_buffers: items })}
          noun="buffer"
          addLabel="Add buffer"
        />
      )}
      {role === "storage" && (
        <p className="mt-1 text-[11px] text-slate-500">
          Devices = Quantity (Electrical / thermal); the data is striped across them.
        </p>
      )}
      {role !== "none" && <DataSummary id={b.id} />}
      {role !== "none" && (
        <button
          className="mt-1 w-full rounded border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800 hover:bg-sky-100"
          onClick={() => useCalcSheet.getState().show(`block-${b.id}`)}
        >
          Show the calculation step by step
        </button>
      )}
      {role !== "none" && !nLinks && (
        <p className="mt-1 text-[11px] text-slate-500">
          No data links yet: draw a signal link (bottom ◆ to top ◆) and tick <i>Data link</i> on it.
        </p>
      )}
    </Section>
  );
}

/** A selected signal link's data side: whether data flows on it, over what interface, and how busy it is. */
export function DataLinkFields({ schema, link: l }: { schema: DataSchema; link: SignalLink }) {
  const edit = useStore((s) => s.edit);
  const provider = useStore((s) => s.project.blocks.find((x) => x.id === l.provider));
  const dependent = useStore((s) => s.project.blocks.find((x) => x.id === l.dependent));
  // sharing by capacity only matters where the provider has more than one link out
  const siblings = useStore(
    (s) => linksOf(s.project).filter((x) => x.data && x.provider === l.provider).length,
  );
  // main / redundant only matters where two blocks have more than one link
  const pair = useStore(
    (s) =>
      linksOf(s.project).filter(
        (x) => x.data && x.provider === l.provider && x.dependent === l.dependent,
      ).length,
  );
  const fnsOf = (b: Block | undefined) =>
    b?.params.data_role === "processor" ? stagesOf(b.params) : [];
  // what it can carry: the provider's input, its output, or the data after any of its stages
  const pipeline = provider?.params.data_role === "processor" ? stagesOf(provider.params) : [];
  const carries = (f: FieldSpec): FieldSpec =>
    f.key !== "payload"
      ? f
      : {
          ...f,
          choices: [
            "auto",
            "raw",
            "processed",
            ...pipeline.map((_, i) => `stage:${i + 1}`),
            "none",
          ],
          labels: [
            "auto",
            "raw (what it receives)",
            "processed (after the last stage)",
            ...pipeline.map((st, i) => `after ${i + 1}: ${text(st.name, `stage ${i + 1}`)}`),
            "none: a control line, own traffic only",
          ],
        };
  const r = useAnalysis().data?.data?.links.find((x) => x.link_id === l.id);
  const std = (name: string) => {
    const { note: _note, payload: _p, share: _s, ...rest } = schema.link_standards[name] ?? {};
    return rest;
  };
  const set = (patch: Partial<SignalLink>) => edit((p) => updateLink(p, l.id, patch));
  const values = { ...schema.link_standards.SpaceWire, ...l } as Params;
  // the interface what it joins points to (the function names, the chain, the far block's other links), worked
  // out without this link itself - offered when it differs (e.g. a SpaceWire default in a 10G Ethernet chain)
  const suggested = useStore((s) =>
    suggestStandard(
      { ...s.project, signal_links: linksOf(s.project).filter((x) => x.id !== l.id) },
      { block: l.provider, fn: l.src_fn },
      { block: l.dependent, fn: l.dst_fn },
    ),
  );
  const note = schema.link_standards[String(values.standard)]?.note;
  return (
    <div className="mb-2 text-xs">
      <label className="mb-1 flex items-center gap-1.5 text-slate-700">
        <input
          type="checkbox"
          checked={!!l.data}
          onChange={(e) =>
            set(
              e.target.checked
                ? {
                    data: true,
                    ...std(l.standard ?? "SpaceWire"),
                    payload: l.payload ?? "auto",
                    share: l.share ?? 1,
                  }
                : { data: false },
            )
          }
        />
        Data link - data flows from the provider to the dependent
      </label>
      {l.data && (
        <>
          <FieldRows
            specs={schema.link_fields
              .filter((f) => {
                const std = text(values.standard);
                // a memory / NAND bus is checked on the block it feeds: its lane figures don't apply
                if (std === "Memory / NAND bus")
                  return !["lane_rate", "lanes", "efficiency", "eth_proto", "eth_mtu"].includes(
                    f.key,
                  );
                // Ethernet works its efficiency out from the protocol and MTU
                if (std.startsWith("Ethernet")) return f.key !== "efficiency";
                // leaving from a named function, it carries that function's output
                if (f.key === "payload" && l.src_fn) return false;
                // two-way only into a memory or a storage (read back / played back by the same controller)
                if (f.key === "read_back")
                  return ["memory", "storage"].includes(String(dependent?.params.data_role));
                if (f.key === "back_share")
                  return !!l.read_back && dependent?.params.data_role === "memory";
                // a control line carries only its own traffic
                if (f.key === "share") return l.payload !== "none" && !l.fill;
                if (f.key === "own_join") return !!l.own_fwd;
                if (f.key === "fill") return siblings > 1 || !!l.fill;
                if (f.key === "standby") return pair > 1 || !!l.standby;
                if (f.key === "duplex") return !!l.own_back || !!l.read_back;
                return !f.key.startsWith("eth_");
              })
              .map(carries)}
            values={values}
            onChange={(k, val) =>
              set(k === "standard" ? { standard: String(val), ...std(String(val)) } : { [k]: val })
            }
          />
          {(
            [
              ["src_fn", "From function", provider, "its output (last function)"],
              ["dst_fn", "To function", dependent, "its input (first function)"],
            ] as const
          ).map(([key, label, blk, none]) =>
            fnsOf(blk).length ? (
              <label
                key={key}
                className="mt-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2"
                title={`Which function inside ${blk!.name} the data ${key === "src_fn" ? "leaves from" : "goes to"}`}
              >
                <span className="truncate text-slate-600">
                  {label} ({blk!.name})
                </span>
                <select
                  className="rounded border border-slate-300 bg-white px-1 py-0.5 text-xs"
                  value={l[key] ?? ""}
                  onChange={(e) => set({ [key]: e.target.value || undefined })}
                >
                  <option value="">{none}</option>
                  {fnsOf(blk).map((x) => (
                    <option key={x.id} value={x.id}>
                      {text(x.name, x.id)}
                    </option>
                  ))}
                </select>
              </label>
            ) : null,
          )}
          {note && <p className="mt-1 text-[11px] text-slate-500">{note}</p>}
          {l.data &&
            r?.util !== undefined &&
            r.util !== null &&
            r.util > 1 &&
            suggested !== text(values.standard) &&
            schema.link_standards[suggested] && (
              <p className="mt-1 flex items-center gap-1 text-[11px] text-slate-600">
                <span className="flex-1">
                  Over capacity - what it joins points to <b>{suggested}</b>
                </span>
                <button
                  className="rounded border border-sky-300 bg-sky-50 px-1.5 text-sky-800 hover:bg-sky-100"
                  onClick={() => set({ standard: suggested, ...std(suggested) })}
                >
                  Use
                </button>
              </p>
            )}
          {r && (
            <div
              className={`mt-1 grid grid-cols-[minmax(0,1fr)_auto] gap-x-2 rounded border px-1.5 py-1 text-[11px] ${
                r.severity === "error"
                  ? "border-red-200 bg-red-50"
                  : r.severity === "warn"
                    ? "border-amber-200 bg-amber-50"
                    : "border-sky-200 bg-sky-50"
              }`}
            >
              <Line
                k={
                  r.payload === "none"
                    ? "Carries (control line)"
                    : `Carries (${r.payload.replace("stage:", "after stage ")})`
                }
                v={bitRate(r.rate)}
              />
              <Line k="Usable capacity" v={r.capacity ? bitRate(r.capacity) : "on the block"} />
              {r.capacity > 0 &&
                r.util !== null &&
                r.util > 1 &&
                !r.bus &&
                Number(values.lanes) > 0 && (
                  <Line
                    k="Lanes needed"
                    v={`${Math.ceil(r.util * Number(values.lanes) - 1e-9)} at this lane rate`}
                    bad
                  />
                )}
              {(r.own_fwd > 0 || r.own_back > 0) && (
                <Line k="Own traffic → / ←" v={`${bitRate(r.own_fwd)} / ${bitRate(r.own_back)}`} />
              )}
              {l.read_back && <Line k="Read back" v={bitRate(r.back_rate)} />}
              {r.bus && <Line k={`Bus ${r.bus} (${r.bus_links} links)`} v={bitRate(r.bus_rate)} />}
              {r.standby && (
                <Line
                  k="If it takes over"
                  v={`${bitRate(r.failover_load)} · ${pct(r.failover_util)}`}
                  bad={r.failover_util !== null && r.failover_util > 1}
                />
              )}
              <Line
                k={r.bus ? "Bus busy" : r.half_duplex ? "Busy (half duplex: → + ←)" : "Busy"}
                v={pct(r.util)}
                bad={r.util !== null && r.util > 1}
              />
              <Line k="Mission average" v={bitRate(r.mission_avg)} />
            </div>
          )}
          <div className="mt-1 flex gap-1">
            <button
              className="flex-1 rounded border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800 hover:bg-sky-100"
              onClick={() => useCalcSheet.getState().show(`link-${l.id}`)}
            >
              Show the calculation step by step
            </button>
            <button
              className="rounded border border-slate-300 px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-50"
              title={`Turn it round: ${dependent?.name ?? "?"} → ${provider?.name ?? "?"} (drawn the wrong way, e.g. from a NAND into its controller)`}
              onClick={() => edit((p) => reverseLink(p, l.id))}
            >
              ⇄ Reverse
            </button>
          </div>
        </>
      )}
    </div>
  );
}

/** A function inside a processor, selected on the Data view: what it does, its routes and links, its load. */
export function FunctionProps({
  schema,
  block: b,
  fn,
}: {
  schema: DataSchema;
  block: Block;
  fn: string;
}) {
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const project = useStore((s) => s.project);
  const row = useAnalysis()
    .data?.data?.blocks.find((x) => x.block_id === b.id)
    ?.stages.find((x) => x.id === fn);
  const stages = stagesOf(b.params);
  const st = stages.find((x) => x.id === fn);
  if (!st) return null;
  const name = (id: string) => text(stages.find((x) => x.id === id)?.name, id);
  const { routes } = routesOf(b.params);
  const out = routes.filter((r) => r.from === fn);
  const into = routes.filter((r) => r.to === fn);
  const blockName = (id: string) => project.blocks.find((x) => x.id === id)?.name ?? id;
  const links = linksOf(project).filter(
    (l) => (l.provider === b.id && l.src_fn === fn) || (l.dependent === b.id && l.dst_fn === fn),
  );
  const others = stages.filter((x) => x.id !== fn && !out.some((r) => r.to === x.id));
  return (
    <Section title={`Function in ${b.name}`}>
      <FieldRows
        specs={itemFields(schema.stage_fields, st)}
        values={st}
        onChange={(k, v) => edit((p) => updateStage(p, b.id, fn, { [k]: v }))}
      />
      {row && (
        <div className="mt-2 grid grid-cols-[minmax(0,1fr)_auto] gap-x-2 rounded border border-violet-200 bg-violet-50 px-1.5 py-1 text-[11px]">
          <Line k="In → out" v={`${byteRate(row.rate_in / 8)} → ${byteRate(row.rate_out / 8)}`} />
          {row.core_rate > 0 && (
            <Line
              k="Instances"
              v={`${row.fitted ? `${row.fitted} fitted, ` : ""}${row.needed} needed`}
              bad={row.fitted > 0 && row.needed > row.fitted}
            />
          )}
          {row.util !== null && <Line k="Busy" v={pct(row.util)} bad={row.util > 1} />}
        </div>
      )}
      <div className="mt-2 text-[11px] font-medium text-slate-600">Data goes on to</div>
      <ul className="text-[11px]">
        {out.map((r) => (
          <li key={r.to} className="flex items-center gap-1">
            <span className="truncate">→ {name(r.to)}</span>
            <input
              type="number"
              min={0}
              max={100}
              className="ml-auto w-14 rounded border border-slate-300 px-1 text-right"
              title="Share of this function's output sent along this route"
              value={Number(((r.share ?? 1) * 100).toPrecision(6))}
              onChange={(e) =>
                edit((p) =>
                  setRouteShare(
                    p,
                    b.id,
                    fn,
                    r.to,
                    Math.min(Math.max(Number(e.target.value) || 0, 0), 100) / 100,
                  ),
                )
              }
            />
            %
            <button
              className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
              title="Remove this route"
              aria-label={`Remove the route to ${name(r.to)}`}
              onClick={() => edit((p) => removeRoute(p, b.id, fn, r.to))}
            >
              <Trash2 size={12} />
            </button>
          </li>
        ))}
        {links
          .filter((l) => l.provider === b.id)
          .map((l) => (
            <li key={l.id} className="text-sky-800">
              → {blockName(l.dependent)} <span className="text-slate-500">({l.standard})</span>
            </li>
          ))}
        {!out.length && !links.some((l) => l.provider === b.id) && (
          <li className="text-slate-400">
            – (nothing: draw a route or link from its right square)
          </li>
        )}
      </ul>
      {st.kind !== "control" &&
        out.length + links.filter((l) => l.provider === b.id).length > 1 &&
        text(st.split, "copy to each") === "copy to each" && (
          <p className="mt-0.5 text-[11px] text-amber-700">
            Each of these gets a full copy of its output. To share it between them (two NAND
            controllers, two ports), set <i>Out</i> to split evenly or by capacity.
          </p>
        )}
      {others.length > 0 && (
        <select
          className="mt-1 w-full rounded border border-slate-300 px-1 py-0.5 text-[11px]"
          value=""
          aria-label="Route this function's data on to"
          onChange={(e) => e.target.value && edit((p) => addRoute(p, b.id, fn, e.target.value))}
        >
          <option value="">+ Route on to…</option>
          {others.map((x) => (
            <option key={x.id} value={x.id}>
              {text(x.name, x.id)}
            </option>
          ))}
        </select>
      )}
      <div className="mt-2 text-[11px] font-medium text-slate-600">Data comes from</div>
      <ul className="text-[11px]">
        {into.map((r) => (
          <li key={r.from}>← {name(r.from)}</li>
        ))}
        {links
          .filter((l) => l.dependent === b.id)
          .map((l) => (
            <li key={l.id} className="text-sky-800">
              ← {blockName(l.provider)} <span className="text-slate-500">({l.standard})</span>
            </li>
          ))}
        {!into.length && !links.some((l) => l.dependent === b.id) && (
          <li className="text-slate-400">
            {!routesOf(b.params).explicit ||
            stages.find(
              (x) =>
                !routes.some((r) => r.to === x.id) &&
                !linksOf(project).some((l) => l.dependent === b.id && l.dst_fn === x.id),
            )?.id === fn
              ? "data arriving at the processor without a function named"
              : "nothing yet: draw a route or link into its left square"}
          </li>
        )}
      </ul>
      <div className="mt-2 flex gap-1">
        <button
          className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50"
          onClick={() => select([b.id])}
        >
          Select {b.name}
        </button>
        <button
          className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50"
          title="Another one of these, unconnected - e.g. a second RAM controller for a second RAM (Ctrl/Cmd+C, V copies and pastes too, also into another processor)"
          onClick={() => {
            let ids: string[] = [];
            edit((p) => {
              const c = copyFunctions(p, b.id, [fn]);
              if (!c) return p;
              const r = pasteFunctions(p, b.id, c);
              ids = r.ids;
              return r.project;
            });
            if (ids.length) select([fnNodeId(b.id, ids[0])]);
          }}
        >
          Duplicate
        </button>
        <button
          className="rounded border border-slate-300 px-2 py-0.5 text-xs text-red-700 hover:bg-red-50"
          onClick={() => {
            edit((p) => removeStage(p, b.id, fn));
            select([b.id]);
          }}
        >
          Remove function
        </button>
      </div>
    </Section>
  );
}
