import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import clsx from "clsx";
import { useUpdateNodeInternals } from "@xyflow/react";
import { memo, useEffect } from "react";
import type { LinkPort } from "../linkPorts";
import { bitRate, bits, byteRate, bytes, duration, num, text } from "../format";
import { BLOCK_HEADER, BLOCK_ROW, inLabel, nIn, nOut, outLabel } from "../project";
import type { Block, BlockResult, DataBlockResult } from "../types";

export type BlockNodeData = {
  block: Block;
  result?: BlockResult;
  showMpn: boolean;
  ambient: number;
  /** a connection point per signal / data link (see linkPorts) */
  ports?: LinkPort[];
  /** Data view: this block's data budget (null until the first results); undefined = normal view */
  data?: {
    row: DataBlockResult | null;
    margin: number;
    container?: boolean;
    lanes?: { name: string; y: number }[]; // a processor's areas: a row of functions each, named above it
  };
};
export type BlockNodeType = Node<BlockNodeData, "block">;

const HEADER = BLOCK_HEADER;
const ROW = BLOCK_ROW;

const KIND_STYLE: Record<Block["kind"], { body: string; head: string }> = {
  source: { body: "bg-sky-50", head: "bg-sky-300" },
  regulator: { body: "bg-amber-50", head: "bg-amber-300" },
  switch: { body: "bg-violet-50", head: "bg-violet-300" },
  load: { body: "bg-emerald-50", head: "bg-emerald-300" },
};

function heatRatio(b: Block, r: BlockResult | undefined, ambient: number) {
  if (!r || r.tj === null || b.kind === "source") return null;
  const span = Math.max(Number(b.params.tj_max ?? 0) - ambient, 1);
  return Math.max(0, Math.min(1, (r.tj - ambient) / span));
}

/** A labelled utilisation bar: green up to the margin, amber above it, red over capacity. */
function Use({
  label,
  value,
  u,
  margin,
}: {
  label: string;
  value: string;
  u: number | null;
  margin: number;
}) {
  return (
    <div>
      <div className="flex justify-between gap-2">
        <span className="text-slate-600">{label}</span>
        <span
          className={clsx(
            "tabular-nums",
            u !== null && u > 1
              ? "font-semibold text-red-700"
              : u !== null && u > margin
                ? "text-amber-700"
                : "text-slate-800",
          )}
        >
          {value}
        </span>
      </div>
      {u !== null && (
        <div className="h-1 rounded bg-slate-200">
          <div
            className={clsx(
              "h-1 rounded",
              u > 1 ? "bg-red-600" : u > margin ? "bg-amber-500" : "bg-sky-500",
            )}
            style={{ width: `${Math.min(Math.max(u * 100, 2), 100)}%` }}
          />
        </div>
      )}
    </div>
  );
}

const pc = (u: number | null) => (u === null ? "–" : `${Math.round(u * 100)} %`);
const Line = ({ k, v }: { k: string; v: string }) => (
  <div className="flex justify-between gap-2">
    <span className="text-slate-600">{k}</span>
    <span className="truncate text-slate-800 tabular-nums">{v}</span>
  </div>
);

