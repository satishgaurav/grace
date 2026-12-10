import { num, rPct, text } from "../format";
import { CircuitBoard, Trash2 } from "lucide-react";
import { useSatellite, useStore, useView } from "../store";
import {
  LINE_DOT,
  diagramLines,
  interfacesOf,
  itemsOf,
  lineText,
  parentChoices,
  removeInterface,
  updateInterface,
  updateItem,
} from "../system";
import type { FieldSpec, Schema, SystemItem, SystemResult } from "../types";
import { modesOf } from "../thermal";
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
export function ItemPanel({
  schema,
  result,
  fallback = null,
}: {
  schema?: Schema;
  result?: SystemResult | null;
  /** the item to show with nothing selected (the one navigated to) */
  fallback?: string | null;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const selected = useSatellite((s) => s.selected);
  const items = itemsOf(project);
  const modes = modesOf(project);
  const item = items.find((i) => i.id === (selected ?? fallback));
  const settings = (
    <Section title="Satellite">
      <FieldRows
        specs={SETTINGS}
        values={project.settings}
        onChange={(key, v) => edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }))}
      />
      <p className="mt-2 text-slate-500">The mission time is the toolbar&apos;s.</p>
    </Section>
  );
  const set = (key: string, v: unknown) =>
    item && edit((p) => updateItem(p, item.id, { [key]: v }));

  if (!item) return <div className="text-xs">{settings}</div>;

  const r = result?.items.find((x) => x.id === item.id);
  const groups = schema?.system.item_fields ?? {};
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
            <dd>
              {num(r.power, 3)} W orbit average
              {modes.length > 0 &&
                r.share < 1 &&
                (Number(item.power ?? 0) > 0 || r.n_blocks > 0) && (
                  <span className="text-slate-500"> · on {num(r.share * 100, 3)} % (modes)</span>
                )}
            </dd>
            <dt className="text-slate-500">R(mission)</dt>
            <dd>{r.has_rel ? rPct(r.r_mission) : "no reliability data"}</dd>
            <dt className="text-slate-500">Temperature</dt>
            <dd>
              {r.t_env ? `${r.t_env[0]} to ${r.t_env[1]} °C` : "no prediction"}
              {r.t_margin !== null && ` · margin ${num(r.t_margin, 3)} °C`}
              {r.t_source && (
                <span className="block text-slate-500">
                  {
                    {
                      thermal: "from the thermal network",
                      entered: "entered below",
                      parent: "its parent's",
                    }[r.t_source]
                  }
                  {r.t_board !== null && `; its board's failure rates at ${num(r.t_board, 3)} °C`}
                </span>
              )}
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
            <FieldRows
              specs={specs.filter((f) => shown(f, item) && !(f.key === "duty" && modes.length))}
              values={item}
              onChange={set}
            />
            {g === "Power" && modes.length > 0 && (
              <p className="mt-1 text-slate-500">
                On in{" "}
                {modes
                  .filter((m) => m.on.includes(item.id))
                  .map((m) => m.name)
                  .join(", ") || "no mode"}
                : set on the Mission tab.
              </p>
            )}
            {g === "Temperature" && r?.t_source === "thermal" && (
              <p className="mt-1 text-slate-500">
                A thermal network node stands for it: its predicted range is the network&apos;s, not
                the one entered here.
              </p>
            )}
          </Section>
        ))}
      <Section title="Board">
        <p className="mb-1.5 text-slate-500">
          {r?.n_blocks
            ? `${r.n_blocks} blocks. Their failure rates (at their computed temperatures) count for this item, and so does the power they draw unless Power is set above.`
            : "No board yet: draw this item's electronics on its board and they count for it."}
        </p>
        <button
          className="flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100"
          onClick={() => useView.getState().go(item.id, "board")}
        >
          <CircuitBoard size={13} /> Open its board
        </button>
      </Section>
      {!item.parent && settings}
    </div>
  );
}

/** The lines between the two boxes picked on a diagram: what each carries, its type and its figures. */
export function InterfacePanel({
  schema,
  result,
  container,
}: {
  schema?: Schema;
  result?: SystemResult | null;
  container: string | null;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const key = useSatellite((s) => s.pair);
  const items = itemsOf(project);
  const name = (id: string) => items.find((i) => i.id === id)?.name ?? "?";
  const pair = diagramLines(items, interfacesOf(project), container).pairs.find(
    (p) => p.key === key,
  );
  if (!pair) return <p className="p-3 text-xs text-slate-500">Select a line or a box.</p>;
  const res = new Map(result?.interfaces.map((r) => [r.id, r]));
  const all = schema?.system.interface_fields ?? [];
  const own = schema?.system.interface_type_fields;
  const strip = (id: string) => (id.startsWith("port:") ? id.slice(5) : id);
  return (
    <div className="text-xs">
      <Section title={`${name(strip(pair.a))} - ${name(strip(pair.b))}`}>
        <p className="text-slate-500">
          {pair.lines.length} line{pair.lines.length === 1 ? "" : "s"}. A line drawn deeper inside
          either side shows here between the boxes that hold its ends.
        </p>
      </Section>
      {pair.lines.map((x) => {
        const specs = all.filter(
          (f) => ["type", "label", "notes"].includes(f.key) || own?.[x.type]?.includes(f.key),
        );
        const r = res.get(x.id);
        return (
          <Section
            key={x.id}
            title={lineText(x, r)}
            right={
              <button
                className="rounded p-0.5 text-slate-500 hover:bg-red-50 hover:text-red-700"
                aria-label="Delete line"
                title="Delete this line"
                onClick={() => edit((p) => removeInterface(p, x.id))}
              >
                <Trash2 size={12} />
              </button>
            }
          >
            <p className="mb-1 flex items-center gap-1 text-slate-600">
              <span className={`h-2 w-2 rounded-full ${LINE_DOT[x.type]}`} />
              {name(x.a)} → {name(x.b)}
            </p>
            <FieldRows
              specs={specs}
              values={x}
              onChange={(k, v) => edit((p) => updateInterface(p, x.id, { [k]: v }))}
            />
            {x.type === "power" && r && (
              <p className="mt-1 text-slate-500">
                Carries {num(r.power, 3)} W
                {Number(x.p) ? " (as given)" : ` - what ${name(x.b)} uses`}.
              </p>
            )}
          </Section>
        );
      })}
    </div>
  );
}
