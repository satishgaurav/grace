import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import clsx from "clsx";
import { memo } from "react";
import { num, text } from "../format";
import { BLOCK_HEADER, BLOCK_ROW, inLabel, nIn, nOut, outLabel } from "../project";
import type { Block, BlockResult } from "../types";

export type BlockNodeData = {
  block: Block;
  result?: BlockResult;
  showMpn: boolean;
  ambient: number;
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

function BlockNodeView({ data, selected }: NodeProps<BlockNodeType>) {
  const { block: b, result: r, showMpn, ambient } = data;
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
