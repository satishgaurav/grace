import clsx from "clsx";
import { Orbit, Plus, Trash2 } from "lucide-react";
import { num, text } from "../format";
import { useStore } from "../store";
import { boardSize, itemsOf, treeRows } from "../system";
import {
  addMode,
  missionOf,
  modesOf,
  removeMode,
  toggleOn,
  updateMission,
  updateMode,
} from "../thermal";
import type { Schema, SystemResult } from "../types";
import { FieldInput, FieldRows } from "./Field";
import { Section } from "./Section";

/** The mission every discipline works against: the orbit, the hot and cold thermal cases and the operating
 * modes (what is on when). */
export function MissionView({ schema, result }: { schema?: Schema; result?: SystemResult | null }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const mission = missionOf(project);
  const modes = modesOf(project);
  const groups = schema?.system.mission_fields ?? {};
  const m = result?.mission;
  const set = (k: string, v: unknown) => edit((p) => updateMission(p, { [k]: v }));
  return (
    <div className="flex h-full min-h-0">
      <aside className="w-80 shrink-0 overflow-y-auto border-r border-slate-200 text-xs">
        {Object.entries(groups).map(([g, specs]) => {
          const c = g.startsWith("Hot") ? "hot" : g.startsWith("Cold") ? "cold" : null;
          return (
            <Section key={g} title={g}>
              <FieldRows
                specs={specs.filter((f) => !f.key.endsWith("_mode"))}
                values={mission}
                onChange={set}
              />
              {c && (
                <CaseMode
                  which={c}
                  value={text(mission[`${c}_mode`])}
                  modes={modes}
                  onChange={(v) => set(`${c}_mode`, v)}
                />
              )}
              {m && !c && (
                <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-slate-600 tabular-nums">
                  <dt className="text-slate-500">Period</dt>
                  <dd>{num(m.period_min, 4)} min</dd>
                  <dt className="text-slate-500" title="A nadir face's view factor to the Earth">
                    Earth view
                  </dt>
                  <dd>{num(m.earth_view, 3)}</dd>
                  <dt className="text-slate-500">No eclipse above</dt>
                  <dd>beta {num(m.beta_star, 3)}°</dd>
                </dl>
              )}
              {m && c && (
                <p className="mt-2 text-slate-600 tabular-nums">
                  Eclipse {num(m.cases[c].eclipse_min, 3)} min per orbit (
                  {num(m.cases[c].eclipse * 100, 3)} %)
                </p>
              )}
            </Section>
          );
        })}
      </aside>
      <main className="min-w-0 flex-1 overflow-auto">
        <ModesTable result={result} schema={schema} />
      </main>
    </div>
  );
}

