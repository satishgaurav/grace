import { useQueryClient } from "@tanstack/react-query";
import { useReactFlow } from "@xyflow/react";
import { ChevronRight, Search, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api";
import { text } from "../format";
import { useCompact } from "../hooks";
import { blockFromTemplate } from "../project";
import { usePanels, useStore } from "../store";
import type { PartTemplate, Schema } from "../types";
import { PALETTE_MIME } from "./Canvas";

const SCOPE_TITLE = {
  project: "Project library",
  global: "Global library",
  builtin: "Built-in",
} as const;

export function Palette({ library, schema }: { library?: PartTemplate[]; schema?: Schema }) {
  const [filter, setFilter] = useState("");
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const projectId = useStore((s) => s.project.id);
  const qc = useQueryClient();
  const { screenToFlowPosition } = useReactFlow();
  const compact = useCompact(); // the palette is a drawer there: a tap adds the part and closes it

  const groups = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const out = new Map<string, PartTemplate[]>();
    for (const t of library ?? []) {
      const hay = `${t.label} ${t.category} ${text(t.params.mpn)}`.toLowerCase();
      if (f && !hay.includes(f)) continue;
      const key = `${SCOPE_TITLE[t.scope]}|${t.category}`;
      out.set(key, [...(out.get(key) ?? []), t]);
    }
    const order = { "Project library": 0, "Global library": 1, "Built-in": 2 } as Record<
      string,
      number
    >;
    return [...out.entries()].sort(([a], [b]) => order[a.split("|")[0]] - order[b.split("|")[0]]);
  }, [library, filter]);

  const add = (t: PartTemplate) => {
    if (!schema) return;
    const pane = document.querySelector(".react-flow")?.getBoundingClientRect();
    const pos = screenToFlowPosition({
      x: (pane?.left ?? 0) + (pane?.width ?? 800) / 2,
      y: (pane?.top ?? 0) + (pane?.height ?? 600) / 2,
    });
    const b = blockFromTemplate(useStore.getState().project, schema, t, pos.x, pos.y);
    edit((p) => ({ ...p, blocks: [...p.blocks, b] }));
    select([b.id]);
  };

  const remove = async (t: PartTemplate) => {
    if (
      !confirm(
        `Delete "${t.label}" from the ${t.scope} library? Blocks already placed are not affected.`,
      )
    )
      return;
    await api.deletePart(t.key, t.scope === "project" ? projectId : undefined);
    await qc.invalidateQueries({ queryKey: ["library"] });
  };

  return (
    <div className="flex h-full flex-col text-xs">
      <div className="flex items-center gap-1 border-b border-slate-200 px-2 py-1.5">
        <Search size={13} className="text-slate-400" />
        <input
          className="w-full bg-transparent outline-none"
          placeholder="Filter parts"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>
      <div className="flex-1 overflow-y-auto py-1">
        {groups.map(([key, parts]) => {
          const [scope, category] = key.split("|");
          return (
            <div key={key}>
              <button
                className="flex w-full items-center gap-1 px-2 py-1 text-left font-medium text-slate-700 hover:bg-slate-100"
                onClick={() => setClosed((c) => ({ ...c, [key]: !c[key] }))}
              >
                <ChevronRight size={12} className={closed[key] ? "" : "rotate-90"} />
                <span className="truncate">{category}</span>
                {scope !== "Built-in" && (
                  <span className="ml-auto rounded bg-blue-50 px-1 text-[10px] text-blue-700">
                    {scope.split(" ")[0]}
                  </span>
                )}
              </button>
              {!closed[key] &&
                parts.map((t) => (
                  <div
                    key={t.key}
                    draggable
                    onDragStart={(e) => e.dataTransfer.setData(PALETTE_MIME, t.key)}
                    onDoubleClick={() => !compact && add(t)}
                    onClick={() => {
                      if (!compact) return;
                      add(t);
                      usePanels.getState().closeDrawer();
                    }}
                    title={`${t.kind}${t.params.mpn ? ` - ${text(t.params.mpn)}` : ""}. ${compact ? "Tap to add it." : "Drag onto the canvas or double-click."}`}
                    className="group flex cursor-grab items-center gap-1 py-0.5 pr-1 pl-6 text-slate-700 hover:bg-blue-50"
                  >
                    <span className="truncate">{t.label}</span>
                    {t.scope !== "builtin" && (
                      <button
                        className="ml-auto hidden rounded p-0.5 text-slate-400 group-hover:block hover:text-red-600"
                        title="Delete from library"
                        onClick={() => void remove(t)}
                      >
                        <Trash2 size={11} />
                      </button>
                    )}
                  </div>
                ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
