import clsx from "clsx";
import {
  ChevronRight,
  CircuitBoard,
  GitBranch,
  Network,
  Orbit,
  Table2,
  Thermometer,
} from "lucide-react";
import { useState } from "react";
import { useStore, useView, type Tab } from "../store";
import {
  activeModel,
  ancestors,
  boardSize,
  currentItem,
  itemsOf,
  modelLabel,
  modelsOf,
  newModel,
  nextRev,
  rootItem,
  switchModel,
} from "../system";

// the diagram, each discipline's own model of the item, and the table
const TABS: { tab: Tab; label: string; icon: React.ReactNode; tip: string }[] = [
  {
    tab: "diagram",
    label: "Diagram",
    icon: <Network size={13} />,
    tip: "What it is made of, and the power, data, mechanical and thermal lines between them",
  },
  {
    tab: "board",
    label: "Electrical",
    icon: <CircuitBoard size={13} />,
    tip: "Electrical: its board - power tree, reliability, FMECA and data rates",
  },
  {
    tab: "thermal",
    label: "Thermal",
    icon: <Thermometer size={13} />,
    tip: "Thermal: its lumped network, solved for the hot and cold cases",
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
  // which disciplines have a model of the item shown
  const has: Partial<Record<Tab, boolean>> = {
    board: here !== null && boardSize(project, here) > 0,
    thermal: !!items.find((i) => i.id === here)?.thermal?.nodes.length,
  };
  const up = (t: Tab): Tab => (t === "board" || t === "mission" ? "diagram" : t);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-200 bg-slate-50 px-3 py-1 text-xs">
      <nav aria-label="Where you are" className="flex min-w-0 items-center gap-0.5">
        {(top === null || !items.length) && (
          <button
            className={clsx(
              "rounded px-1.5 py-0.5 hover:bg-slate-200",
              here === null && "font-semibold text-slate-900",
            )}
            onClick={() => go(null, items.length ? up(nav.tab) : nav.tab)}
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
                i.id === here && nav.tab !== "mission"
                  ? "font-semibold text-slate-900"
                  : "text-slate-600",
              )}
              // going up from a board (or the mission) shows what the item is made of
              onClick={() => go(i.id, up(nav.tab))}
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
            {has[t.tab] && (
              <span
                className={clsx(
                  "h-1.5 w-1.5 rounded-full",
                  nav.tab === t.tab ? "bg-white" : "bg-sky-500",
                )}
                aria-label="has one"
              />
            )}
          </button>
        ))}
      </div>
      {items.length > 0 && (
        <button
          role="tab"
          aria-selected={nav.tab === "mission"}
          title="The mission: orbit, thermal cases and the operating modes every discipline works against"
          onClick={() => go(here, "mission")}
          className={clsx(
            "flex items-center gap-1 rounded border px-2 py-0.5",
            nav.tab === "mission"
              ? "border-slate-800 bg-slate-800 text-white"
              : "border-slate-300 bg-white text-slate-600 hover:bg-slate-100",
          )}
        >
          <Orbit size={13} /> Mission
        </button>
      )}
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
