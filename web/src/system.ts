// Product tree and development models: pure project edits (the roll-ups are grace/system.py's).
import { randomId } from "./project";
import type { ModelSnapshot, Project, SystemData, SystemItem, SystemModel } from "./types";

export const LEVELS = ["system", "subsystem", "assembly", "part"] as const;
const BELOW: Record<string, string> = {
  system: "subsystem",
  subsystem: "assembly",
  assembly: "part",
  part: "part",
};

/** Colour of each discipline: a dot in the tree, a bar in the budgets. */
export const DISCIPLINE_COLOR: Record<string, string> = {
  electronics: "bg-blue-500",
  mechanical: "bg-slate-500",
  optics: "bg-violet-500",
  thermal: "bg-red-500",
  propulsion: "bg-amber-600",
  harness: "bg-amber-400",
  software: "bg-sky-500",
  other: "bg-slate-300",
};

// shared empties, so a store selector reading a project without a product tree returns the same value each time
const NO_ITEMS: SystemItem[] = [];
const NO_MODELS: SystemModel[] = [];
export const itemsOf = (p: Project): SystemItem[] => p.system?.items ?? NO_ITEMS;
export const modelsOf = (p: Project): SystemModel[] => p.system?.models ?? NO_MODELS;
export const activeModel = (p: Project): SystemModel | undefined =>
  modelsOf(p).find((m) => m.id === p.system?.active_model);

export const modelLabel = (m: Pick<SystemModel, "level" | "rev">) =>
  `${m.level}${m.rev.trim() ? ` rev ${m.rev.trim()}` : ""}`;

const withSystem = (p: Project, patch: Partial<SystemData>): Project => ({
  ...p,
  system: { items: [], ...p.system, ...patch },
});

/** Children of each item, in list order; items whose parent is gone count as top level. */
export function childrenOf(items: SystemItem[]): Map<string | null, SystemItem[]> {
  const ids = new Set(items.map((i) => i.id));
  const out = new Map<string | null, SystemItem[]>();
  for (const i of items) {
    const parent = i.parent && ids.has(i.parent) ? i.parent : null;
    out.set(parent, [...(out.get(parent) ?? []), i]);
  }
  return out;
}

export interface TreeRow {
  item: SystemItem;
  depth: number;
  hasChildren: boolean;
}