/** The Data view's body: what the block makes, moves, buffers or stores, and how full or busy it is. */
function DataBody({
  b,
  row: d,
  margin,
  container = false,
}: {
  b: Block;
  row: DataBlockResult | null;
  margin: number;
  /** a processor drawn as a box holding its functions: they show the stages, so the summary is short */
  container?: boolean;
}) {
  if (b.params.data_budget === false)
    return (
      <div className="px-2 py-1 text-slate-500">
        Outside the data budget - drawn, not counted (tick <i>In the data budget</i> to count it)
      </div>
    );
  if (!d) return <div className="px-2 py-1 text-slate-400">no data role results yet</div>;
  const p = b.params;
  return (
    <div className="space-y-1 px-2 py-1">
      {d.role === "producer" && (
        <>
          {d.produced.map((c) => (
            <Line key={c.name} k={c.name || "channel"} v={bitRate(c.rate)} />
          ))}
          {d.line_rate !== null && <Line k="Line rate" v={`${num(d.line_rate, 5)} lines/s`} />}
          <Line k="Out" v={byteRate(d.rate_out / 8)} />
        </>
      )}
      {d.role === "processor" && (
        <>
          <Line
            k={container ? "In → out" : "In"}
            v={
              container
                ? `${byteRate(d.rate_in / 8)} → ${byteRate(d.rate_out / 8)}`
                : byteRate(d.raw_out / 8)
            }
          />
          {/* the pipeline inside: each stage and what is left after it */}
          {!container &&
            d.stages.map((st, i) => (
              <div
                key={i}
                className="flex justify-between gap-2 border-l-2 border-violet-300 pl-1.5"
              >
                <span className="truncate text-slate-600">
                  ↓ {st.name}{" "}
                  <span className="text-slate-400">
                    {st.kind === "reduce"
                      ? `÷${num(st.ratio)}`
                      : `${st.kind === "discard" ? "−" : "+"}${num(st.pct * 100)} %`}
                    {st.cores ? ` · ${st.cores} cores` : ""}
                  </span>
                </span>
                <span className="shrink-0 text-slate-800 tabular-nums">
                  {byteRate(st.rate_out / 8)}
                </span>
              </div>
            ))}
          {!container && <Line k="Out" v={byteRate(d.rate_out / 8)} />}
          <Use
            label="Internal RAM"
            value={`${bits(d.ram_int_need)} / ${d.ram_int ? bits(d.ram_int) : "?"}`}
            u={d.ram_int ? d.ram_int_need / d.ram_int : null}
            margin={margin}
          />
          {d.proc_capacity > 0 && (
            <Use label="Datapath" value={pc(d.proc_util)} u={d.proc_util} margin={margin} />
          )}
          {d.resources.length > 0 && (
            <Line
              k={`Logic (${d.resources.map((x) => x.what.replace("Flip-flops", "FF").replace(" blocks", "")).join(" · ")})`}
              v={d.resources
                .map((x) => (x.util !== null ? pc(x.util) : x.need.toLocaleString()))
                .join(" · ")}
            />
          )}
          {(d.xcvr_need > 0 || d.io_need > 0) && (
            <Line
              k="XCVR · I/O"
              v={`${d.xcvr_need}${d.xcvr_avail ? `/${d.xcvr_avail}` : ""} · ${d.io_need}${d.io_avail ? `/${d.io_avail}` : ""}`}
            />
          )}
          {d.ram_ext_need > 0 && !container && (
            <Line k="External buffers" v={bits(d.ram_ext_need)} />
          )}
          {d.controllers.length > 0 && !container && (
            <div className="flex flex-wrap gap-0.5 pt-0.5">
              {d.controllers.map((c, i) => (
                <span
                  key={i}
                  className="rounded bg-violet-50 px-1 text-[10px] text-violet-800"
                  title={`${c.what} for ${c.to}${c.detail ? ` - ${c.detail}` : ""}`}
                >
                  {c.what.replace(" controller", " ctrl")}
                  {c.count > 1 ? ` ×${c.count}` : ""}
                </span>
              ))}
            </div>
          )}
        </>
      )}
      {d.role === "memory" && (
        <>
          <Line
            k={text(p.mem_standard, "RAM")}
            v={`${num(Number(p.mem_mts ?? 0), 4)} MT/s × ${text(p.mem_width, "16")} bit`}
          />
          <Use
            label="Bandwidth"
            value={`${byteRate(d.mem_demand)} / ${byteRate(d.mem_usable)}`}
            u={d.util}
            margin={margin}
          />
          <Use
            label="Buffers"
            value={`${bits(d.mem_need)} / ${bits(d.mem_size)}`}
            u={d.mem_size ? d.mem_need / d.mem_size : null}
            margin={margin}
          />
          {/* as a buffer: read back no faster than what follows takes, it fills during a run */}
          {(d.drain !== null || d.drain_eol !== null) && (
            <>
              <Line
                k="Fills at"
                v={`${byteRate(d.fill_rate / 8)} · EOL ${byteRate(d.fill_rate_eol / 8)}`}
              />
              <Use
                label={d.fill_rate > 0 ? "Run fill" : "Run fill (EOL)"}
                value={`${bytes(d.fill_rate > 0 ? d.run_fill : d.run_fill_eol)} / ${bytes(d.mem_free)}${
                  (d.fill_rate > 0 ? d.overflow_s : d.overflow_eol_s) !== null
                    ? ` · full ${duration(d.fill_rate > 0 ? d.overflow_s : d.overflow_eol_s)}`
                    : ""
                }`}
                u={
                  d.mem_free > 0
                    ? (d.fill_rate > 0 ? d.run_fill : d.run_fill_eol) / d.mem_free
                    : null
                }
                margin={d.fill_rate > 0 ? margin : 1}
              />
            </>
          )}
        </>
      )}
      {d.role === "storage" && (
        <>
          <Line k="In" v={byteRate(d.rate_in / 8)} />
          <Use
            label={`Write ${d.devices} × ${byteRate(d.sto_write_typ)}`}
            value={pc(d.util)}
            u={d.util}
            margin={margin}
          />
          {d.util_eol !== null && d.util_eol !== d.util && (
            <Use label="…at end of life" value={pc(d.util_eol)} u={d.util_eol} margin={1} />
          )}
          <Line k="Fills in" v={`${duration(d.fill_s)} · ${bytes(d.capacity)}`} />
          {d.endurance > 0 && (
            <Use
              label="Mission wear"
              value={`${num(d.mission_writes)} / ${num(d.endurance)} P/E`}
              u={d.mission_writes / d.endurance}
              margin={margin}
            />
          )}
        </>
      )}
      {d.role === "storage" && d.day_in > 0 && (
        <Line
          k="Per day in / out"
          v={`${bytes(d.day_in)} / ${bytes(Math.min(d.day_in, d.day_out))}${d.days_to_full !== null && d.day_out > 0 ? ` · full in ${num(d.days_to_full)} d` : ""}`}
        />
      )}
      {d.role === "downlink" && (
        <>
          <Line k="Usable" v={bitRate(d.dl_capacity)} />
          <Line
            k="Contacts"
            v={`${num(d.contact_s / 60)} min/day · ${bytes(d.day_capacity)}/day`}
          />
          <Use label="Live" value={bitRate(d.dl_live)} u={d.util} margin={margin} />
          <Line k="Playback" v={bitRate(d.dl_playback)} />
        </>
      )}
      {d.role === "none" && (
        <Line k="In → out" v={`${byteRate(d.rate_in / 8)} → ${byteRate(d.rate_out / 8)}`} />
      )}
      {d.state !== "on" && <div className="text-slate-500">{d.state} in this state: no data</div>}
    </div>
  );
}

