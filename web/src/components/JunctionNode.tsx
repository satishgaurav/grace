import { Handle, Position, useReactFlow, type Node, type NodeProps } from "@xyflow/react";
import { memo, type PointerEvent } from "react";
import { minBarHeight } from "../project";

/** ``count`` branch wires come in, spread along the bar; ``onResize(height, shift, done)``: the bar dragged to
 * ``height`` with its top moved down by ``shift`` (``done`` when the drag ends). */
export type JunctionNodeType = Node<
  {
    title: string;
    caption: string;
    count: number;
    height: number;
    onResize: (height: number, shift: number, done: boolean) => void;
  },
  "junction"
>;

/** y of branch wire ``k`` of ``count`` on a bar ``height`` long (8 px in from each end). */
const barInput = (k: number, count: number, height: number) =>
  count > 1 ? 8 + (k * (height - 16)) / (count - 1) : height / 2;

/** Where a redundancy group's parallel branch outputs join (see groupBuses): a bus bar just outside the
 * group, a wire in from each branch and one wire out per input it feeds. Placed automatically, not a block of
 * its own; it can be dragged, and its ends dragged to make it longer or shorter. */
export const JunctionNode = memo(function JunctionNode({ data }: NodeProps<JunctionNodeType>) {
  const { getZoom } = useReactFlow();
  const resize = (end: "top" | "bottom") => (e: PointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const y0 = e.clientY;
    const h0 = data.height;
    const min = minBarHeight(data.count);
    const at = (ev: globalThis.PointerEvent) => {
      const dy = (ev.clientY - y0) / getZoom();
      const h = Math.round(Math.max(min, end === "bottom" ? h0 + dy : h0 - dy));
      return [h, end === "top" ? h0 - h : 0] as const;
    };
    const move = (ev: globalThis.PointerEvent) => data.onResize(...at(ev), false);
    const up = (ev: globalThis.PointerEvent) => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      data.onResize(...at(ev), true);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
  };
  const grip = (end: "top" | "bottom") => (
    <div
      className={`nodrag nopan absolute left-1/2 h-3 w-5 -translate-x-1/2 cursor-ns-resize ${end === "top" ? "-top-1.5" : "-bottom-1.5"}`}
      title={`Drag to make the bar ${end === "top" ? "longer or shorter at the top" : "longer or shorter"}`}
      onPointerDown={resize(end)}
    >
      <div className="mx-auto mt-1 h-1 w-3 rounded-full bg-white opacity-0 ring-1 ring-blue-500 transition group-hover:opacity-100" />
    </div>
  );
  return (
    // the redundancy group's blue: it belongs to the group, where its branches meet
    <div
      className="group relative w-2.5 cursor-grab"
      style={{ height: data.height }}
      title={`${data.title} - drag to move, drag an end to resize, drag from its dot to wire an input, double-click to put it back`}
    >
      <div className="absolute inset-0 rounded-full bg-blue-500 shadow-sm ring-2 ring-blue-200" />
      <span className="absolute -top-5 left-1/2 -translate-x-1/2 rounded bg-blue-600 px-1.5 py-px text-[10px] leading-tight font-semibold whitespace-nowrap text-white">
        {data.caption}
      </span>
      {grip("top")}
      {grip("bottom")}
      {Array.from({ length: data.count }, (_, k) => (
        <Handle
          key={k}
          type="target"
          position={Position.Left}
          id={`in-${k}`}
          isConnectable={false}
          style={{ top: barInput(k, data.count, data.height) }}
          className="!h-1 !w-1 !min-w-0 !border-0 !bg-transparent"
        />
      ))}
      <Handle
        type="source"
        position={Position.Right}
        id="out"
        // drag from here to an input to feed it from every branch (see connectBus)
        title="Drag to an input to feed it from this bus"
        className="!h-2.5 !w-2.5 !border-2 !border-white !bg-blue-600"
      />
    </div>
  );
});
