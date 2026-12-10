import { keepPreviousData, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { lazy, Suspense, useState } from "react";
import { api } from "../api";
import { num, rPct, text } from "../format";
import { useSatellite, useStore } from "../store";
import {
  DISCIPLINE_COLOR,
  LINE_DOT,
  childrenOf,
  interfacesOf,
  lineText,
  subtreeIds,
  itemsOf,
  modelLabel,
  modelsOf,
  removeModel,
  switchModel,
  updateModel,
} from "../system";
import type { ModelComparison, Schema, SystemResult } from "../types";

const ReliabilityChart = lazy(() =>
  import("./ReliabilityChart").then((m) => ({ default: m.ReliabilityChart })),
);

const TABS = ["Budgets", "Reliability", "Issues", "Lines", "Models"] as const;
type Tab = (typeof TABS)[number];

const th = "px-2 py-1 font-medium";
const cell = "rounded border border-slate-300 bg-white px-1 py-0.5 text-xs";

/** Results of the item navigated to (and what is inside it): mass and power budgets, reliability, issues,
 * the lines reaching it, and the satellite's models. */
export function SystemResults({
  result,
  schema,
  container,
}: {
  result?: SystemResult | null;
  schema?: Schema;
  container: string | null;
}) {
  const [tab, setTab] = useState<Tab>("Budgets");
  const items = itemsOf(useStore((s) => s.project));
  const scope = container === null ? null : subtreeIds(items, container);
  const inScope = (id: string | null) => id === null || scope === null || scope.has(id);
  const problems =
    result?.issues.filter((i) => i.severity !== "info" && inScope(i.item_id)).length ?? 0;
  return (
    <div className="flex h-full flex-col text-xs">
      <div
        className="flex shrink-0 gap-1 border-b border-slate-200 bg-slate-50 px-2"
        role="tablist"
      >
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            className={clsx(
              "border-b-2 px-2 py-1",
              tab === t
                ? "border-blue-600 font-medium text-slate-900"
                : "border-transparent text-slate-500 hover:text-slate-800",
            )}
            onClick={() => setTab(t)}
          >
            {t}
            {t === "Issues" && problems > 0 && (
              <span className="ml-1 rounded bg-amber-100 px-1 text-amber-800">{problems}</span>
            )}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {!result ? (
          <p className="p-3 text-slate-400">Working…</p>
        ) : tab === "Budgets" ? (
          <Budgets result={result} container={container} />
        ) : tab === "Reliability" ? (
          <ReliabilityTab result={result} inScope={inScope} />
        ) : tab === "Issues" ? (
          <Issues result={result} inScope={inScope} />
        ) : tab === "Lines" ? (
          <Lines result={result} scope={scope} />
        ) : (
          <Models schema={schema} />
        )}
      </div>
    </div>
  );
}

function Budgets({ result, container }: { result: SystemResult; container: string | null }) {
  const project = useStore((s) => s.project);
  const select = useSatellite((s) => s.select);
  const items = new Map(itemsOf(project).map((i) => [i.id, i]));
  // the item navigated to and what is directly inside it (at the top: the satellite and its subsystems)
  const parents = new Map(itemsOf(project).map((i) => [i.id, i.parent]));
  const rows = result.items.filter((r) =>
    container === null ? r.depth <= 1 : r.id === container || parents.get(r.id) === container,
  );
  const unrel = 1 - result.r_mission;
  const disciplines = Object.entries(result.by_discipline)
    .filter(([, d]) => d.n_parts > 0 || d.mass > 0)
    .sort((a, b) => b[1].mass - a[1].mass);
  const maxMass = Math.max(...disciplines.map(([, d]) => d.mass_margin), 1e-9);
  return (
    <div className="flex flex-wrap items-start gap-6 p-2">
      <table className="tabular-nums">
        <thead className="text-left text-[11px] text-slate-500">
          <tr>
            <th className={th}>Subsystem</th>
            <th className={`${th} text-right`}>Mass kg</th>
            <th className={`${th} text-right`}>+ margin</th>
            <th className={`${th} text-right`}>Allocation</th>
            <th className={`${th} text-right`}>Power W</th>
            <th className={`${th} text-right`}>R(mission)</th>
            <th
              className={`${th} text-right`}
              title="Its share of the satellite's chance of failing"
            >
              Share of failure
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const alloc = Number(items.get(r.id)?.mass_alloc ?? 0);
            return (
              <tr
                key={r.id}
                className="cursor-default border-t border-slate-100 hover:bg-slate-50"
                onClick={() => select(r.id)}
              >
                <td className={clsx("px-2 py-0.5", r.depth === 0 ? "font-semibold" : "pl-5")}>
                  {r.name}
                </td>
                <td className="px-2 text-right">{num(r.mass, 4)}</td>
                <td className="px-2 text-right">{num(r.mass_margin, 4)}</td>
                <td
                  className={clsx(
                    "px-2 text-right",
                    alloc > 0 && r.mass_margin > alloc && "font-semibold text-red-700",
                  )}
                >
                  {alloc > 0 ? num(alloc, 4) : ""}
                </td>
                <td className="px-2 text-right">{num(r.power, 3)}</td>
                <td className="px-2 text-right">{r.has_rel ? rPct(r.r_mission) : "–"}</td>
                <td className="px-2 text-right">
                  {r.depth > 0 && unrel > 0 && r.unrel > 0
                    ? `${((r.unrel / unrel) * 100).toFixed(1)} %`
                    : ""}
                </td>
              </tr>
            );
          })}
          {rows.some((r) => r.depth === 0) && (
            <tr className="border-t border-slate-300 font-semibold">
              <td className="px-2 py-0.5">
                With {(result.system_margin * 100).toFixed(0)} % system margin
              </td>
              <td />
              <td className="px-2 text-right">{num(result.mass_total, 4)}</td>
              <td colSpan={4} />
            </tr>
          )}
          {rows.some((r) => r.depth === 0) && result.heater_power.cold > 0 && (
            <tr
              className="text-slate-600"
              title="What the thermal networks' heaters need in the cold case, on top of the orbit average"
            >
              <td className="px-2 py-0.5">Heaters, cold case</td>
              <td colSpan={3} />
              <td className="px-2 text-right">{num(result.heater_power.cold, 3)}</td>
              <td colSpan={2} />
            </tr>
          )}
        </tbody>
      </table>
      <div className="min-w-56">
        <h4 className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
          By discipline (with margin)
        </h4>
        <div className="space-y-1">
          {disciplines.map(([d, v]) => (
            <div
              key={d}
              className="grid grid-cols-[6rem_8rem_auto] items-center gap-2 tabular-nums"
            >
              <span className="truncate">{d}</span>
              <span className="h-2 rounded bg-slate-100">
                <span
                  className={clsx("block h-2 rounded", DISCIPLINE_COLOR[d] ?? "bg-slate-400")}
                  style={{ width: `${(v.mass_margin / maxMass) * 100}%` }}
                />
              </span>
              <span className="text-right text-slate-600">
                {num(v.mass_margin, 3)} kg · {num(v.power, 3)} W · {v.n_parts} parts
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ReliabilityTab({
  result,
  inScope,
}: {
  result: SystemResult;
  inScope: (id: string) => boolean;
}) {
  const project = useStore((s) => s.project);
  const select = useSatellite((s) => s.select);
  const kids = childrenOf(itemsOf(project));
  // what fails most: the items with no children (the parts and the units linked to the board)
  const worst = result.items
    .filter((r) => !(kids.get(r.id) ?? []).length && r.unrel > 0 && inScope(r.id))
    .sort((a, b) => b.unrel - a.unrel)
    .slice(0, 12);
  const years = result.mission_h / 8760;
  const label =
    project.settings.mission_unit === "y"
      ? `${Number(years.toPrecision(3))} y`
      : `${Math.round(result.mission_h)} h`;
  return (
    <div className="grid h-full grid-cols-1 gap-2 p-2 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="min-h-48">
        <p className="font-semibold">
          R({label}) = {rPct(result.r_mission)}
        </p>
        <Suspense fallback={null}>
          <ReliabilityChart curve={result.curve} missionH={result.mission_h} missionLabel={label} />
        </Suspense>
      </div>
      <div>
        <h4 className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
          Most likely to fail
        </h4>
        <table className="w-full tabular-nums">
          <tbody>
            {worst.map((r) => (
              <tr
                key={r.id}
                className="cursor-default border-t border-slate-100 hover:bg-slate-50"
                onClick={() => select(r.id)}
              >
                <td className="py-0.5 pr-2">{r.name}</td>
                <td className="pr-2 text-right text-slate-500">{r.qty > 1 ? `×${r.qty}` : ""}</td>
                <td className="text-right">{rPct(r.r_mission)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Issues({
  result,
  inScope,
}: {
  result: SystemResult;
  inScope: (id: string | null) => boolean;
}) {
  const select = useSatellite((s) => s.select);
  const issues = result.issues.filter((x) => inScope(x.item_id));
  if (!issues.length) return <p className="p-3 text-emerald-700">No issues.</p>;
  return (
    <ul className="divide-y divide-slate-100">
      {issues.map((x, n) => (
        <li
          key={n}
          className={clsx("flex gap-2 px-3 py-1", x.item_id && "cursor-default hover:bg-slate-50")}
          onClick={() => x.item_id && select(x.item_id)}
        >
          <span
            className={clsx(
              "w-12 shrink-0 font-medium",
              x.severity === "error"
                ? "text-red-700"
                : x.severity === "warn"
                  ? "text-amber-700"
                  : "text-slate-500",
            )}
          >
            {x.severity === "warn" ? "warning" : x.severity}
          </span>
          {x.message}
        </li>
      ))}
    </ul>
  );
}

/** Every line with an end in the item navigated to: what it joins and carries; power totals by source. */
function Lines({ result, scope }: { result: SystemResult; scope: Set<string> | null }) {
  const project = useStore((s) => s.project);
  const names = new Map(itemsOf(project).map((i) => [i.id, i.name]));
  const byId = new Map(interfacesOf(project).map((x) => [x.id, x]));
  const rows = result.interfaces.filter((r) => !scope || scope.has(r.a) || scope.has(r.b));
  if (!rows.length)
    return (
      <p className="p-3 text-slate-500">
        No lines yet. On the Diagram, pick a type (power, data, mechanical, thermal) and drag from
        the edge of one box to another.
      </p>
    );
  const sources = result.items.filter((r) => r.power_out > 0);
  return (
    <div className="flex flex-wrap items-start gap-6 p-2">
      <table className="tabular-nums">
        <thead className="text-left text-[11px] text-slate-500">
          <tr>
            <th className={th}>Type</th>
            <th className={th}>From</th>
            <th className={th}>To</th>
            <th className={th}>Carries</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const x = byId.get(r.id);
            return (
              <tr key={r.id} className="border-t border-slate-100">
                <td className="px-2 py-0.5">
                  <span className="flex items-center gap-1">
                    <span className={clsx("h-2 w-2 rounded-full", LINE_DOT[r.type])} />
                    {r.type}
                  </span>
                </td>
                <td className="px-2">{names.get(r.a)}</td>
                <td className="px-2">{names.get(r.b)}</td>
                <td className="px-2 text-slate-600">{x ? lineText(x, r) : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {sources.length > 0 && (
        <div>
          <h4 className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
            Power supplied
          </h4>
          {sources.map((r) => (
            <p key={r.id} className="tabular-nums">
              {r.name}: {num(r.power_out, 3)} W
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

function Models({ schema }: { schema?: Schema }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const models = modelsOf(project);
  const active = project.system?.active_model;
  const [pair, setPair] = useState<[string, string]>(["", ""]);
  // by default: the model shown against the one before it
  const at = models.findIndex((m) => m.id === active);
  const a = models.some((m) => m.id === pair[0])
    ? pair[0]
    : (models[at > 0 ? at - 1 : 1]?.id ?? "");
  const b = models.some((m) => m.id === pair[1]) ? pair[1] : (active ?? "");
  const statuses = schema?.system.model_fields.find((f) => f.key === "status")?.choices ?? [];
  const names = schema?.system.model_names ?? {};
  if (!models.length)
    return (
      <p className="p-3 text-slate-500">
        No models yet. Start one in the bar above the tree: each model (BBM, EM, STM, QM, PFM, FM)
        and each revision keeps its own product tree and board, so they can be compared.
      </p>
    );
  return (
    <div className="flex flex-wrap items-start gap-6 p-2">
      <table>
        <thead className="text-left text-[11px] text-slate-500">
          <tr>
            <th className={th}>Model</th>
            <th className={th}>Status</th>
            <th className={th}>Date</th>
            <th className={th}>What changed</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {models.map((m) => (
            <tr
              key={m.id}
              className={clsx("border-t border-slate-100", m.id === active && "bg-blue-50")}
            >
              <td className="px-2 py-0.5 font-medium whitespace-nowrap" title={names[m.level]}>
                {modelLabel(m)}
              </td>
              <td className="px-1">
                <select
                  className={cell}
                  value={m.status}
                  onChange={(e) => edit((p) => updateModel(p, m.id, { status: e.target.value }))}
                >
                  {statuses.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </td>
              <td className="px-1">
                <input
                  className={`${cell} w-20`}
                  defaultValue={m.date}
                  key={`${m.id}${m.date}`}
                  onBlur={(e) =>
                    e.target.value !== m.date &&
                    edit((p) => updateModel(p, m.id, { date: e.target.value }))
                  }
                />
              </td>
              <td className="px-1">
                <input
                  className={`${cell} w-72`}
                  defaultValue={m.notes}
                  key={`${m.id}${m.notes}`}
                  onBlur={(e) =>
                    e.target.value !== m.notes &&
                    edit((p) => updateModel(p, m.id, { notes: e.target.value }))
                  }
                />
              </td>
              <td className="px-1 whitespace-nowrap">
                {m.id === active ? (
                  <span className="text-slate-500">shown</span>
                ) : (
                  <>
                    <button
                      className="rounded px-1.5 text-blue-700 hover:bg-blue-50"
                      onClick={() => edit((p) => switchModel(p, m.id))}
                    >
                      Show
                    </button>
                    <button
                      className="rounded px-1.5 text-red-700 hover:bg-red-50"
                      onClick={() =>
                        confirm(`Delete ${modelLabel(m)} and what it keeps?`) &&
                        edit((p) => removeModel(p, m.id))
                      }
                    >
                      Delete
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {models.length > 1 && (
        <div className="min-w-80 flex-1">
          <div className="mb-1 flex items-center gap-1">
            <span className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              Compare
            </span>
            {[a, b].map((v, i) => (
              <select
                key={i}
                className={cell}
                value={v}
                aria-label={i ? "Second model" : "First model"}
                onChange={(e) => setPair(i ? [a, e.target.value] : [e.target.value, b])}
              >
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {modelLabel(m)}
                  </option>
                ))}
              </select>
            ))}
          </div>
          {a && b && a !== b ? (
            <Comparison a={a} b={b} />
          ) : (
            <p className="text-slate-500">Pick two different models.</p>
          )}
        </div>
      )}
    </div>
  );
}

const show = (v: unknown) =>
  v === undefined || v === null || v === "" ? "–" : text(v, JSON.stringify(v));

function Comparison({ a, b }: { a: string; b: string }) {
  const project = useStore((s) => s.project);
  const q = useQuery({
    queryKey: ["compare", project, a, b],
    queryFn: ({ signal }) => api.compareModels(project, a, b, signal),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const c: ModelComparison | undefined = q.data;
  if (q.error) return <p className="text-red-700">{q.error.message}</p>;
  if (!c) return <p className="text-slate-400">Comparing…</p>;
  const rows: [
    string,
    (s: ModelComparison["a"]) => string,
    (s: ModelComparison["a"]) => number | null,
  ][] = [
    ["Mass", (s) => `${num(s.mass, 4)} kg`, (s) => s.mass],
    ["Mass with all margins", (s) => `${num(s.mass_total, 4)} kg`, (s) => s.mass_total],
    ["Power", (s) => `${num(s.power, 3)} W`, (s) => s.power],
    ["R(mission)", (s) => rPct(s.r_mission), (s) => s.r_mission],
    ["Items / parts", (s) => `${s.n_items} / ${s.n_parts}`, (s) => s.n_parts],
    ["Board blocks", (s) => String(s.n_blocks), (s) => s.n_blocks],
    ["Errors and warnings", (s) => String(s.issues), (s) => s.issues],
  ];
  const blockChanges = (["changed", "added", "removed"] as const).filter((k) => c.blocks[k].length);
  const lineChanges = (["changed", "added", "removed"] as const).filter(
    (k) => c.interfaces[k].length,
  );
  return (
    <div className="space-y-2">
      <table className="tabular-nums">
        <thead className="text-left text-[11px] text-slate-500">
          <tr>
            <th className={th} />
            <th className={`${th} text-right`}>{c.a.label}</th>
            <th className={`${th} text-right`}>{c.b.label}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, fmt, val]) => (
            <tr key={label} className="border-t border-slate-100">
              <td className="px-2 py-0.5 text-slate-600">{label}</td>
              <td className="px-2 text-right">{fmt(c.a)}</td>
              <td className={clsx("px-2 text-right", val(c.a) !== val(c.b) && "font-semibold")}>
                {fmt(c.b)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {c.status_only > 0 && (
        <p className="text-slate-500">
          {c.status_only} item{c.status_only === 1 ? "" : "s"} changed status only (where{" "}
          {c.status_only === 1 ? "it is" : "they are"} in the build).
        </p>
      )}
      {c.items.length === 0 &&
      blockChanges.length === 0 &&
      lineChanges.length === 0 &&
      !c.thermal?.length ? (
        <p className="text-slate-500">No design changes between them.</p>
      ) : (
        <ul className="space-y-0.5">
          {c.items.map((x) => (
            <li key={x.id}>
              <span
                className={clsx(
                  "mr-1 rounded px-1 text-[10px]",
                  x.change === "added"
                    ? "bg-emerald-100 text-emerald-800"
                    : x.change === "removed"
                      ? "bg-red-100 text-red-800"
                      : "bg-amber-100 text-amber-800",
                )}
              >
                {x.change}
              </span>
              <b>{x.name}</b>
              {x.fields.map((f) => (
                <span key={f.key} className="text-slate-600">
                  {" "}
                  · {f.label}: {show(f.a)} → {show(f.b)}
                </span>
              ))}
            </li>
          ))}
          {lineChanges.map((k) => (
            <li key={`l${k}`} className="text-slate-600">
              Lines {k}: {c.interfaces[k].join(", ")}
            </li>
          ))}
          {blockChanges.map((k) => (
            <li key={k} className="text-slate-600">
              Board blocks {k}: {c.blocks[k].join(", ")}
            </li>
          ))}
          {c.thermal?.length > 0 && (
            <li className="text-slate-600">Thermal networks changed: {c.thermal.join(", ")}</li>
          )}
        </ul>
      )}
    </div>
  );
}
