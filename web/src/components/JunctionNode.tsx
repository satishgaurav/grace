import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { memo } from "react";

/** ``inputs``: y of each branch wire on the bar, from its top; ``height``: the bar's length. */
export type JunctionNodeType = Node<
  { title: string; caption: string; inputs: number[]; height: number },
  "junction"
>;

/** Where a redundancy group's parallel branch outputs join (see groupBuses): a bus bar just outside the
 * group, a straight wire in from each branch and one wire out per input it feeds. Placed automatically, not
 * a block of its own. */
export const JunctionNode = memo(function JunctionNode({ data }: NodeProps<JunctionNodeType>) {
  return (
    <div className="relative w-2.5" style={{ height: data.height }} title={data.title}>
      <div className="absolute inset-0 rounded-full bg-blue-500 shadow-sm ring-2 ring-blue-200" />
      <span className="absolute -top-4 left-1/2 -translate-x-1/2 rounded bg-blue-600 px-1 text-[9px] leading-tight font-semibold whitespace-nowrap text-white">
        {data.caption}
      </span>
      {data.inputs.map((y, k) => (
        <Handle
          key={k}
          type="target"
          position={Position.Left}
          id={`in-${k}`}
          isConnectable={false}
          style={{ top: y }}
          className="!h-1 !w-1 !min-w-0 !border-0 !bg-transparent"
        />
      ))}
      <Handle
        type="source"
        position={Position.Right}
        id="out"
        isConnectable={false}
        className="!h-1 !w-1 !min-w-0 !border-0 !bg-transparent"
      />
    </div>
  );
});
