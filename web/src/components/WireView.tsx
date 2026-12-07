import { Panel } from "@xyflow/react";
import { Activity, Layers, Zap } from "lucide-react";
import type { ReactNode } from "react";
import { useView, type WireMode } from "../store";
import { Tip, TipProvider } from "./Tip";

const MODES: { mode: WireMode; icon: ReactNode; label: string; detail: string }[] = [
  {
    mode: "both",
    icon: <Layers size={13} />,
    label: "Both",
    detail: "Power wires and signal links",
  },
  {
    mode: "power",
    icon: <Zap size={13} />,
    label: "Power",
    detail: "Power wires only - signal links fade and can't be started",
  },
  {
    mode: "signal",
    icon: <Activity size={13} />,
    label: "Signal",
    detail: "Signal links only - power wires fade and can't be started",
  },
];

/** Canvas switch: show power wires, signal links or both; the other kind fades and can't be edited. */
export function WireView() {
  const wires = useView((s) => s.wires);
  const setWires = useView((s) => s.setWires);
  return (
    <Panel position="top-left" className="!m-2">
      <TipProvider>
        <div
          role="radiogroup"
          aria-label="Wires shown"
          className="flex items-center gap-0.5 rounded-md border border-slate-200 bg-white/95 p-0.5 text-[11px] shadow-sm"
        >
          {MODES.map(({ mode, icon, label, detail }) => (
            <Tip key={mode} name={`${label} wires`} detail={detail}>
              <button
                role="radio"
                aria-checked={wires === mode}
                onClick={() => setWires(mode)}
                className={
                  wires === mode
                    ? `flex items-center gap-1 rounded px-1.5 py-0.5 font-medium ${mode === "signal" ? "bg-violet-100 text-violet-800" : "bg-slate-200 text-slate-800"}`
                    : "flex items-center gap-1 rounded px-1.5 py-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                }
              >
                {icon}
                <span className="max-[899px]:hidden">{label}</span>
              </button>
            </Tip>
          ))}
        </div>
      </TipProvider>
    </Panel>
  );
}
