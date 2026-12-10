// The thermal discipline's network and the mission's modes: pure project edits (the solving is grace/thermal.py's).
import { randomId } from "./project";
import { childrenOf, itemsOf, updateItem } from "./system";
import type { Mission, MissionMode, Project, ThermalLink, ThermalNet, ThermalNode } from "./types";

const NO_NET: ThermalNet = { nodes: [], links: [] };
const NO_MODES: MissionMode[] = [];

export const netOf = (p: Project, item: string | null): ThermalNet =>
  itemsOf(p).find((i) => i.id === item)?.thermal ?? NO_NET;

const withNet = (p: Project, item: string, fn: (n: ThermalNet) => ThermalNet): Project =>
  updateItem(p, item, { thermal: fn(netOf(p, item)) });

/** A new node on an item's network, standing for ``stands`` (a product-tree item) if given. */
export function addNode(
  p: Project,
  owner: string,
  at: { x: number; y: number },
  patch: Partial<ThermalNode> = {},
): [Project, string] {
  const id = randomId(6);
  const node: ThermalNode = { id, name: "Node", kind: "node", item: null, ...at, ...patch };
  return [withNet(p, owner, (n) => ({ ...n, nodes: [...n.nodes, node] })), id];
}

export const updateNode = (p: Project, owner: string, id: string, patch: Record<string, unknown>) =>
  withNet(p, owner, (n) => ({
    ...n,
    nodes: n.nodes.map((x) => (x.id === id ? { ...x, ...patch } : x)),
  }));

export const placeNode = (p: Project, owner: string, id: string, x: number, y: number) =>
  updateNode(p, owner, id, { x: Math.round(x), y: Math.round(y) });

export const removeNode = (p: Project, owner: string, id: string) =>
  withNet(p, owner, (n) => ({
    nodes: n.nodes.filter((x) => x.id !== id),
    links: n.links.filter((l) => l.a !== id && l.b !== id),
  }));

export function addLink(
  p: Project,
  owner: string,
  a: string,
  b: string,
  kind: ThermalLink["kind"],
): [Project, string] {
  const id = randomId(6);
  const link: ThermalLink = {
    id,
    a,
    b,
    kind,
    label: "",
    ...(kind === "conductive" ? { g: 1.0 } : { gr: 0.05 }),
  };
  return [withNet(p, owner, (n) => ({ ...n, links: [...n.links, link] })), id];
}

export const updateLink = (p: Project, owner: string, id: string, patch: Record<string, unknown>) =>
  withNet(p, owner, (n) => ({
    ...n,
    links: n.links.map((x) => (x.id === id ? { ...x, ...patch } : x)),
  }));

export const removeLink = (p: Project, owner: string, id: string) =>
  withNet(p, owner, (n) => ({ ...n, links: n.links.filter((x) => x.id !== id) }));

/** A node for each item inside ``owner`` that has none yet, laid out as on its diagram; each node's name and
 * item from the product tree. Returns the project unchanged when every child already has one. */
export function nodesForChildren(p: Project, owner: string): Project {
  const net = netOf(p, owner);
  const have = new Set(net.nodes.map((n) => n.item));
  const kids = (childrenOf(itemsOf(p)).get(owner) ?? []).filter((c) => !have.has(c.id));
  if (!kids.length) return p;
  const fresh: ThermalNode[] = kids.map((c, n) => ({
    id: randomId(6),
    name: c.name,
    kind: "node",
    item: c.id,
    x: c.x ?? (n % 4) * 260,
    y: c.y ?? Math.floor(n / 4) * 150,
  }));
  return withNet(p, owner, (n) => ({ ...n, nodes: [...n.nodes, ...fresh] }));
}

// -- the mission ---------------------------------------------------------------------------------------------

export const missionOf = (p: Project): Mission => p.system?.mission ?? {};
export const modesOf = (p: Project): MissionMode[] => p.system?.mission?.modes ?? NO_MODES;

export const updateMission = (p: Project, patch: Record<string, unknown>): Project => ({
  ...p,
  system: { items: [], ...p.system, mission: { ...missionOf(p), ...patch } },
});

const withModes = (p: Project, fn: (m: MissionMode[]) => MissionMode[]) =>
  updateMission(p, { modes: fn(modesOf(p)) });

/** A new mode: everything that uses power is on in it, as in the mode before it if there is one. */
export function addMode(p: Project, users: string[]): [Project, string] {
  const modes = modesOf(p);
  const id = randomId(6);
  const last = modes[modes.length - 1];
  const mode: MissionMode = {
    id,
    name: modes.length ? `Mode ${modes.length + 1}` : "Nominal",
    share: modes.length ? 0 : 1,
    on: last ? [...last.on] : users,
  };
  return [withModes(p, (m) => [...m, mode]), id];
}

export const updateMode = (p: Project, id: string, patch: Partial<MissionMode>) =>
  withModes(p, (ms) => ms.map((m) => (m.id === id ? { ...m, ...patch } : m)));

export const removeMode = (p: Project, id: string) =>
  withModes(p, (ms) => ms.filter((m) => m.id !== id));

export const toggleOn = (p: Project, mode: string, item: string) =>
  withModes(p, (ms) =>
    ms.map((m) =>
      m.id === mode
        ? { ...m, on: m.on.includes(item) ? m.on.filter((x) => x !== item) : [...m.on, item] }
        : m,
    ),
  );