/** The tree, depth first, skipping what's inside collapsed items. */
export function treeRows(
  items: SystemItem[],
  collapsed: ReadonlySet<string> = new Set(),
): TreeRow[] {
  const kids = childrenOf(items);
  const rows: TreeRow[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const item of kids.get(parent) ?? []) {
      const hasChildren = (kids.get(item.id) ?? []).length > 0;
      rows.push({ item, depth, hasChildren });
      if (hasChildren && !collapsed.has(item.id)) walk(item.id, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}

/** The item and everything inside it. */
export function subtreeIds(items: SystemItem[], id: string): Set<string> {
  const kids = childrenOf(items);
  const out = new Set<string>();
  const walk = (i: string) => {
    out.add(i);
    for (const c of kids.get(i) ?? []) walk(c.id);
  };
  walk(id);
  return out;
}

/** A new item inside ``parent`` (at the top without one): one level down, in the parent's discipline. */
export function addItem(p: Project, parent: string | null): [Project, string] {
  const items = itemsOf(p);
  const up = items.find((i) => i.id === parent);
  const level = up ? BELOW[String(up.level)] : items.length ? "subsystem" : "system";
  const id = randomId(6);
  const item: SystemItem = {
    id,
    parent: up ? up.id : null,
    name: `New ${level}`,
    level,
    discipline: up?.discipline ?? (level === "system" ? "other" : "mechanical"),
  };
  return [withSystem(p, { items: [...items, item] }), id];
}

export const updateItem = (p: Project, id: string, patch: Record<string, unknown>): Project =>
  withSystem(p, { items: itemsOf(p).map((i) => (i.id === id ? { ...i, ...patch } : i)) });

export function removeItem(p: Project, id: string): Project {
  const gone = subtreeIds(itemsOf(p), id);
  return withSystem(p, { items: itemsOf(p).filter((i) => !gone.has(i.id)) });
}

/** Move an item one place up (-1) or down (+1) among its siblings. */
export function moveItem(p: Project, id: string, delta: -1 | 1): Project {
  const items = itemsOf(p);
  const me = items.find((i) => i.id === id);
  if (!me) return p;
  const siblings =
    childrenOf(items).get(me.parent && items.some((i) => i.id === me.parent) ? me.parent : null) ??
    [];
  const at = siblings.indexOf(me);
  const other = siblings[at + delta];
  if (!other) return p;
  const a = items.indexOf(me);
  const b = items.indexOf(other);
  const next = [...items];
  next[a] = other;
  next[b] = me;
  return withSystem(p, { items: next });
}

/** Parents an item may move into: anything but itself and what's inside it. */
export function parentChoices(items: SystemItem[], id: string): SystemItem[] {
  const inside = subtreeIds(items, id);
  return items.filter((i) => !inside.has(i.id));
}

/** A copy of an item and everything inside it, placed beside it. */
export function duplicateItem(p: Project, id: string): [Project, string] {
  const items = itemsOf(p);
  const inside = subtreeIds(items, id);
  const fresh = new Map([...inside].map((i) => [i, randomId(6)]));
  const copies = items
    .filter((i) => inside.has(i.id))
    .map((i) => ({
      ...structuredClone(i),
      id: fresh.get(i.id) ?? i.id,
      parent: i.id === id ? i.parent : (fresh.get(i.parent ?? "") ?? i.parent),
      ...(i.id === id ? { name: `${i.name} copy` } : {}),
    }));
  return [withSystem(p, { items: [...items, ...copies] }), fresh.get(id) ?? id];
}

// -- development models -------------------------------------------------------------------------------------

/** What a model keeps: the power tree and the product tree (settings stay the project's). */
export const takeSnapshot = (p: Project): ModelSnapshot =>
  structuredClone({
    system_states: p.system_states,
    blocks: p.blocks,
    connections: p.connections,
    redundancy_groups: p.redundancy_groups ?? [],
    signal_links: p.signal_links ?? [],
    items: itemsOf(p),
  });

const showSnapshot = (p: Project, s: ModelSnapshot): Project => ({
  ...p,
  system_states: s.system_states,
  blocks: s.blocks,
  connections: s.connections,
  redundancy_groups: s.redundancy_groups,
  signal_links: s.signal_links,
  system: { ...p.system, items: s.items },
});

/** The models with the one shown frozen into its snapshot. */
const frozen = (p: Project): SystemModel[] =>
  modelsOf(p).map((m) =>
    m.id === p.system?.active_model ? { ...m, snapshot: takeSnapshot(p) } : m,
  );

/** The next free revision letter of a model level: A, B, ... Z, AA ... */
export function nextRev(models: SystemModel[], level: string): string {
  const used = new Set(
    models.filter((m) => m.level === level).map((m) => m.rev.trim().toUpperCase()),
  );
  for (let n = 0; ; n++) {
    let s = "";
    for (let k = n; k >= 0; k = Math.floor(k / 26) - 1) s = String.fromCharCode(65 + (k % 26)) + s;
    if (!used.has(s)) return s;
  }
}

/** Start a model (or a new revision) from what is shown now and show it; the model shown before keeps a
 * frozen copy. */
export function newModel(
  p: Project,
  level: string,
  rev = nextRev(modelsOf(p), level),
  notes = "",
): [Project, string] {
  const id = randomId(6);
  const model: SystemModel = { id, level, rev, status: "planned", date: "", notes };
  return [withSystem(p, { models: [...frozen(p), model], active_model: id }), id];
}

/** Show another model: the one shown now is frozen, the other one's copy becomes the project. */
export function switchModel(p: Project, id: string): Project {
  const target = modelsOf(p).find((m) => m.id === id);
  if (!target?.snapshot || id === p.system?.active_model) return p;
  const models = frozen(p).map((m) => (m.id === id ? { ...m, snapshot: undefined } : m));
  return withSystem(showSnapshot(p, target.snapshot), { models, active_model: id });
}

export const updateModel = (p: Project, id: string, patch: Partial<SystemModel>): Project =>
  withSystem(p, { models: modelsOf(p).map((m) => (m.id === id ? { ...m, ...patch } : m)) });

/** Delete a model that isn't shown. */
export const removeModel = (p: Project, id: string): Project =>
  id === p.system?.active_model
    ? p
    : withSystem(p, { models: modelsOf(p).filter((m) => m.id !== id) });
