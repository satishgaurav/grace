import { Panel } from "@xyflow/react";
import { Activity, Database, LayoutGrid, Layers, Sheet, Zap } from "lucide-react";
import type { ReactNode } from "react";
import { useCalcSheet, useStore, useView, type WireMode } from "../store";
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
  {
    mode: "data",
    icon: <Database size={13} />,
    label: "Data",
    detail:
      "The data path only: data blocks show their rates, RAM, bandwidth and storage use; everything else fades. Draw data links bottom ◆ to top ◆.",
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
                    ? `flex items-center gap-1 rounded px-1.5 py-0.5 font-medium ${mode === "signal" ? "bg-violet-100 text-violet-800" : mode === "data" ? "bg-sky-100 text-sky-800" : "bg-slate-200 text-slate-800"}`
                    : "flex items-center gap-1 rounded px-1.5 py-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                }
              >
                {icon}
                <span className="max-[899px]:hidden">{label}</span>
              </button>
            </Tip>
          ))}
          {wires === "data" && (
            <Tip
              name="Lay out the data path"
              detail="Put every block back in its automatic place on the Data view, left to right as the data flows (the power diagram doesn't change)"
            >
              <button
                onClick={() =>
                  useStore.getState().edit((p) => ({
                    ...p,
                    blocks: p.blocks.map((b) => {
                      if (!("data_pos" in b.params)) return b;
                      const { data_pos: _gone, ...params } = b.params;
                      return { ...b, params };
                    }),
                  }))
                }
                className="ml-1 flex items-center gap-1 rounded border-l border-slate-200 px-1.5 py-0.5 text-sky-800 hover:bg-sky-50"
              >
                <LayoutGrid size={13} />
                <span className="sr-only">Lay out the data path</span>
              </button>
            </Tip>
          )}
          {wires === "data" && (
            <Tip name="Calculation sheet" detail="Every data-rate step, workbook style">
              <button
                onClick={() => useCalcSheet.getState().show()}
                className="ml-1 flex items-center gap-1 rounded border-l border-slate-200 px-1.5 py-0.5 text-sky-800 hover:bg-sky-50"
              >
                <Sheet size={13} />
                <span className="sr-only">Calculation sheet</span>
              </button>
            </Tip>
          )}
        </div>
      </TipProvider>
    </Panel>
  );
}
