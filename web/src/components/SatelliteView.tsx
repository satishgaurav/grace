import clsx from "clsx";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Copy,
  GitBranch,
  Plus,
  Satellite,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { num, rPct, text } from "../format";
import { useStore, useSatellite } from "../store";
import {
  DISCIPLINE_COLOR,
  activeModel,
  addItem,
  duplicateItem,
  itemsOf,
  modelLabel,
  modelsOf,
  moveItem,
  newModel,
  nextRev,
  removeItem,
  switchModel,
  treeRows,
} from "../system";
import type { Schema, SystemResult } from "../types";
import { ItemPanel } from "./ItemPanel";
import { SystemResults } from "./SystemResults";

const iconBtn =
  "rounded p-1 text-slate-600 hover:bg-slate-200 hover:text-slate-900 disabled:opacity-30 disabled:hover:bg-transparent";

/** The whole spacecraft: its development models on top, the product tree with its roll-ups, the selected
 * item's properties on the right and the budgets, reliability, issues and models below. */
export function SatelliteView({
  schema,
  result,
}: {
  schema?: Schema;
  result?: SystemResult | null;
}) {
  const items = itemsOf(useStore((s) => s.project));
  const edit = useStore((s) => s.edit);
  const select = useSatellite((s) => s.select);
  if (!items.length)
    return (
      <div className="flex h-full flex-col">
        <ModelBar />
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="max-w-md space-y-3 text-center text-sm text-slate-600">
            <Satellite className="mx-auto text-slate-400" size={36} />
            <p className="text-base font-semibold text-slate-800">The whole satellite</p>
            <p>
              Break the spacecraft down into subsystems, assemblies and parts - electronics,
              mechanical, optics, thermal - and Grace adds up its mass, power and reliability,
              checks every temperature against its limits and keeps each development model (BBM, EM,
              QM, FM) and its revisions.
            </p>
            <div className="flex justify-center gap-2">
              <button
                className="flex items-center gap-1 rounded bg-slate-800 px-3 py-1.5 text-xs text-white hover:bg-slate-700"
                onClick={() =>
                  void api.example("satellite").then((p) => {
                    useStore.getState().load(p, "satellite-example.json");
                    select(null);
                  })
                }
              >
                <Sparkles size={13} /> Open the example satellite
              </button>
              <button
                className="flex items-center gap-1 rounded border border-slate-300 px-3 py-1.5 text-xs hover:bg-slate-100"
                onClick={() => {
                  let id = "";
                  edit((p) => {
                    const [q, i] = addItem(p, null);
                    id = i;
                    return q;
                  });
                  select(id);
                }}
              >
                <Plus size={13} /> Start a product tree
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ModelBar />
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-auto">
            <ProductTree result={result} />
          </div>
          <div className="h-72 shrink-0 overflow-hidden border-t border-slate-200">
            <SystemResults result={result} schema={schema} />
          </div>
        </main>
        <aside className="w-80 shrink-0 overflow-y-auto border-l border-slate-200">
          <ItemPanel schema={schema} result={result} />
        </aside>
      </div>
    </div>
  );
}

/** Which development model the project shows, and starting the next one. */
function ModelBar() {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const models = modelsOf(project);
  const active = activeModel(project);
  const [level, setLevel] = useState(models.length ? "QM" : "BBM");
  const levels = ["BBM", "EM", "STM", "EQM", "QM", "PFM", "FM", "FS"];
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs">
      <GitBranch size={14} className="text-slate-500" />
      {active ? (
        <>
          <label className="flex items-center gap-1 text-slate-600">
            Model
            <select
              className="rounded border border-slate-300 bg-white px-1 py-0.5 font-semibold text-slate-900"
              value={active.id}
              title="Show another model: the one shown now keeps its state, the other's comes back (board included)"
              onChange={(e) => edit((p) => switchModel(p, e.target.value))}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {modelLabel(m)} · {m.status}
                </option>
              ))}
            </select>
          </label>
          <span className="max-w-md truncate text-slate-500" title={active.notes}>
            {active.notes}
          </span>
          <span className="ml-auto flex items-center gap-1">
            <button
              className="rounded border border-slate-300 bg-white px-2 py-0.5 hover:bg-slate-100"
              title={`Freeze ${modelLabel(active)} as it is and carry on in a new revision`}
              onClick={() => edit((p) => newModel(p, active.level)[0])}
            >
              New revision ({active.level} rev {nextRev(models, active.level)})
            </button>
          </span>
        </>
      ) : (
        <span className="text-slate-500">
          No development models yet - start one to keep each model and revision apart.
        </span>
      )}
      <span className={clsx("flex items-center gap-1", !active && "ml-auto")}>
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
          className="rounded border border-slate-300 bg-white px-2 py-0.5 hover:bg-slate-100"
          title={
            active
              ? `Freeze ${modelLabel(active)} and start a ${level} from what it is now`
              : `Call what is here the ${level}`
          }
          onClick={() => edit((p) => newModel(p, level)[0])}
        >
          {active ? "New model" : "Start model"}
        </button>
      </span>
    </div>
  );
}

