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
  LayoutDashboard,
  Spline,
} from "lucide-react";
import type { ReactNode } from "react";
import { dataPlaceOf } from "../dataPlaces";
import { arrange, type Arrange, type Size } from "../project";
import type { Project } from "../types";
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
export function ArrangeBar({
  sizes,
  dataIds,
}: {
  sizes: Record<string, Size | undefined>;
  dataIds: string[]; // the blocks drawn on the Data view
}) {
  const selected = useStore((s) => s.selected);
  const blocks = useStore((s) => s.project.blocks.length);
  const edit = useStore((s) => s.edit);
  // the Data view has its own places (params.data_pos): arrange those, over the blocks drawn there
  const onData = useView((s) => s.wires === "data");
  const all = onData ? dataIds : useStore.getState().project.blocks.map((b) => b.id);
  const total = onData ? all.length : blocks;
  const picked = selected.filter((id) => all.includes(id));
  const ids = picked.length ? picked : all;
  const scope = picked.length ? `${picked.length} selected` : `all ${total} blocks`;
  const shown = useView((s) => s.shown.arrange);
  if (total < 2 || !shown) return null;
  /** Align / distribute where the blocks are drawn: on the Data view, their places there. */
  const run = (p: Project, op: Arrange): Project => {
    if (!onData) return arrange(p, ids, op, sizes);
    const there = {
      ...p,
      blocks: p.blocks.map((b) => ({ ...b, ...(dataPlaceOf(b.id) ?? {}) })),
    };
    const moved = new Map(arrange(there, ids, op, sizes).blocks.map((b) => [b.id, b]));
    return {
      ...p,
      blocks: p.blocks.map((b) =>
        ids.includes(b.id)
          ? {
              ...b,
              params: {
                ...b.params,
                data_pos: { x: Math.round(moved.get(b.id)!.x), y: Math.round(moved.get(b.id)!.y) },
              },
            }
          : b,
      ),
    };
  };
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
                  edit((p) => run(p, op));
                  useNotice.getState().show(`${label}: ${scope} (Cmd/Ctrl+Z to undo)`);
                }}
              >
                {icon}
              </button>
            </span>
          );
        })}
        <span className="mx-0.5 h-4 w-px bg-slate-200" />
        {onData && (
          <button
            className="flex items-center gap-1 rounded px-1 py-1 text-[11px] text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            title={`Lay out the data path - ${scope}: back to the automatic layout, a column per step along the data links, peripherals on control lines under the block that drives them (the power diagram doesn't change)`}
            aria-label="Lay out the data path"
            onClick={() => {
              edit((p) => ({
                ...p,
                blocks: p.blocks.map((b) => {
                  if (!ids.includes(b.id) || !("data_pos" in b.params)) return b;
                  const { data_pos: _gone, ...params } = b.params;
                  return { ...b, params };
                }),
              }));
              useNotice.getState().show(`Laid out ${scope} (Cmd/Ctrl+Z to undo)`);
            }}
          >
            <LayoutDashboard size={14} /> Lay out
          </button>
        )}
        {!onData && (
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
        )}
      </div>
    </Panel>
  );
}