function CaseMode({
  which,
  value,
  modes,
  onChange,
}: {
  which: "hot" | "cold";
  value: string;
  modes: { id: string; name: string }[];
  onChange: (v: string) => void;
}) {
  return (
    <label className="mt-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2">
      <span
        className="text-slate-600"
        title="The mode whose dissipation the thermal networks take in this case"
      >
        Mode
      </span>
      <select
        className="w-full rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs"
        value={
          modes.some((m) => m.id === value || m.name === value)
            ? (modes.find((m) => m.id === value || m.name === value)?.id ?? "")
            : ""
        }
        onChange={(e) => onChange(e.target.value)}
        disabled={!modes.length}
      >
        <option value="">{which === "hot" ? "(most power)" : "(least power)"}</option>
        {modes.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Which items are on in which mode, each mode's share of the mission and the power it draws. */
function ModesTable({ result, schema }: { result?: SystemResult | null; schema?: Schema }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const modes = modesOf(project);
  const items = itemsOf(project);
  const onSomewhere = new Set(modes.flatMap((m) => m.on));
  const users = treeRows(items).filter(
    ({ item }) =>
      Number(item.power ?? 0) > 0 || boardSize(project, item.id) > 0 || onSomewhere.has(item.id),
  );
  const res = new Map(result?.items.map((r) => [r.id, r]));
  const power = new Map(result?.modes.map((m) => [m.id, m.power]));
  const cases = result?.mission.cases;
  const shareSpec = schema?.system.mode_fields.find((f) => f.key === "share");
  const total = modes.reduce((s, m) => s + Number(m.share || 0), 0);

  if (!modes.length) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-md space-y-3 text-center text-sm text-slate-600">
          <Orbit className="mx-auto text-slate-400" size={36} />
          <p className="text-base font-semibold text-slate-800">No modes yet</p>
          <p>
            Say what is on in each mode - standby, imaging, downlink, safe - and how much of the
            mission each takes. The power budget averages over them, each item&apos;s failure rate
            counts only while it is on, and the thermal cases take the modes that dissipate most and
            least.
          </p>
          <button
            className="mx-auto flex items-center gap-1 rounded bg-slate-800 px-3 py-1.5 text-xs text-white hover:bg-slate-700"
            onClick={() =>
              edit(
                (p) =>
                  addMode(
                    p,
                    users.map((u) => u.item.id),
                  )[0],
              )
            }
          >
            <Plus size={13} /> First mode
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="p-3 text-xs">
      <div className="mb-2 flex items-center gap-2">
        <h2 className="text-sm font-semibold text-slate-800">Modes</h2>
        <button
          className="flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100"
          onClick={() =>
            edit(
              (p) =>
                addMode(
                  p,
                  users.map((u) => u.item.id),
                )[0],
            )
          }
        >
          <Plus size={13} /> Mode
        </button>
        <span
          className={clsx(
            "ml-auto",
            Math.abs(total - 1) > 0.005 ? "text-amber-700" : "text-slate-500",
          )}
        >
          Shares add up to {num(total * 100, 4)} %
        </span>
      </div>
      <table className="border-collapse tabular-nums">
        <thead>
          <tr className="align-bottom text-[11px] text-slate-500">
            <th className="px-2 py-1 text-left font-medium">Item</th>
            <th className="px-2 py-1 text-right font-medium" title="Its power while on, one unit">
              Power on
            </th>
            {modes.map((m) => (
              <th key={m.id} className="w-36 px-1 py-1 font-medium">
                <div className="flex items-center gap-0.5">
                  <input
                    className="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-xs font-semibold text-slate-900"
                    value={m.name}
                    aria-label="Mode name"
                    title={m.name}
                    onChange={(e) => edit((p) => updateMode(p, m.id, { name: e.target.value }))}
                  />
                  <button
                    className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-700"
                    aria-label={`Delete ${m.name}`}
                    onClick={() => edit((p) => removeMode(p, m.id))}
                  >
                    <Trash2 size={11} />
                  </button>
                </div>
                {shareSpec && (
                  <div className="mt-0.5 flex items-center gap-1">
                    <span className="shrink-0">share</span>
                    <FieldInput
                      spec={shareSpec}
                      value={m.share}
                      onChange={(v) => edit((p) => updateMode(p, m.id, { share: Number(v) }))}
                    />
                  </div>
                )}
                <div className="mt-0.5 flex h-4 gap-1">
                  {cases?.hot.mode === m.id && (
                    <span className="rounded bg-red-100 px-1 text-[10px] text-red-800">
                      hot case
                    </span>
                  )}
                  {cases?.cold.mode === m.id && (
                    <span className="rounded bg-blue-100 px-1 text-[10px] text-blue-800">
                      cold case
                    </span>
                  )}
                </div>
              </th>
            ))}
            <th className="px-2 py-1 text-right font-medium" title="Share of the mission it is on">
              On for
            </th>
          </tr>
        </thead>
        <tbody>
          {users.map(({ item, depth }) => {
            const r = res.get(item.id);
            const p = Number(item.power ?? 0);
            return (
              <tr key={item.id} className="border-t border-slate-100 hover:bg-slate-50">
                <td className="py-0.5 pr-2" style={{ paddingLeft: 8 + depth * 12 }}>
                  {item.name}
                  {Number(item.qty ?? 1) > 1 && (
                    <span className="text-slate-500"> ×{String(item.qty)}</span>
                  )}
                </td>
                <td className="px-2 text-right text-slate-600">
                  {p > 0 ? `${num(p, 3)} W` : boardSize(project, item.id) ? "its board" : ""}
                </td>
                {modes.map((m) => (
                  <td key={m.id} className="text-center">
                    <input
                      type="checkbox"
                      aria-label={`${item.name} on in ${m.name}`}
                      checked={m.on.includes(item.id)}
                      onChange={() => edit((q) => toggleOn(q, m.id, item.id))}
                    />
                  </td>
                ))}
                <td className="px-2 text-right text-slate-600">
                  {r ? `${num(r.share * 100, 3)} %` : ""}
                </td>
              </tr>
            );
          })}
          <tr className="border-t-2 border-slate-300 font-semibold">
            <td className="px-2 py-1" colSpan={2}>
              Power in the mode
            </td>
            {modes.map((m) => (
              <td key={m.id} className="px-1 text-center">
                {power.has(m.id) ? `${num(power.get(m.id)!, 3)} W` : ""}
              </td>
            ))}
            <td />
          </tr>
        </tbody>
      </table>
      {result && (
        <p className="mt-3 max-w-xl text-slate-500">
          Orbit average {num(result.power, 4)} W, plus heaters {num(result.heater_power.cold, 3)} W
          in the cold case. All units of an item count (a cold spare stays off).
        </p>
      )}
    </div>
  );
}
