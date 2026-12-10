// Product tree and development models: pure project edits (the roll-ups are grace/system.py's).
import { bitRate, num, text } from "./format";
import { randomId } from "./project";
import type {
  Board,
  InterfaceResult,
  InterfaceType,
  ModelSnapshot,
  Project,
  SystemData,
  SystemInterface,
  SystemItem,
  SystemModel,
} from "./types";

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
const NO_LINES: SystemInterface[] = [];
export const itemsOf = (p: Project): SystemItem[] => p.system?.items ?? NO_ITEMS;
export const modelsOf = (p: Project): SystemModel[] => p.system?.models ?? NO_MODELS;
export const interfacesOf = (p: Project): SystemInterface[] => p.system?.interfaces ?? NO_LINES;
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

/** The tree, depth first, skipping what's inside collapsed items; from ``root`` (and its subtree) if given. */
export function treeRows(
  items: SystemItem[],
  collapsed: ReadonlySet<string> = new Set(),
  root: string | null = null,
): TreeRow[] {
  const kids = childrenOf(items);
  const rows: TreeRow[] = [];
  const push = (item: SystemItem, depth: number) => {
    const hasChildren = (kids.get(item.id) ?? []).length > 0;
    rows.push({ item, depth, hasChildren });
    if (hasChildren && !collapsed.has(item.id)) walk(item.id, depth + 1);
  };
  const walk = (parent: string | null, depth: number) => {
    for (const item of kids.get(parent) ?? []) push(item, depth);
  };
  const top = root === null ? undefined : items.find((i) => i.id === root);
  if (top) push(top, 0);
  else walk(null, 0);
  return rows;
}

/** The only top-level item, if there is just one (the satellite): navigating to "the top" means it. */
export function rootItem(items: SystemItem[]): string | null {
  const top = childrenOf(items).get(null) ?? [];
  return top.length === 1 ? top[0].id : null;
}

/** The item and its parents, outermost first. */
export function ancestors(items: SystemItem[], id: string | null): SystemItem[] {
  const by = new Map(items.map((i) => [i.id, i]));
  const out: SystemItem[] = [];
  for (let i = id ? by.get(id) : undefined; i; i = i.parent ? by.get(i.parent) : undefined) {
    if (out.includes(i)) break; // a loop in bad data
    out.unshift(i);
  }
  return out;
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
  const siblings = childrenOf(items).get(up ? up.id : null) ?? [];
  const item: SystemItem = {
    id,
    parent: up ? up.id : null,
    name: `New ${level}`,
    level,
    discipline: up?.discipline ?? (level === "system" ? "other" : "mechanical"),
    ...gridSpot(siblings.length),
  };
  // the first item of a project that already has a board: the board becomes that item's
  const adopt = !items.length && p.blocks.length > 0 && !p.system?.board_item;
  return [withSystem(p, { items: [...items, item], ...(adopt ? { board_item: id } : {}) }), id];
}

/** Where the n-th item of a diagram goes when it has no place of its own: four to a row. */
export const gridSpot = (n: number) => ({ x: (n % 4) * 300, y: Math.floor(n / 4) * 190 });

export const placeItem = (p: Project, id: string, x: number, y: number): Project =>
  updateItem(p, id, { x: Math.round(x), y: Math.round(y) });

export const updateItem = (p: Project, id: string, patch: Record<string, unknown>): Project =>
  withSystem(p, { items: itemsOf(p).map((i) => (i.id === id ? { ...i, ...patch } : i)) });