/** The product tree as a table: each item with its rolled-up mass, power, reliability and temperature. */
function ProductTree({ result }: { result?: SystemResult | null }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const selected = useSatellite((s) => s.selected);
  const select = useSatellite((s) => s.select);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const items = itemsOf(project);
  const rows = treeRows(items, collapsed);
  const res = new Map(result?.items.map((r) => [r.id, r]));
  const sel = items.find((i) => i.id === selected);
  const toggle = (id: string) =>
    setCollapsed((c) => {
      const n = new Set(c);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const run = (fn: () => string | null) => select(fn());
  return (
    <div className="text-xs">
      <div className="sticky top-0 z-10 flex items-center gap-0.5 border-b border-slate-200 bg-white px-2 py-1">
        <button
          className={iconBtn}
          title={sel ? `Add an item inside ${sel.name}` : "Add an item at the top"}
          aria-label="Add item"
          onClick={() =>
            run(() => {
              let id = "";
              edit((p) => {
                const [q, i] = addItem(p, sel?.id ?? null);
                id = i;
                return q;
              });
              if (sel) setCollapsed((c) => new Set([...c].filter((x) => x !== sel.id)));
              return id;
            })
          }
        >
          <Plus size={14} />
        </button>
        <button
          className={iconBtn}
          disabled={!sel}
          title="Duplicate the item with everything inside it"
          aria-label="Duplicate item"
          onClick={() =>
            sel &&
            run(() => {
              let id = "";
              edit((p) => {
                const [q, i] = duplicateItem(p, sel.id);
                id = i;
                return q;
              });
              return id;
            })
          }
        >
          <Copy size={14} />
        </button>
        <button
          className={iconBtn}
          disabled={!sel}
          title="Move up"
          aria-label="Move up"
          onClick={() => sel && edit((p) => moveItem(p, sel.id, -1))}
        >
          <ArrowUp size={14} />
        </button>
        <button
          className={iconBtn}
          disabled={!sel}
          title="Move down"
          aria-label="Move down"
          onClick={() => sel && edit((p) => moveItem(p, sel.id, 1))}
        >
          <ArrowDown size={14} />
        </button>
        <button
          className={iconBtn}
          disabled={!sel}
          title="Delete the item with everything inside it"
          aria-label="Delete item"
          onClick={() =>
            sel &&
            run(() => {
              edit((p) => removeItem(p, sel.id));
              return null;
            })
          }
        >
          <Trash2 size={14} />
        </button>
        <span className="mx-1 h-4 w-px bg-slate-200" />
        <button
          className={iconBtn}
          title="Expand all"
          aria-label="Expand all"
          onClick={() => setCollapsed(new Set())}
        >
          <ChevronsUpDown size={14} />
        </button>
        <button
          className={iconBtn}
          title="Collapse to the subsystems"
          aria-label="Collapse all"
          onClick={() =>
            setCollapsed(
              new Set(
                treeRows(items)
                  .filter((r) => r.depth >= 1 && r.hasChildren)
                  .map((r) => r.item.id),
              ),
            )
          }
        >
          <ChevronsDownUp size={14} />
        </button>
        <span className="ml-auto text-slate-500">
          {items.length} items
          {result &&
            ` · ${result.items.filter((r) => r.depth === 0).reduce((n, r) => n + r.n_parts, 0)} parts`}
        </span>
      </div>
      <table className="w-full border-collapse tabular-nums">
        <thead className="sticky top-[33px] z-10 bg-slate-50 text-left text-[11px] text-slate-500">
          <tr>
            <th className="px-2 py-1 font-medium">Item</th>
            <th className="px-2 py-1 text-right font-medium">Qty</th>
            <th
              className="px-2 py-1 text-right font-medium"
              title="All units and what's inside, no margin"
            >
              Mass kg
            </th>
            <th
              className="px-2 py-1 text-right font-medium"
              title="With each item's maturity margin"
            >
              + margin
            </th>
            <th className="px-2 py-1 text-right font-medium" title="Orbit average, all units">
              Power W
            </th>
            <th
              className="px-2 py-1 text-right font-medium"
              title="Chance it still works at the end of the mission"
            >
              R(mission)
            </th>
            <th
              className="px-2 py-1 text-right font-medium"
              title="Distance from the predicted temperatures to its operating limits"
            >
              Temp margin
            </th>
            <th className="px-2 py-1 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ item, depth, hasChildren }) => {
            const r = res.get(item.id);
            const k = Number(item.k_required ?? 0);
            const qty = Number(item.qty ?? 1);
            return (
              <tr
                key={item.id}
                className={clsx(
                  "cursor-default border-b border-slate-100",
                  selected === item.id ? "bg-blue-50" : "hover:bg-slate-50",
                )}
                onClick={() => select(item.id)}
              >
                <td className="py-0.5 pr-2" style={{ paddingLeft: 8 + depth * 16 }}>
                  <span className="flex min-w-0 items-center gap-1">
                    {hasChildren ? (
                      <button
                        className="rounded text-slate-500 hover:bg-slate-200"
                        aria-label={collapsed.has(item.id) ? "Expand" : "Collapse"}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggle(item.id);
                        }}
                      >
                        {collapsed.has(item.id) ? (
                          <ChevronRight size={13} />
                        ) : (
                          <ChevronDown size={13} />
                        )}
                      </button>
                    ) : (
                      <span className="w-[13px]" />
                    )}
                    <span
                      className={clsx(
                        "h-2 w-2 shrink-0 rounded-full",
                        DISCIPLINE_COLOR[text(item.discipline)] ?? "bg-slate-300",
                      )}
                      title={text(item.discipline)}
                    />
                    <span
                      className={clsx(
                        "truncate",
                        depth === 0 ? "font-semibold" : item.level === "subsystem" && "font-medium",
                      )}
                    >
                      {item.name}
                    </span>
                    {(item.blocks?.length ?? 0) > 0 && (
                      <span
                        className="rounded bg-sky-100 px-1 text-[10px] text-sky-800"
                        title="Takes failure rate and power from power-tree blocks"
                      >
                        board
                      </span>
                    )}
                  </span>
                </td>
                <td className="px-2 text-right">
                  {qty}
                  {k > 0 && k < qty && (
                    <span className="text-slate-500" title={`${k} of ${qty} needed`}>
                      {" "}
                      ({k} req)
                    </span>
                  )}
                </td>
                <td className="px-2 text-right">{r ? num(r.mass, 3) : ""}</td>
                <td className="px-2 text-right text-slate-500">{r ? num(r.mass_margin, 3) : ""}</td>
                <td className="px-2 text-right">{r && r.power ? num(r.power, 3) : ""}</td>
                <td
                  className={clsx("px-2 text-right", r?.rel_missing && "text-amber-700")}
                  title={r?.rel_missing ? "No reliability data" : undefined}
                >
                  {r ? (r.has_rel ? rPct(r.r_mission) : r.rel_missing ? "no data" : "") : ""}
                </td>
                <td
                  className={clsx(
                    "px-2 text-right",
                    r?.t_margin !== null &&
                      r?.t_margin !== undefined &&
                      (r.t_margin < 0
                        ? "font-semibold text-red-700"
                        : r.t_margin < Number(project.settings.thermal_margin_c ?? 10) &&
                          "text-amber-700"),
                  )}
                  title={r?.t_env ? `Predicted ${r.t_env[0]} to ${r.t_env[1]} °C` : undefined}
                >
                  {r?.t_margin !== null && r?.t_margin !== undefined
                    ? `${num(r.t_margin, 3)} °C`
                    : ""}
                </td>
                <td className="px-2 text-slate-500">{text(item.status, "planned")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
