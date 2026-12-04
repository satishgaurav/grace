import { Panel } from "@xyflow/react";
import {
  AlignCenterHorizontal,
  AlignCenterVertical,
  AlignEndHorizontal,
  AlignEndVertical,
  AlignHorizontalDistributeCenter,
  AlignStartHorizontal,
  AlignStartVertical,
  AlignVerticalDistributeCenter,
  Spline,
} from "lucide-react";
import type { ReactNode } from "react";
import { arrange, type Arrange, type Size } from "../project";
import { useNotice, useStore, useView } from "../store";
import { untangle } from "../untangle";

const ACTIONS: { op: Arrange; icon: ReactNode; label: string; min: number }[] = [
  { op: "left", icon: <AlignStartVertical size={14} />, label: "Align left edges", min: 2 },
  {
    op: "hcenter",
    icon: <AlignCenterVertical size={14} />,
    label: "Align centres (vertical line)",
    min: 2,
  },
  { op: "right", icon: <AlignEndVertical size={14} />, label: "Align right edges", min: 2 },
  { op: "top", icon: <AlignStartHorizontal size={14} />, label: "Align top edges", min: 2 },
  {
    op: "vmiddle",
    icon: <AlignCenterHorizontal size={14} />,
    label: "Align middles (horizontal line)",
    min: 2,
  },
  { op: "bottom", icon: <AlignEndHorizontal size={14} />, label: "Align bottom edges", min: 2 },
  {
    op: "hspace",
    icon: <AlignHorizontalDistributeCenter size={14} />,
    label: "Distribute horizontally (equal gaps)",
    min: 3,
  },
  {
    op: "vspace",
    icon: <AlignVerticalDistributeCenter size={14} />,
    label: "Distribute vertically (equal gaps)",
    min: 3,
  },
];

/** Align / distribute the selected blocks - or every block when nothing is selected. */
export function ArrangeBar({ sizes }: { sizes: Record<string, Size | undefined> }) {
  const selected = useStore((s) => s.selected);
  const total = useStore((s) => s.project.blocks.length);
  const edit = useStore((s) => s.edit);
  const ids = selected.length ? selected : useStore.getState().project.blocks.map((b) => b.id);
  const scope = selected.length ? `${selected.length} selected` : `all ${total} blocks`;
  const shown = useView((s) => s.shown.arrange);
  if (total < 2 || !shown) return null;
  return (
    <Panel position="top-center">
      <div
        className="flex items-center gap-0.5 rounded-md border border-slate-200 bg-white/95 px-1 py-0.5 shadow-sm"
        role="toolbar"
        aria-label="Arrange blocks"
      >
        <span
          className="px-1 text-[11px] whitespace-nowrap text-slate-500 max-[899px]:hidden"
          title="Applies to the selected blocks, or to every block when nothing is selected"
        >
          Arrange {scope}
        </span>
        {ACTIONS.map(({ op, icon, label, min }, i) => {
          const usable = ids.length >= min;
          return (
            <span key={op} className="flex items-center">
              {(i === 3 || i === 6) && <span className="mx-0.5 h-4 w-px bg-slate-200" />}
              <button
                className="rounded p-1 text-slate-600 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-30"
                title={`${label} - ${scope}${usable ? "" : ` (needs ${min} or more)`}`}
                aria-label={label}
                disabled={!usable}
                onClick={() => {
                  edit((p) => arrange(p, ids, op, sizes));
                  useNotice.getState().show(`${label}: ${scope} (Cmd/Ctrl+Z to undo)`);
                }}
              >
                {icon}
              </button>
            </span>
          );
        })}
        <span className="mx-0.5 h-4 w-px bg-slate-200" />
        <button
          className="flex items-center gap-1 rounded px-1 py-1 text-[11px] text-slate-600 hover:bg-slate-100 hover:text-slate-900"
          title={`Untangle wires - ${scope}: reorder rails on blocks and blocks within each column so wires cross less`}
          aria-label="Untangle wires"
          onClick={() => {
            const { project } = useStore.getState();
            const r = untangle(project, ids, sizes);
            if (r.after >= r.before) {
              useNotice
                .getState()
                .show(
                  r.before
                    ? `No better order found (${r.before} crossings) - try selecting more blocks`
                    : "No wires cross",
                );
              return;
            }
            edit(() => r.project);
            useNotice
              .getState()
              .show(`Untangled: ${r.before} → ${r.after} crossings (Cmd/Ctrl+Z to undo)`);
          }}
        >
          <Spline size={14} /> Untangle
        </button>
      </div>
    </Panel>
  );
}