export function removeItem(p: Project, id: string): Project {
  const gone = subtreeIds(itemsOf(p), id);
  // a board shown goes with its item: show the project's own again first
  const q = gone.has(p.system?.board_item ?? "") ? showBoard(p, null) : p;
  const mission = q.system?.mission;
  return withSystem(q, {
    // thermal nodes that stood for it stay, standing for nothing; the modes forget it
    items: itemsOf(q)
      .filter((i) => !gone.has(i.id))
      .map((i) =>
        i.thermal?.nodes.some((n) => gone.has(n.item ?? ""))
          ? {
              ...i,
              thermal: {
                ...i.thermal,
                nodes: i.thermal.nodes.map((n) =>
                  gone.has(n.item ?? "") ? { ...n, item: null } : n,
                ),
              },
            }
          : i,
      ),
    interfaces: interfacesOf(q).filter((x) => !gone.has(x.a) && !gone.has(x.b)),
    ...(mission?.modes
      ? {
          mission: {
            ...mission,
            modes: mission.modes.map((m) => ({ ...m, on: m.on.filter((x) => !gone.has(x)) })),
          },
        }
      : {}),
  });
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
      // the board shown is the project's top level: the copy gets its own copy of it
      ...(i.id === p.system?.board_item ? { board: structuredClone(takeBoard(p)) } : {}),
      // its thermal network's nodes stand for the copies
      ...(i.thermal
        ? {
            thermal: {
              ...structuredClone(i.thermal),
              nodes: i.thermal.nodes.map((n) => ({
                ...n,
                item: fresh.get(n.item ?? "") ?? n.item,
              })),
            },
          }
        : {}),
      ...(i.id === id ? { name: `${i.name} copy`, x: (i.x ?? 0) + 40, y: (i.y ?? 0) + 40 } : {}),
    }));
  // and the lines between the items copied
  const lines = interfacesOf(p)
    .filter((x) => inside.has(x.a) && inside.has(x.b))
    .map((x) => ({
      ...x,
      id: randomId(6),
      a: fresh.get(x.a) ?? x.a,
      b: fresh.get(x.b) ?? x.b,
    }));
  return [
    withSystem(p, {
      items: [...items, ...copies],
      interfaces: [...interfacesOf(p), ...lines],
    }),
    fresh.get(id) ?? id,
  ];
}

// -- boards ------------------------------------------------------------------------------------------------

export const EMPTY_BOARD: Board = {
  system_states: [],
  blocks: [],
  connections: [],
  redundancy_groups: [],
  signal_links: [],
};

/** The board the project shows at its top level. */
export const takeBoard = (p: Project): Board => ({
  system_states: p.system_states,
  blocks: p.blocks,
  connections: p.connections,
  redundancy_groups: p.redundancy_groups ?? [],
  signal_links: p.signal_links ?? [],
});

/** The item whose board the project shows (null: the project's own). */
export const boardItem = (p: Project): string | null => p.system?.board_item ?? null;

/** Show an item's board (null: the project's own) in the editor: the board shown goes back into its item
 * (or the project's own place) and the other one comes up to the top level. Nothing is lost either way. */
export function showBoard(p: Project, id: string | null): Project {
  const from = boardItem(p);
  if (from === id || (id !== null && !itemsOf(p).some((i) => i.id === id))) return p;
  const top = takeBoard(p);
  let rootBoard = p.system?.root_board ?? null;
  let next: Board | undefined;
  if (from === null) rootBoard = top;
  if (id === null) {
    next = rootBoard ?? undefined;
    rootBoard = null;
  }
  const items = itemsOf(p).map((i) => {
    if (i.id === from) return { ...i, board: top };
    if (i.id === id) {
      next = i.board;
      const { board: _, ...rest } = i;
      return rest as SystemItem;
    }
    return i;
  });
  return withSystem(
    { ...p, ...(next ?? EMPTY_BOARD) },
    {
      items,
      board_item: id,
      root_board: rootBoard,
    },
  );
}

/** How many blocks an item's board has, wherever it is kept. */
export const boardSize = (p: Project, id: string): number =>
  boardItem(p) === id
    ? p.blocks.length
    : (itemsOf(p).find((i) => i.id === id)?.board?.blocks.length ?? 0);

// -- interfaces ----------------------------------------------------------------------------------------------

export function addInterface(
  p: Project,
  a: string,
  b: string,
  type: InterfaceType,
): [Project, string] {
  const id = randomId(6);
  return [withSystem(p, { interfaces: [...interfacesOf(p), { id, a, b, type, label: "" }] }), id];
}

export const updateInterface = (p: Project, id: string, patch: Record<string, unknown>): Project =>
  withSystem(p, {
    interfaces: interfacesOf(p).map((x) => (x.id === id ? { ...x, ...patch } : x)),
  });

export const removeInterface = (p: Project, id: string): Project =>
  withSystem(p, { interfaces: interfacesOf(p).filter((x) => x.id !== id) });

/** The lines a diagram of ``container`` shows: each joins two of its children (a line deeper inside one is
 * drawn at the child holding it), or one child and an item outside, which shows as a port. Lines are grouped
 * by the pair they join. */
