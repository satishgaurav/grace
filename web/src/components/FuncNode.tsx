import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import clsx from "clsx";
import { memo } from "react";
import { FN_W } from "../fnLayout";
import { bitRate, byteRate, num } from "../format";
import type { LinkPort } from "../linkPorts";
import type { DataBlockResult } from "../types";
import { LinkHandles } from "./BlockNode";

export type FuncNodeData = {
  name: string;
  kind: string;
  stage: Record<string, unknown>;
  row?: DataBlockResult["stages"][number];
  margin: number;
  ports?: LinkPort[];
};
export type FuncNodeType = Node<FuncNodeData, "func">;

const KIND: Record<string, string> = {
  pass: "passes",
  discard: "drops",
  reduce: "reduces",
  add: "adds",
  control: "control IP",
};

/** A function inside a processor on the Data view: what it does, what goes in and out, its instances. */
function FuncNodeView({ id, data, selected }: NodeProps<FuncNodeType>) {
  const r = data.row;
  const s = data.stage;
  const what =
    data.kind === "reduce"
      ? `÷${num(Number(s.ratio ?? 1))}`
      : data.kind === "pass" || data.kind === "control"
        ? ""
        : `${data.kind === "discard" ? "−" : "+"}${num(Number(s.pct ?? 0) * 100)} %`;
  const u = r?.util ?? null;
  return (
    <div
      className={clsx(
        "rounded-md border bg-white px-2 py-1 text-[11px] shadow-sm",
        selected
          ? "border-blue-600 ring-2 ring-blue-300"
          : u !== null && u > 1
            ? "border-2 border-red-600"
            : u !== null && u > data.margin
              ? "border-2 border-amber-500"
              : data.kind === "control"
                ? "border-dashed border-emerald-500"
                : "border-violet-400",
      )}
      style={{ width: FN_W }}
    >
      <div className="flex items-center justify-between gap-1">
        <span className="truncate font-semibold text-slate-900">{data.name}</span>
        <span className="shrink-0 text-[10px] text-violet-700">
          {KIND[data.kind] ?? data.kind} {what}
        </span>
      </div>
      <div className="flex justify-between gap-1 text-slate-600 tabular-nums">
        <span>
          {!r
            ? "–"
            : data.kind === "control" // its links' own traffic: received / sent
              ? `↓ ${bitRate(r.rate_in)} ↑ ${bitRate(r.rate_out)}`
              : `${byteRate(r.rate_in / 8)} → ${byteRate(r.rate_out / 8)}`}
        </span>
        {r && r.cores > 0 && (
          <span className="text-slate-500">
            ×{r.cores}
            {r.fitted && r.needed > r.fitted ? ` (needs ${r.needed})` : ""}
          </span>
        )}
      </div>
      {r && (r.lut > 0 || r.dsp > 0) && (
        <div className="text-[10px] text-slate-500 tabular-nums">
          {r.lut.toLocaleString()} LUT · {r.ff.toLocaleString()} FF{r.dsp ? ` · ${r.dsp} DSP` : ""}
        </div>
      )}
      {u !== null && (
        <div className="mt-0.5 h-1 rounded bg-slate-200">
          <div
            className={clsx(
              "h-1 rounded",
              u > 1 ? "bg-red-600" : u > data.margin ? "bg-amber-500" : "bg-violet-500",
            )}
            style={{ width: `${Math.min(Math.max(u * 100, 2), 100)}%` }}
          />
        </div>
      )}
      {/* draw a route or link from the right square to another function's or block's left square */}
      <Handle
        type="target"
        position={Position.Left}
        id="fn-in"
        title="Data in: drop a route or link here"
        className="!h-2 !w-2 !rounded-none !border-violet-600 !bg-violet-100"
      />
      <Handle
        type="source"
        position={Position.Right}
        id="fn-out"
        title="Data out: drag to the next function, or to a block outside"
        className="!h-2 !w-2 !rounded-none !border-violet-600 !bg-violet-100"
      />
      <LinkHandles id={id} ports={data.ports} />
    </div>
  );
}

export const FuncNode = memo(FuncNodeView);