const ROLE_STYLE: Record<string, string> = {
  producer: "bg-sky-200",
  processor: "bg-violet-200",
  memory: "bg-amber-200",
  storage: "bg-emerald-200",
  downlink: "bg-blue-200",
  none: "bg-slate-200",
};

const SIDE = {
  top: Position.Top,
  right: Position.Right,
  bottom: Position.Bottom,
  left: Position.Left,
};

/** The links' own connection points: drawn as nothing, only there for the lines to end at. */
export function LinkHandles({ id, ports }: { id: string; ports?: LinkPort[] }) {
  const update = useUpdateNodeInternals();
  const key = (ports ?? []).map((p) => `${p.id}${p.side}${p.at}`).join();
  useEffect(() => update(id), [id, key, update]);
  return (ports ?? []).map((p) => (
    <Handle
      key={p.id}
      id={p.id}
      type={p.type}
      position={SIDE[p.side]}
      isConnectable={false}
      className="!h-1 !w-1 !min-w-0 !border-0 !bg-transparent"
      style={
        p.side === "top" || p.side === "bottom"
          ? { left: `${p.at * 100}%` }
          : { top: `${p.at * 100}%` }
      }
    />
  ));
}

function BlockNodeView({ id, data, selected }: NodeProps<BlockNodeType>) {
  const { block: b, result: r, showMpn, ambient } = data;
  if (data.data) {
    const d = data.data.row;
    const role = text(b.params.data_role, "none");
    const mpn = showMpn && text(b.params.mpn).trim();
    return (
      <div
        className={clsx(
          data.data.container
            ? "relative h-full w-full rounded-lg border bg-violet-50/40 text-[11px] shadow-sm"
            : "w-56 rounded-lg border bg-white text-[11px] shadow-sm",
          selected
            ? "border-blue-600 ring-2 ring-blue-300"
            : d?.severity === "error"
              ? "border-2 border-red-600"
              : d?.severity === "warn"
                ? "border-2 border-amber-500"
                : "border-sky-400",
        )}
      >
        <div
          className={clsx(
            "flex items-center justify-between gap-2 rounded-t-lg px-2",
            ROLE_STYLE[role],
          )}
          style={{ height: HEADER }}
        >
          <span className="truncate font-semibold text-slate-900">{b.name}</span>
          <span className="max-w-[60%] truncate text-[10px] text-slate-700 uppercase">
            {role === "none" ? "relay" : role}
            {mpn ? ` · ${mpn}` : ""}
          </span>
        </div>
        {/* power handles stay (hidden by index.css) so the faded wires keep their ends */}
        {Array.from({ length: nIn(b) }, (_, i) => (
          <Handle
            key={`in-${i}`}
            type="target"
            position={Position.Left}
            id={`in-${i}`}
            style={{ top: HEADER / 2 }}
          />
        ))}
        {Array.from({ length: nOut(b) }, (_, i) => (
          <Handle
            key={`out-${i}`}
            type="source"
            position={Position.Right}
            id={`out-${i}`}
            style={{ top: HEADER / 2 }}
          />
        ))}
        <Handle
          type="target"
          position={Position.Top}
          id="sig-in"
          title="Receives data: drop a data link here"
          className="!h-2.5 !w-2.5 !rotate-45 !rounded-none !border-sky-600 !bg-sky-100"
        />
        <Handle
          type="source"
          position={Position.Bottom}
          id="sig-out"
          title="Sends data: drag to the block that receives it"
          className="!h-2.5 !w-2.5 !rotate-45 !rounded-none !border-sky-600 !bg-sky-100"
        />
        <LinkHandles id={id} ports={data.ports} />
        <DataBody b={b} row={d} margin={data.data.margin} container={data.data.container} />
        {data.data.lanes?.map((lane) => {
          const a = d?.areas.find((x) => x.name === lane.name);
          return (
            <div
              key={lane.name}
              className="pointer-events-none absolute left-3.5 text-[10px] font-semibold tracking-wide text-violet-800 uppercase"
              style={{ top: lane.y - 15 }}
            >
              {lane.name}
              {a && (
                <span className="ml-2 font-normal tracking-normal text-slate-500 normal-case">
                  {a.links} links · {bitRate(a.rate_in)} in · {bitRate(a.rate_out)} out
                  {a.lut ? ` · ${a.lut.toLocaleString()} LUT` : ""}
                </span>
              )}
            </div>
          );
        })}
      </div>
    );
  }
  const rows = Math.max(nIn(b), nOut(b), 1);
  const tag = (showMpn && text(b.params.mpn).trim()) || b.kind.toUpperCase();
  const ratio = heatRatio(b, r, ambient);
  const state = r?.state ?? text(b.params.state, "on");
  return (
    <div
      className={clsx(
        "w-56 rounded-lg border text-[11px] shadow-sm",
        KIND_STYLE[b.kind].body,
        selected
          ? "border-blue-600 ring-2 ring-blue-300"
          : r?.severity === "error"
            ? "border-red-600 border-2"
            : r?.severity === "warn"
              ? "border-amber-500 border-2"
              : "border-slate-400",
        state === "off" && "opacity-40",
        state === "idle" && "opacity-75",
      )}
    >
      <div
        className={clsx(
          "flex items-center justify-between gap-2 rounded-t-lg px-2",
          KIND_STYLE[b.kind].head,
        )}
        style={{ height: HEADER }}
      >
        <span className="truncate font-semibold text-slate-900">{b.name}</span>
        <span className="max-w-[55%] truncate text-[10px] text-slate-700" title={tag}>
          {tag}
        </span>
      </div>
      <div className="relative" style={{ height: rows * ROW }}>
        {Array.from({ length: nIn(b) }, (_, i) => {
          const v = r?.inputs[i]?.v;
          return (
            <div
              key={`in-${i}`}
              className="absolute left-0 flex items-center"
              style={{ top: i * ROW, height: ROW }}
            >
              <Handle
                type="target"
                position={Position.Left}
                id={`in-${i}`}
                className="!h-2.5 !w-2.5 !border-slate-600 !bg-white"
                style={{ top: ROW / 2 }}
              />
              <span className="pl-3 text-slate-800">
                {inLabel(b, i)}
                {v !== null && v !== undefined && (
                  <span className="text-slate-500"> {num(v)} V</span>
                )}
              </span>
            </div>
          );
        })}
        {Array.from({ length: nOut(b) }, (_, i) => {
          const v = r?.outputs[i]?.v;
          return (
            <div
              key={`out-${i}`}
              className="absolute right-0 flex items-center justify-end"
              style={{ top: i * ROW, height: ROW }}
            >
              <span className="pr-3 text-right text-slate-800">
                {outLabel(b, i)}
                {v !== null && v !== undefined && (
                  <span className="text-slate-500"> {num(v)} V</span>
                )}
              </span>
              <Handle
                type="source"
                position={Position.Right}
                id={`out-${i}`}
                className="!h-2.5 !w-2.5 !border-slate-600 !bg-white"
                style={{ top: ROW / 2 }}
              />
            </div>
          );
        })}
      </div>
      {/* signal links (clock, reference, enable...): provide at the bottom, receive at the top */}
      <Handle
        type="target"
        position={Position.Top}
        id="sig-in"
        title="Needs a signal from: drop a signal link here"
        className="!h-2 !w-2 !rotate-45 !rounded-none !border-violet-600 !bg-violet-100"
      />
      <Handle
        type="source"
        position={Position.Bottom}
        id="sig-out"
        title="Provides a signal (clock, reference, enable...): drag to the block that needs it"
        className="!h-2 !w-2 !rotate-45 !rounded-none !border-violet-600 !bg-violet-100"
      />
      <LinkHandles id={id} ports={data.ports} />
      <div className="space-y-0.5 border-t border-slate-200 px-2 py-1 text-slate-700">
        {r ? (
          b.kind === "source" ? (
            <div>Delivers {num(r.pout)} W</div>
          ) : (
            <>
              <div>
                Heat {num(r.pdiss)} W
                {b.kind !== "load" &&
                  (r.pout < 0 ? <> · Sinks {num(-r.pout)} W</> : <> · Pass {num(r.pout)} W</>)}
              </div>
              <div className="text-slate-500">
                {r.eff !== null && b.kind !== "load" && <>η {(r.eff * 100).toFixed(1)} % · </>}
                {r.tj !== null && <>Tj {r.tj.toFixed(1)} °C</>}
              </div>
            </>
          )
        ) : (
          <div className="text-slate-400">–</div>
        )}
        {ratio !== null && (
          <div className="h-1 rounded bg-slate-200">
            <div
              className={clsx(
                "h-1 rounded",
                ratio < 0.5 ? "bg-emerald-500" : ratio < 0.8 ? "bg-amber-500" : "bg-red-600",
              )}
              style={{ width: `${Math.max(ratio * 100, 2)}%` }}
            />
          </div>
        )}
      </div>
    </div>
  );
}

export const BlockNode = memo(BlockNodeView);
