import clsx from "clsx";
import { ChevronRight, CircuitBoard, GitBranch, Network, Table2 } from "lucide-react";
import { useState } from "react";
import { useStore, useView, type Tab } from "../store";
import {
  activeModel,
  ancestors,
  currentItem,
  itemsOf,
  modelLabel,
  modelsOf,
  newModel,
  nextRev,
  rootItem,
  switchModel,
} from "../system";

const TABS: { tab: Tab; label: string; icon: React.ReactNode; tip: string }[] = [
  {
    tab: "diagram",
    label: "Diagram",
    icon: <Network size={13} />,
    tip: "What it is made of, and the power, data, mechanical and thermal lines between them",
  },
  {
    tab: "board",
    label: "Board",
    icon: <CircuitBoard size={13} />,
    tip: "Its electronics: power tree, reliability, FMECA and data rates",
  },
  {
    tab: "table",
    label: "Table",
    icon: <Table2 size={13} />,
    tip: "Its product tree with every item's mass, power, reliability and temperature",
  },
];

/** Where you are in the satellite (click a step to go back up), what is shown of it, and which development
 * model the project shows. */
export function NavBar() {
  const project = useStore((s) => s.project);
  const nav = useView((s) => s.nav);
  const go = useView((s) => s.go);
  const items = itemsOf(project);
  const here = currentItem(project, nav.item);
  const path = ancestors(items, here);
  const top = rootItem(items);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-200 bg-slate-50 px-3 py-1 text-xs">
      <nav aria-label="Where you are" className="flex min-w-0 items-center gap-0.5">
        {(top === null || !items.length) && (
          <button
            className={clsx(
              "rounded px-1.5 py-0.5 hover:bg-slate-200",
              here === null && "font-semibold text-slate-900",
            )}
            onClick={() => go(null, nav.tab === "board" && items.length ? "diagram" : nav.tab)}
          >
            Project
          </button>
        )}
        {path.map((i, n) => (
          <span key={i.id} className="flex min-w-0 items-center gap-0.5">
            {(n > 0 || top === null) && <ChevronRight size={12} className="text-slate-400" />}
            <button
              className={clsx(
                "max-w-48 truncate rounded px-1.5 py-0.5 hover:bg-slate-200",
                i.id === here ? "font-semibold text-slate-900" : "text-slate-600",
              )}
              // going up from a board shows what the item is made of
              onClick={() => go(i.id, nav.tab === "board" ? "diagram" : nav.tab)}
            >
              {i.name}
            </button>
          </span>
        ))}
      </nav>
      <div className="flex rounded border border-slate-300 bg-white p-0.5" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.tab}
            role="tab"
            aria-selected={nav.tab === t.tab}
            title={t.tip}
            onClick={() => go(here, t.tab)}
            className={clsx(
              "flex items-center gap-1 rounded px-2 py-0.5",
              nav.tab === t.tab ? "bg-slate-800 text-white" : "text-slate-600 hover:bg-slate-100",
            )}
          >
            {t.icon}
            {t.label}
          </button>
        ))}
      </div>
      {items.length > 0 && <ModelControls />}
    </div>
  );
}

/** Which development model the project shows, and starting the next one. */
function ModelControls() {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const models = modelsOf(project);
  const active = activeModel(project);
  const [level, setLevel] = useState(models.length ? "QM" : "BBM");
  const levels = ["BBM", "EM", "STM", "EQM", "QM", "PFM", "FM", "FS"];
  return (
    <div className="ml-auto flex min-w-0 items-center gap-1.5">
      <GitBranch size={14} className="shrink-0 text-slate-500" />
      {active ? (
        <>
          <select
            className="rounded border border-slate-300 bg-white px-1 py-0.5 font-semibold text-slate-900"
            value={active.id}
            aria-label="Model shown"
            title={`${active.notes}\nShow another model: the one shown now keeps its state, the other's comes back (boards included)`}
            onChange={(e) => edit((p) => switchModel(p, e.target.value))}
          >
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {modelLabel(m)} · {m.status}
              </option>
            ))}
          </select>
          <button
            className="rounded border border-slate-300 bg-white px-2 py-0.5 whitespace-nowrap hover:bg-slate-100"
            title={`Freeze ${modelLabel(active)} as it is and carry on in a new revision`}
            onClick={() => edit((p) => newModel(p, active.level)[0])}
          >
            New revision ({active.level} rev {nextRev(models, active.level)})
          </button>
        </>
      ) : (
        <span className="truncate text-slate-500">No development models yet</span>
      )}
      <select
        className="rounded border border-slate-300 bg-white px-1 py-0.5"
        value={level}
        aria-label="Model level"
        onChange={(e) => setLevel(e.target.value)}
      >
        {levels.map((l) => (
          <option key={l}>{l}</option>
        ))}
      </select>
      <button
        className="rounded border border-slate-300 bg-white px-2 py-0.5 whitespace-nowrap hover:bg-slate-100"
        title={
          active
            ? `Freeze ${modelLabel(active)} and start a ${level} from what it is now`
            : `Call what is here the ${level}: each model keeps its own product tree and boards`
        }
        onClick={() => edit((p) => newModel(p, level)[0])}
      >
        {active ? "New model" : "Start model"}
      </button>
    </div>
  );
}
