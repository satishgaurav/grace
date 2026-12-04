import { Panel } from "@xyflow/react";
import { Workflow } from "lucide-react";

/** Our own take on React Flow's attribution: a vertical pill at the canvas's bottom-right, linking to its site.
 * It scales with the screen (the same breakpoints as the layout, see hooks.ts): small on phones, a touch larger
 * on big monitors. */
export function ReactFlowCredit() {
  return (
    <Panel position="bottom-right" className="!m-1.5 min-[900px]:!m-2">
      <a
        href="https://reactflow.dev"
        target="_blank"
        rel="noreferrer"
        title="Canvas built with React Flow (reactflow.dev)"
        className="flex items-center gap-0.5 rounded-full bg-[#ff0072] [padding:6px_3px_7px] text-[8px] leading-none font-semibold tracking-wide text-[#fff] shadow-sm shadow-[#ff0072]/30 transition hover:bg-[#e00064] hover:shadow-md [writing-mode:vertical-rl] min-[900px]:gap-1 min-[900px]:[padding:7px_4px_8px] min-[900px]:text-[9px] min-[1280px]:[padding:8px_5px_9px] min-[1280px]:text-[10px] min-[1920px]:[padding:9px_6px_10px] min-[1920px]:text-[11px]"
      >
        <Workflow
          strokeWidth={2.5}
          className="size-2 shrink-0 rotate-90 min-[900px]:size-[9px] min-[1280px]:size-2.5 min-[1920px]:size-[11px]"
        />
        React Flow
      </a>
    </Panel>
  );
}
