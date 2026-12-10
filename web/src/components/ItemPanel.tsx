import { num, rPct, text } from "../format";
import { useSatellite, useStore } from "../store";
import { itemsOf, parentChoices, updateItem } from "../system";
import type { FieldSpec, Schema, SystemItem, SystemResult } from "../types";
import { FieldRows } from "./Field";
import { Section } from "./Section";

const spec = (f: Partial<FieldSpec> & Pick<FieldSpec, "key" | "label">): FieldSpec => ({
  type: "float",
  default: 0,
  unit: "",
  scale: 1,
  lo: 0,
  hi: 1e9,
  decimals: 2,
  choices: [],
  tip: "",
  ...f,
});

const SETTINGS: FieldSpec[] = [
  spec({
    key: "thermal_margin_c",
    label: "Thermal margin",
    default: 10,
    unit: "°C",
    hi: 100,
    tip: "How far predicted temperatures must stay inside every operating limit (ECSS-E-ST-31: uncertainty plus acceptance margin).",
  }),
  spec({
    key: "system_mass_margin",
    label: "System mass margin",
    default: 0.2,
    unit: "%",
    scale: 0.01,
    hi: 1,
    tip: "Added on top of the items' own margins (ESA: 20 % at system level).",
  }),
];

/** Which reliability fields mean something for this item. */
function shown(f: FieldSpec, item: SystemItem): boolean {
  const model = text(item.rel_model, "none");
  const qty = Number(item.qty ?? 1);
  const k = Number(item.k_required ?? 0);
  switch (f.key) {
    case "rel_unit":
    case "rel_value":
      return model === "failure rate";
    case "p_success":
      return model === "one-shot";
    case "rel_source":
      return model !== "none";
    case "k_required":
      return qty > 1;
    case "redundancy":
      return qty > 1 && k > 0 && k < qty;
    default:
      return true;
  }
}

/** The selected item's properties, the power-tree blocks it stands for and its roll-up; with nothing
 * selected, the satellite-wide settings. */
export function ItemPanel({ schema, result }: { schema?: Schema; result?: SystemResult | null }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const selected = useSatellite((s) => s.selected);
  const items = itemsOf(project);
  const item = items.find((i) => i.id === selected);
  const set = (key: string, v: unknown) =>
    item && edit((p) => updateItem(p, item.id, { [key]: v }));

  if (!item)
    return (
      <div className="text-xs">
        <Section title="Satellite">
          <FieldRows
            specs={SETTINGS}
            values={project.settings}
            onChange={(key, v) => edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }))}
          />
          <p className="mt-2 text-slate-500">
            The mission time is the toolbar&apos;s. Select an item in the tree to edit it.
          </p>
        </Section>
      </div>
    );

  const r = result?.items.find((x) => x.id === item.id);
  const groups = schema?.system.item_fields ?? {};
  const linked = new Set(item.blocks ?? []);
  return (
    <div className="text-xs">
      <Section title={String(item.name || "Item")}>
        <label className="mb-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2">
          <span className="text-slate-600">Inside</span>
          <select
            className="w-full rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs"
            value={item.parent ?? ""}
            onChange={(e) => set("parent", e.target.value || null)}
          >
            <option value="">(top level)</option>
            {parentChoices(items, item.id).map((i) => (
              <option key={i.id} value={i.id}>
                {i.name}
              </option>
            ))}
          </select>
        </label>
        <FieldRows specs={groups.Item ?? []} values={item} onChange={set} />
      </Section>
      {r && (
        <Section title="Roll-up">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 tabular-nums">
            <dt className="text-slate-500">Mass</dt>
            <dd>
              {num(r.mass, 4)} kg · {num(r.mass_margin, 4)} kg with margin
            </dd>
            <dt className="text-slate-500">Power</dt>
            <dd>{num(r.power, 3)} W orbit average</dd>
            <dt className="text-slate-500">R(mission)</dt>
            <dd>{r.has_rel ? rPct(r.r_mission) : "no reliability data"}</dd>
            <dt className="text-slate-500">Temperature</dt>
            <dd>
              {r.t_env ? `${r.t_env[0]} to ${r.t_env[1]} °C predicted` : "no prediction"}
              {r.t_margin !== null && ` · margin ${num(r.t_margin, 3)} °C`}
            </dd>
            <dt className="text-slate-500">Parts</dt>
            <dd>{r.n_parts}</dd>
          </dl>
        </Section>
      )}
      {Object.entries(groups)
        .filter(([g]) => g !== "Item")
        .map(([g, specs]) => (
          <Section key={g} title={g}>
            <FieldRows specs={specs.filter((f) => shown(f, item))} values={item} onChange={set} />
          </Section>
        ))}
      <Section title="Power-tree blocks">
        <p className="mb-1 text-slate-500">
          Blocks on the board this item stands for: their failure rates (at their computed
          temperatures) count for it, and so does their input power unless Power is set above.
        </p>
        {project.blocks.length ? (
          <div className="max-h-48 space-y-0.5 overflow-y-auto">
            {project.blocks.map((b) => (
              <label key={b.id} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={linked.has(b.id)}
                  onChange={(e) =>
                    set(
                      "blocks",
                      e.target.checked ? [...linked, b.id] : [...linked].filter((x) => x !== b.id),
                    )
                  }
                />
                <span className="truncate">{b.name}</span>
                <span className="text-slate-400">{b.kind}</span>
              </label>
            ))}
          </div>
        ) : (
          <p className="text-slate-400">The board is empty.</p>
        )}
      </Section>
    </div>
  );
}
