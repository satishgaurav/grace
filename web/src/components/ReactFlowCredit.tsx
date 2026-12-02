import { Panel } from "@xyflow/react";
import { Workflow } from "lucide-react";

/** Our own take on React Flow's attribution: a vertical pill at the canvas's bottom-right, linking to its site. */
export function ReactFlowCredit() {
  return (
    <Panel position="bottom-right" className="!m-2">
      <a
        href="https://reactflow.dev"
        target="_blank"
        rel="noreferrer"
        title="Canvas built with React Flow (reactflow.dev)"
        className="flex items-center gap-1 rounded-full bg-[#ff0072] [padding:8px_5px_9px] text-[10px] leading-none font-semibold tracking-wide text-[#fff] shadow-sm shadow-[#ff0072]/30 transition hover:bg-[#e00064] hover:shadow-md [writing-mode:vertical-rl]"
      >
        <Workflow size={10} strokeWidth={2.5} className="shrink-0 rotate-90" />
        React Flow
      </a>
    </Panel>
  );
}