export interface DiagramLines {
  pairs: { key: string; a: string; b: string; lines: SystemInterface[] }[];
  /** items outside the container that lines reach, with the lines */
  ports: Map<string, SystemInterface[]>;
}

export function diagramLines(
  items: SystemItem[],
  lines: SystemInterface[],
  container: string | null,
): DiagramLines {
  const by = new Map(items.map((i) => [i.id, i]));
  // the child of the container an item sits in; null: outside the container; "" the container itself
  const holder = (id: string): string | null => {
    let child: string | null = null;
    for (let i = by.get(id); i; i = i.parent ? by.get(i.parent) : undefined) {
      if (i.id === container) return child ?? "";
      child = i.id;
      if (!i.parent || !by.has(i.parent)) return container === null ? child : null;
    }
    return null;
  };
  const pairs = new Map<string, DiagramLines["pairs"][number]>();
  const ports = new Map<string, SystemInterface[]>();
  for (const x of lines) {
    if (!by.has(x.a) || !by.has(x.b)) continue;
    let a = holder(x.a);
    let b = holder(x.b);
    if (a === null && b === null) continue; // all outside
    if (a === null || b === null) {
      // one end outside: a port, joined to the child inside (or to nothing when it is the container itself)
      const out = a === null ? x.a : x.b;
      ports.set(out, [...(ports.get(out) ?? []), x]);
      if (a === null) a = `port:${x.a}`;
      if (b === null) b = `port:${x.b}`;
    }
    if (a === "" || b === "" || a === b) continue; // inside one child, or to the container itself
    const key = [a, b].sort().join("|");
    const pair = pairs.get(key) ?? { key, a, b, lines: [] };
    pair.lines.push(x);
    pairs.set(key, pair);
  }
  return { pairs: [...pairs.values()], ports };
}

// -- development models -------------------------------------------------------------------------------------

/** What a model keeps: the board shown, the product tree with its boards and the interfaces (settings stay
 * the project's). */
export const takeSnapshot = (p: Project): ModelSnapshot =>
  structuredClone({
    ...takeBoard(p),
    items: itemsOf(p),
    board_item: boardItem(p),
    root_board: p.system?.root_board ?? null,
    interfaces: interfacesOf(p),
  });

const showSnapshot = (p: Project, s: ModelSnapshot): Project => ({
  ...p,
  system_states: s.system_states,
  blocks: s.blocks,
  connections: s.connections,
  redundancy_groups: s.redundancy_groups,
  signal_links: s.signal_links,
  system: {
    ...p.system,
    items: s.items,
    board_item: s.board_item ?? null,
    root_board: s.root_board ?? null,
    interfaces: s.interfaces ?? [],
  },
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

/** The item navigated to: the one asked for if it exists, else the top (the satellite, or null). */
export function currentItem(p: Project, nav: string | null): string | null {
  const items = itemsOf(p);
  return nav !== null && items.some((i) => i.id === nav) ? nav : rootItem(items);
}

export const LINE_TYPES: InterfaceType[] = ["power", "data", "mechanical", "thermal"];
export const LINE_COLOR: Record<InterfaceType, string> = {
  power: "var(--color-amber-500)",
  data: "var(--color-blue-500)",
  mechanical: "var(--color-slate-500)",
  thermal: "var(--color-red-500)",
};
export const LINE_DOT: Record<InterfaceType, string> = {
  power: "bg-amber-500",
  data: "bg-blue-500",
  mechanical: "bg-slate-500",
  thermal: "bg-red-500",
};

/** One line in a few words: what it carries. */
export function lineText(x: SystemInterface, r?: InterfaceResult): string {
  const label = text(x.label);
  const parts: string[] = [label || x.type];
  if (x.type === "power") {
    if (Number(x.v)) parts.push(`${num(Number(x.v))} V`);
    if (r?.power) parts.push(`${num(r.power)} W`);
  } else if (x.type === "data") {
    if (text(x.standard)) parts.push(text(x.standard));
    if (Number(x.rate)) parts.push(bitRate(Number(x.rate)));
  } else if (x.type === "mechanical") {
    if (Number(x.fasteners))
      parts.push(`${Number(x.fasteners)}× ${text(x.fastener) || "fasteners"}`);
  } else if (Number(x.g)) parts.push(`${num(Number(x.g))} W/K`);
  return parts.join(" · ");
}
