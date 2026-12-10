// Pure project edits. Mirrors the rules in powertree/model.py so the server never rejects what the UI built.
import { text } from "./format";
import type {
  Block,
  Connection,
  Kind,
  PartTemplate,
  Project,
  BusPlace,
  RedundancyGroup,
  Schema,
  SignalLink,
} from "./types";

export const randomId = (bytes: number) =>
  Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");

export function newProject(): Project {
  return {
    version: 1,
    id: randomId(16),
    settings: {
      ambient_c: 25,
      scenario: "typ",
      source_corner: "typ",
      mission_h: 8760,
      mission_unit: "h",
      thermal_derating: true,
      show_mpn: true,
      active_system_state: null,
    },
    system_states: [],
    blocks: [],
    connections: [],
    redundancy_groups: [],
    signal_links: [],
  };
}

/** Block geometry on the canvas (BlockNode): header height, then one row per port. */
export const BLOCK_HEADER = 30;
export const BLOCK_ROW = 22;
export const BLOCK_WIDTH = 224;

export const nIn = (b: Block) => (b.kind === "source" ? 0 : b.kind === "load" ? b.ports.length : 1);
export const nOut = (b: Block) =>
  b.kind === "load" ? 0 : b.kind === "switch" ? 1 : b.ports.length;
export const inLabel = (b: Block, i: number) =>
  b.kind === "load" ? text(b.ports[i]?.name, `IN${i}`) : "VIN";
export const outLabel = (b: Block, i: number) =>
  b.kind === "switch" ? "VOUT" : text(b.ports[i]?.name, `OUT${i}`);

export function portRedundancy(b: Block, port: number): string {
  if (b.kind === "load") return text(b.ports[port]?.redundancy, "single");
  return text(b.params.vin_redundancy, "single");
}

export function uniqueName(project: Project, base: string): string {
  const taken = new Set(project.blocks.map((b) => b.name));
  let name = base;
  for (let n = 2; taken.has(name); n++) name = `${base}_${n}`;
  return name;
}

export function blockFromTemplate(
  project: Project,
  schema: Schema,
  t: PartTemplate,
  x: number,
  y: number,
): Block {
  const defaults = schema.defaults[t.kind];
  const portDefaults = Object.fromEntries(
    schema.port_fields[t.kind].map((f) => [f.key, f.default]),
  );
  const ports = (t.ports.length ? t.ports : defaults.ports).map((p) => ({
    ...portDefaults,
    ...structuredClone(p),
  }));
  return {
    id: randomId(4),
    kind: t.kind,
    name: uniqueName(project, t.name),
    x: Math.round(x / 20) * 20,
    y: Math.round(y / 20) * 20,
    scale: 1,
    state_overrides: {},
    params: { ...structuredClone(defaults.params), ...structuredClone(t.params) },
    ports,
  };
}

function reaches(project: Project, from: string, to: string): boolean {
  const seen = new Set<string>();
  const stack = [from];
  while (stack.length) {
    const cur = stack.pop()!;
    if (cur === to) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    for (const c of project.connections) if (c.src === cur) stack.push(c.dst);
  }
  return false;
}

/** Why a connection is not allowed, or null if it is (same checks as Project.connect). */
export function connectError(
  project: Project,
  c: Omit<Connection, "priority" | "share">,
): string | null {
  const src = project.blocks.find((b) => b.id === c.src);
  const dst = project.blocks.find((b) => b.id === c.dst);
  if (!src || !dst) return "unknown block";
  if (src.id === dst.id) return "cannot connect a block to itself";
  if (c.src_port < 0 || c.src_port >= nOut(src)) return "source has no such output port";
  if (c.dst_port < 0 || c.dst_port >= nIn(dst)) return "destination has no such input port";
  const existing = project.connections.filter((x) => x.dst === c.dst && x.dst_port === c.dst_port);
  if (existing.some((x) => x.src === c.src && x.src_port === c.src_port))
    return "that output is already connected to this input";
  if (existing.length && portRedundancy(dst, c.dst_port) === "single")
    return "that input is already driven - set a redundancy mode on it to allow more than one";
  if (reaches(project, c.dst, c.src)) return "connection would create a loop";
  return null;
}

export function connect(project: Project, c: Omit<Connection, "priority" | "share">): Project {
  const err = connectError(project, c);
  if (err) throw new Error(err);
  return { ...project, connections: [...project.connections, { ...c, priority: 0, share: 1 }] };
}

export const sameConn = (
  a: Omit<Connection, "priority" | "share">,
  b: Omit<Connection, "priority" | "share">,
) => a.src === b.src && a.src_port === b.src_port && a.dst === b.dst && a.dst_port === b.dst_port;

export function removeBlocks(project: Project, ids: Set<string>): Project {
  return cleanGroups({
    ...project,
    blocks: project.blocks.filter((b) => !ids.has(b.id)),
    connections: project.connections.filter((c) => !ids.has(c.src) && !ids.has(c.dst)),
    signal_links: linksOf(project).filter((l) => !ids.has(l.provider) && !ids.has(l.dependent)),
    link_suggestions: project.link_suggestions?.filter(
      (x) => !ids.has(x.provider) && !ids.has(x.dependent),
    ),
  });
}

// -- signal links: non-power dependencies (mirrors Project.add_signal_link) -----------------------------
export const linksOf = (p: Project) => p.signal_links ?? [];
export const linkEdgeId = (l: SignalLink) => `link:${l.id}`;

/** Why a link can't be drawn, or null. Two blocks have one plain link, but any number of data links (main and
 * redundant SpaceWire, two Ethernet ports) - ``data``: the new one is a data link (model.add_signal_link). */
export function linkError(
  p: Project,
  provider: string,
  dependent: string,
  data = false,
): string | null {
  if (provider === dependent) return "a block can't depend on itself";
  if (!p.blocks.some((b) => b.id === provider) || !p.blocks.some((b) => b.id === dependent))
    return "unknown block";
  const same = linksOf(p).filter((l) => l.provider === provider && l.dependent === dependent);
  if (same.length && !(data && same.every((l) => l.data))) return "these blocks are already linked";
  return null;
}

export function addLink(
  p: Project,
  provider: string,
  dependent: string,
  label = "",
  data = false,
): Project {
  const err = linkError(p, provider, dependent, data);
  if (err) throw new Error(err);
  const link = {
    id: randomId(4),
    provider,
    dependent,
    label: label.trim(),
    ...(data ? { data } : {}),
  };
  return { ...p, signal_links: [...linksOf(p), link] };
}

/** Make the chosen KiCad link suggestions (indices into ``link_suggestions``) links; drops all of them. */
export function acceptSuggestions(p: Project, chosen: Set<number>): Project {
  let out: Project = { ...p, link_suggestions: undefined };
  (p.link_suggestions ?? []).forEach((x, i) => {
    if (chosen.has(i) && !linkError(out, x.provider, x.dependent))
      out = addLink(out, x.provider, x.dependent, x.label);
  });
  return out;
}

export const updateLink = (p: Project, id: string, patch: Partial<SignalLink>): Project => ({
  ...p,
  signal_links: linksOf(p).map((l) => (l.id === id ? { ...l, ...patch } : l)),
});

export const removeLink = (p: Project, id: string): Project => ({
  ...p,
  signal_links: linksOf(p).filter((l) => l.id !== id),
});

// -- redundancy groups (mirrors Project.add_redundancy_group / clean_redundancy_groups) ---------------------
export const groupsOf = (p: Project) => p.redundancy_groups ?? [];

/** The group (and branch index) a block belongs to. */
export function groupOf(p: Project, id: string): { group: RedundancyGroup; branch: number } | null {
  for (const group of groupsOf(p)) {
    const branch = group.branches.findIndex((br) => br.includes(id));
    if (branch >= 0) return { group, branch };
  }
  return null;
}

/** Split a selection into parallel branches: the blocks connected by wires inside the selection form one branch.
 * Branches come out top to bottom on the canvas. */
export function splitBranches(p: Project, ids: string[]): string[][] {
  const inSel = new Set(ids);
  const parent = new Map(ids.map((id) => [id, id]));
  const find = (x: string): string => {
    while (parent.get(x) !== x) x = parent.get(x)!;
    return x;
  };
  for (const c of p.connections)
    if (inSel.has(c.src) && inSel.has(c.dst)) parent.set(find(c.src), find(c.dst));
  // a block a branch needs a signal from (e.g. its own oscillator) belongs to that branch
  for (const l of linksOf(p))
    if (inSel.has(l.provider) && inSel.has(l.dependent))
      parent.set(find(l.provider), find(l.dependent));
  const by = new Map<string, string[]>();
  for (const id of ids) by.set(find(id), [...(by.get(find(id)) ?? []), id]);
  const pos = new Map(p.blocks.map((b) => [b.id, b]));
  const top = (br: string[]) => Math.min(...br.map((id) => pos.get(id)?.y ?? 0));
  // order a branch along the power flow (upstream first), then left to right
  const depth = new Map<string, number>();
  const depthOf = (id: string, seen = new Set<string>()): number => {
    if (depth.has(id)) return depth.get(id)!;
    if (seen.has(id)) return 0;
    seen.add(id);
    const ups = p.connections
      .filter((c) => c.dst === id && inSel.has(c.src))
      .map((c) => depthOf(c.src, seen) + 1);
    const d = Math.max(0, ...ups);
    depth.set(id, d);
    return d;
  };
  const order = (a: string, b: string) =>
    depthOf(a) - depthOf(b) || (pos.get(a)?.x ?? 0) - (pos.get(b)?.x ?? 0);
  return [...by.values()].map((br) => br.sort(order)).sort((a, b) => top(a) - top(b));
}

function cleanGroups(p: Project): Project {
  const known = new Set(p.blocks.map((b) => b.id));
  const seen = new Set<string>();
  const groups: RedundancyGroup[] = [];
  for (const g of groupsOf(p)) {
    const branches = g.branches
      .map((br) => br.filter((id) => known.has(id) && !seen.has(id)))
      .filter((br) => br.length);
    branches.flat().forEach((id) => seen.add(id));
    if (branches.length >= 2)
      groups.push({ ...g, branches, k: Math.min(Math.max(g.k, 1), branches.length) });
  }
  return { ...p, redundancy_groups: groups };
}

export function addGroup(
  p: Project,
  branches: string[][],
  opts: { name: string; k: number; mode: RedundancyGroup["mode"] },
): Project {
  const taken = new Set(groupsOf(p).flatMap((g) => g.branches.flat()));
  if (branches.flat().some((id) => taken.has(id)))
    throw new Error("a block can be in only one redundancy group");
  if (branches.filter((b) => b.length).length < 2)
    throw new Error("a redundancy group needs at least two branches");
  const g: RedundancyGroup = {
    id: randomId(4),
    name: opts.name.trim() || `Redundant group ${groupsOf(p).length + 1}`,
    mode: opts.mode,
    k: opts.k,
    branches,
  };
  return cleanGroups({ ...p, redundancy_groups: [...groupsOf(p), g] });
}

export function updateGroup(
  p: Project,
  id: string,
  patch: Partial<Omit<RedundancyGroup, "id">>,
): Project {
  const out = cleanGroups({
    ...p,
    redundancy_groups: groupsOf(p).map((g) => (g.id === id ? { ...g, ...patch } : g)),
  });
  const g = groupsOf(out).find((x) => x.id === id);
  return patch.mode && g ? syncInputModes(out, g) : out;
}

/** How an input fed by a group's branches in parallel shares them: active - every branch carries part of the
 * load; standby - the first-wired one carries it all and the others are spares. */
const inputMode = (m: RedundancyGroup["mode"]) => (m === "active" ? "hot_shared" : "cold_standby");

function setInputMode(p: Project, dst: string, port: number, mode: string): Project {
  return updateBlock(p, dst, (b) =>
    b.kind === "load"
      ? { ...b, ports: b.ports.map((q, i) => (i === port ? { ...q, redundancy: mode } : q)) }
      : { ...b, params: { ...b.params, vin_redundancy: mode } },
  );
}

/** Keep the inputs a group feeds in parallel (every wire into them from a different branch) on the group's
 * mode, so switching a group to standby stops its spares sharing the load. */
function syncInputModes(p: Project, g: RedundancyGroup): Project {
  const branchOf = new Map(g.branches.flatMap((br, i) => br.map((id) => [id, i] as const)));
  let out = p;
  const done = new Set<string>();
  for (const c of p.connections) {
    const key = `${c.dst}:${c.dst_port}`;
    if (done.has(key) || branchOf.has(c.dst)) continue;
    done.add(key);
    const into = p.connections.filter((x) => x.dst === c.dst && x.dst_port === c.dst_port);
    const branches = new Set(into.map((x) => branchOf.get(x.src)));
    if (into.length < 2 || branches.has(undefined) || branches.size !== into.length) continue;
    const dst = p.blocks.find((b) => b.id === c.dst);
    if (dst && portRedundancy(dst, c.dst_port) !== "single")
      out = setInputMode(out, c.dst, c.dst_port, inputMode(g.mode));
  }
  return out;
}

/** Shortest bus bar: room for every branch wire coming in. */
export const minBarHeight = (count: number) => Math.max(24, count * 12);

/** Move a group's bus bar to ``offset`` from its automatic place, optionally with its own length ``h`` (null
 * puts it back, at its automatic length). */
export function setBusOffset(
  p: Project,
  groupId: string,
  key: string,
  offset: BusPlace | null,
): Project {
  return {
    ...p,
    redundancy_groups: groupsOf(p).map((g) => {
      if (g.id !== groupId) return g;
      const { [key]: _old, ...rest } = g.bus_offsets ?? {};
      void _old;
      return { ...g, bus_offsets: offset ? { ...rest, [key]: offset } : rest };
    }),
  };
}

export const removeGroup = (p: Project, id: string): Project => ({
  ...p,
  redundancy_groups: groupsOf(p).filter((g) => g.id !== id),
});

/** Where a group's branches hand power on: wires from a branch block to a block outside the group. */
export function groupExits(p: Project, g: RedundancyGroup): Connection[][] {
  const members = new Set(g.branches.flat());
  return g.branches.map((br) =>
    p.connections.filter((c) => br.includes(c.src) && !members.has(c.dst)),
  );
}

/** A group's branches feeding the same inputs in parallel, drawn as one junction at the group's edge: a short
 * wire from each branch output into it, one wire out per input (the connections underneath are unchanged). */
export interface Bus {
  id: string;
  /** the branch outputs it joins: stable while the wiring is, so a moved bar stays where it was put */
  key: string;
  group: string;
  sources: { src: string; src_port: number }[]; // one output per branch
  targets: { dst: string; dst_port: number }[];
  conns: Connection[];
}

export function groupBuses(p: Project): Bus[] {
  const buses: Bus[] = [];
  for (const g of groupsOf(p)) {
    const branchOf = new Map(g.branches.flatMap((br, i) => br.map((id) => [id, i] as const)));
    const byKey = new Map<string, Bus>();
    const seen = new Set<string>();
    for (const c of p.connections) {
      const port = `${c.dst}:${c.dst_port}`;
      if (seen.has(port) || branchOf.has(c.dst) || !branchOf.has(c.src)) continue;
      seen.add(port);
      const into = p.connections.filter((x) => x.dst === c.dst && x.dst_port === c.dst_port);
      const branches = new Set(into.map((x) => branchOf.get(x.src)));
      // every wire into it from a different branch of this group, and at least two of them
      if (into.length < 2 || branches.has(undefined) || branches.size !== into.length) continue;
      const sources = into
        .map((x) => ({ src: x.src, src_port: x.src_port }))
        .sort((a, b) => branchOf.get(a.src)! - branchOf.get(b.src)!);
      const key = sources.map((x) => `${x.src}:${x.src_port}`).join("|");
      const bus = byKey.get(key) ?? {
        id: `bus:${g.id}:${byKey.size}`,
        key,
        group: g.id,
        sources,
        targets: [],
        conns: [],
      };
      byKey.set(key, bus);
      bus.targets.push({ dst: c.dst, dst_port: c.dst_port });
      bus.conns.push(...into);
    }
    buses.push(...byKey.values());
  }
  return buses;
}

/** Output voltage of a port, where the block sets one (a switch passes its input on). */
function outVoltage(b: Block, port: number): number | undefined {
  const q = b.ports[port];
  if (b.kind === "regulator") return Number(q?.vout);
  if (b.kind === "source")
    return Number(q?.regulation === "uncontrolled" ? (q?.v_typ ?? q?.v) : q?.v);
  return undefined;
}

/** The output in another branch that matches ``b``'s port ``port``: same kind and voltage, the same port
 * number preferred. */
function counterpart(
  p: Project,
  branch: string[],
  b: Block,
  port: number,
): { id: string; port: number } | null {
  const v = outVoltage(b, port);
  const same = (x: Block, j: number) =>
    v === undefined || Math.abs((outVoltage(x, j) ?? NaN) - v) < 1e-9;
  for (const id of branch) {
    const x = p.blocks.find((y) => y.id === id);
    if (!x || x.kind !== b.kind) continue;
    if (port < nOut(x) && same(x, port)) return { id, port };
    for (let j = 0; j < nOut(x); j++) if (same(x, j)) return { id, port: j };
  }
  return null;
}

/** Wire a redundancy group's branches in parallel: every input one branch feeds outside the group gets the
 * matching output of each other branch too, with its redundancy mode set from the group's (active: the
 * branches share the load; standby: the first-wired one runs, the others are spares in branch order). */
/** A wire dragged from a bus bar: every branch output it joins feeds ``dst``'s input ``dst_port``, which takes
 * the group's redundancy mode (as Wire in parallel does). Throws with the reason when it can't be wired. */
export function connectBus(p: Project, bus: Bus, dst: string, dst_port: number): Project {
  const g = groupsOf(p).find((x) => x.id === bus.group);
  if (!g) throw new Error("no such redundancy group");
  if (g.branches.some((br) => br.includes(dst)))
    throw new Error("the bus feeds blocks outside its redundancy group");
  let out = setInputMode(p, dst, dst_port, inputMode(g.mode));
  // the order the bus already uses (who runs, who is the spare), so every input it feeds agrees
  const rank = (s: Bus["sources"][number]) =>
    Math.min(
      ...bus.conns
        .filter((c) => c.src === s.src && c.src_port === s.src_port)
        .map((c) => c.priority),
    );
  for (const s of [...bus.sources].sort((a, b) => rank(a) - rank(b))) {
    const wire = { src: s.src, src_port: s.src_port, dst, dst_port };
    if (out.connections.some((x) => sameConn(x, wire))) continue;
    const err = connectError(out, wire);
    if (err) throw new Error(err);
    const into = out.connections.filter((x) => x.dst === dst && x.dst_port === dst_port);
    const priority = Math.max(-1, ...into.map((x) => x.priority)) + 1; // branch order: the first runs
    out = { ...out, connections: [...out.connections, { ...wire, priority, share: 1 }] };
  }
  return out;
}

export function wireParallel(
  p: Project,
  groupId: string,
): { project: Project; added: number; problems: string[] } {
  const g = groupsOf(p).find((x) => x.id === groupId);
  if (!g) return { project: p, added: 0, problems: ["no such group"] };
  const mode = inputMode(g.mode);
  const byId = new Map(p.blocks.map((b) => [b.id, b]));
  const name = (id: string) => byId.get(id)?.name ?? id;
  let out = p;
  let added = 0;
  const problems: string[] = [];
  const targets = new Map<string, Connection>(); // dst:port -> one wire that feeds it from the group
  groupExits(p, g).forEach((exits) =>
    exits.forEach(
      (c) => targets.has(`${c.dst}:${c.dst_port}`) || targets.set(`${c.dst}:${c.dst_port}`, c),
    ),
  );
  for (const c of targets.values()) {
    const src = byId.get(c.src)!;
    const dst = byId.get(c.dst)!;
    const label = `${name(c.dst)} ${inLabel(dst, c.dst_port)}`;
    // the input takes several sources: set its mode (a load per rail, other blocks on VIN)
    out = setInputMode(out, dst.id, c.dst_port, mode);
    g.branches.forEach((br, i) => {
      const feeding = out.connections.filter(
        (x) => x.dst === c.dst && x.dst_port === c.dst_port && br.includes(x.src),
      );
      if (feeding.length) return; // this branch already feeds it
      const twin = counterpart(out, br, src, c.src_port);
      if (!twin) {
        const v = outVoltage(src, c.src_port);
        problems.push(
          `branch ${i + 1} has no ${src.kind}${v === undefined ? "" : ` ${v} V`} output for ${label}`,
        );
        return;
      }
      const wire = { src: twin.id, src_port: twin.port, dst: c.dst, dst_port: c.dst_port };
      const err = connectError(out, wire);
      if (err) return void problems.push(`${name(twin.id)} -> ${label}: ${err}`);
      const next =
        Math.max(
          -1,
          ...out.connections
            .filter((x) => x.dst === c.dst && x.dst_port === c.dst_port)
            .map((x) => x.priority),
        ) + 1;
      out = { ...out, connections: [...out.connections, { ...wire, priority: next, share: 1 }] };
      added++;
    });
  }
  if (!targets.size) problems.push("no branch feeds anything outside the group yet");
  return { project: out, added, problems };
}

export function updateBlock(project: Project, id: string, fn: (b: Block) => Block): Project {
  return { ...project, blocks: project.blocks.map((b) => (b.id === id ? fn(b) : b)) };
}

/** Replace a processor's pipeline stages. ``moved[i]`` is where old stage i went (its new index, or null if it
 * was removed; omit it when only fields changed). A data link carrying "the data after stage k" follows that
 * stage to its new place; if the stage is gone it carries the data after the stage before it (or the raw input).
 * The older compression / overhead fields are cleared: the stages replace them. */
export function setStages(
  project: Project,
  id: string,
  stages: Record<string, unknown>[],
  moved?: (number | null)[],
): Project {
  // every function keeps an id (routes and links refer to it); a new one gets a fresh id
  const withIds = stages.map((x) => (x.id ? x : { ...x, id: randomId(3) }));
  const ids = new Set(withIds.map((x) => String(x.id)));
  const before = project.blocks.find((x) => x.id === id);
  const routes = before ? routesOf(before.params) : { routes: [], explicit: false };
  let p = updateBlock(project, id, (b) => ({
    ...b,
    params: {
      ...b.params,
      data_stages: withIds,
      // explicit routes keep only those between functions still there; a chain stays a chain (list order)
      ...(routes.explicit
        ? { data_routes: routes.routes.filter((r) => ids.has(r.from) && ids.has(r.to)) }
        : {}),
      compression: 1,
      proc_overhead: 0,
      comp_rate: 0,
      comp_ram: 0,
    },
  }));
  // links that started or ended on a function that is gone attach to the processor itself
  for (const l of linksOf(p)) {
    const gone = {
      ...(l.provider === id && l.src_fn && !ids.has(l.src_fn) ? { src_fn: undefined } : {}),
      ...(l.dependent === id && l.dst_fn && !ids.has(l.dst_fn) ? { dst_fn: undefined } : {}),
    };
    if (Object.keys(gone).length) p = updateLink(p, l.id, gone);
  }
  if (!moved) return p;
  const after = (k: number): SignalLink["payload"] => {
    // the stage whose output a link took (1-based k), or failing that the nearest one before it that survives
    for (let old = k - 1; old >= 0; old--) {
      const now = moved[old];
      if (now !== null && now !== undefined) return `stage:${now + 1}`;
    }
    return "raw";
  };
  for (const l of linksOf(p)) {
    const m = /^stage:(\d+)$/.exec(String(l.payload ?? ""));
    if (l.provider === id && m) p = updateLink(p, l.id, { payload: after(Number(m[1])) });
  }
  return p;
}

// -- functions inside a processor (datarate.stages / routes) -------------------------------------------------
type Stage = Record<string, unknown> & { id: string };
export interface Route {
  from: string;
  to: string;
  share?: number;
}

/** A processor's functions, each with its id ("s<n>" for ones saved without), as datarate.stages. Files from
 * before functions keep their compression / overhead fields: they become one or two functions. */
export function stagesOf(params: Record<string, unknown>): Stage[] {
  if (Array.isArray(params.data_stages))
    return (params.data_stages as Record<string, unknown>[]).map((x, k) => ({
      ...x,
      id: typeof x.id === "string" && x.id ? x.id : `s${k + 1}`,
    }));
  const out: Record<string, unknown>[] = [];
  const comp = Number(params.compression ?? 1);
  if (comp > 1 || Number(params.comp_rate ?? 0) > 0)
    out.push({
      name: "Compression",
      kind: "reduce",
      ratio: Math.max(comp, 1),
      core_rate: Number(params.comp_rate ?? 0),
      core_ram: Number(params.comp_ram ?? 0),
    });
  if (Number(params.proc_overhead ?? 0) > 0)
    out.push({ name: "Packetisation", kind: "add", pct: Number(params.proc_overhead) });
  return out.map((x, k) => ({ ...x, id: `s${k + 1}` }));
}

/** The routes between a processor's functions: its own, or (none set) a chain in list order. */
export function routesOf(params: Record<string, unknown>): { routes: Route[]; explicit: boolean } {
  const ids = stagesOf(params).map((x) => x.id);
  if (Array.isArray(params.data_routes))
    return {
      explicit: true,
      routes: (params.data_routes as Route[]).filter(
        (r) => ids.includes(r.from) && ids.includes(r.to) && r.from !== r.to,
      ),
    };
  return { explicit: false, routes: ids.slice(1).map((to, i) => ({ from: ids[i], to })) };
}

// interface named in a function's or block's name -> link standard (first match wins)
const NAMED_STANDARDS: [RegExp, string][] = [
  [/100 ?g(be|bit)?\b.*(eth|mac)|(eth|mac).*100 ?g\b/i, "Ethernet 100G"],
  [/25 ?g(be|bit)?\b.*(eth|mac)|(eth|mac).*25 ?g\b/i, "Ethernet 25G"],
  [/\b10 ?g(be|bit|base)?|xfi|sfi\b/i, "Ethernet 10G"],
  [/2\.5 ?g(be|bit|base)?/i, "Ethernet 2.5G"],
  [/\b100 ?m(bit)?\b.*eth|eth.*\b100 ?m\b|100base/i, "Ethernet 100M"],
  [/10base-?t1s|\bt1s\b/i, "Ethernet 10M (T1S)"],
  [/ethernet|\b1 ?g(be|bit)?\b|sgmii|rgmii|\bphy\b|\bmac\b/i, "Ethernet 1G"],
  [/spacefibre/i, "SpaceFibre"],
  [/spacewire|\bspw\b/i, "SpaceWire"],
  [/quad ?spi|\bqspi\b/i, "Quad SPI"],
  [/octal ?spi|\bospi\b|\bxspi\b/i, "Octal SPI"],
  [/selectmap/i, "SelectMAP"],
  [/\bbpi\b/i, "Parallel NOR (BPI)"],
  [/\bspi\b/i, "SPI"],
  [/\bi2c\b|\biic\b/i, "I2C"],
  [/rs-?4(22|85)/i, "RS-422/485"],
  [/\buart\b|rs-?232/i, "UART"],
  [/can ?fd/i, "CAN FD"],
  [/\bcan\b/i, "CAN 2.0"],
  [/1553/i, "MIL-STD-1553B"],
  [/jesd ?204 ?c/i, "JESD204C"],
  [/jesd/i, "JESD204B"],
  [/camera ?link/i, "Camera Link"],
  [/coaxpress|\bcxp\b/i, "CoaXPress"],
  [/mipi|csi-?2/i, "MIPI CSI-2 (D-PHY)"],
  [/pcie/i, "PCIe Gen3"],
  [/usb ?3/i, "USB 3.x"],
  [/\busb\b/i, "USB 2.0"],
  [/aurora|64b\/66b/i, "SERDES 64b/66b"],
  [/tlk ?2711|wizardlink/i, "WizardLink / TLK2711"],
  [/serdes/i, "SERDES 8b/10b"],
  [/lvds/i, "LVDS (raw)"],
];

/** The standard a name points to ("10G Ethernet MAC" -> Ethernet 10G, "HK SPI master" -> SPI), or null. */
export function namedStandard(name: string): string | null {
  return NAMED_STANDARDS.find(([re]) => re.test(name))?.[1] ?? null;
}

/** The interface a new data link most likely uses, from what it joins: a memory / NAND bus to a memory or
 * storage; else what the function at either end is called (10G Ethernet MAC, SpaceWire codec, SPI master);
 * else what the other links into the same block use (a second OBC to the same transmitter); else what the rest
 * of a relay's chain uses (a PHY between an Ethernet MAC and the OBC); else Quad SPI to a configuration memory,
 * SPI into an ADC or a sensor; else what the blocks are called; else SpaceWire. */
export function suggestStandard(
  p: Project,
  a: { block: string; fn?: string },
  b: { block: string; fn?: string },
): string {
  const block = (id: string) => p.blocks.find((x) => x.id === id);
  const src = block(a.block);
  const dst = block(b.block);
  const role = (x: Block | undefined) => text(x?.params.data_role, "none");
  if ([role(src), role(dst)].some((r) => r === "memory" || r === "storage"))
    return "Memory / NAND bus";
  const fnName = (x: Block | undefined, fn?: string) =>
    x && fn ? text(stagesOf(x.params).find((s) => s.id === fn)?.name) : "";
  for (const n of [fnName(src, a.fn), fnName(dst, b.fn)]) {
    const std = n && namedStandard(n);
    if (std) return std;
  }
  // what other data links use - control lines (SPI, a SpaceWire command line) say nothing about a data link
  const data = linksOf(p).filter((l) => l.data && l.standard && !isControlLine(p, l));
  const common = (ls: SignalLink[]) => {
    const count = new Map<string, number>();
    for (const l of ls) count.set(l.standard!, (count.get(l.standard!) ?? 0) + 1);
    return [...count].sort((x, y) => y[1] - x[1])[0]?.[0] ?? null;
  };
  if (role(dst) !== "processor") {
    const into = common(data.filter((l) => l.dependent === b.block));
    if (into) return into;
  }
  for (const [x, id] of [
    [src, a.block],
    [dst, b.block],
  ] as const) {
    if (role(x) !== "none") continue;
    const chain = common(data.filter((l) => l.provider === id || l.dependent === id));
    if (chain) return chain;
  }
  if (role(src) === "config" || role(dst) === "config") return "Quad SPI";
  if (role(dst) === "producer") return "SPI";
  // out of something that makes data: what its channels usually come over
  if (role(src) === "producer") {
    const kinds = ((src!.params.data_channels as { type?: string }[] | undefined) ?? []).map(
      (c) => c.type ?? "image",
    );
    if (kinds.includes("samples")) return "LVDS (raw)";
    if (kinds.includes("frame")) return "Camera Link";
    if (kinds.includes("image")) return "SERDES 8b/10b";
  }
  for (const x of [src, dst]) {
    const std = x && namedStandard(`${x.name} ${text(x.params.mpn)}`);
    if (std) return std;
  }
  return "SpaceWire";
}

// standards whose capacity grows with lanes (a new link gets enough of them for what flows on it)
const LANED = new Set([
  "LVDS (raw)",
  "SERDES 8b/10b",
  "SERDES 64b/66b",
  "JESD204B",
  "JESD204C",
  "WizardLink / TLK2711",
  "MIPI CSI-2 (D-PHY)",
  "SpaceFibre",
  "CoaXPress",
  "PCIe Gen3",
  "Parallel bus",
]);

/** Lanes a new link needs to carry ``rate`` bit/s with ``margin`` to spare (null: the standard has no lanes to
 * add, or one is enough). */
export function lanesFor(
  standard: string,
  laneRate: number,
  efficiency: number,
  rate: number,
  margin = 0.8,
): number | null {
  if (!LANED.has(standard) || !(laneRate > 0) || !(efficiency > 0) || !(rate > 0)) return null;
  const n = Math.ceil(rate / (laneRate * efficiency * margin) - 1e-9);
  return n > 1 ? n : null;
}

/** A data link the other way round: its ends and the functions on them swap (two-way stays only into a memory
 * or storage). */
export function reverseLink(p: Project, id: string): Project {
  const l = linksOf(p).find((x) => x.id === id);
  if (!l) return p;
  const to = p.blocks.find((b) => b.id === l.provider);
  const buffer = ["memory", "storage"].includes(String(to?.params.data_role));
  return {
    ...p,
    signal_links: linksOf(p).map((x) =>
      x.id !== id
        ? x
        : {
            ...x,
            provider: l.dependent,
            dependent: l.provider,
            src_fn: l.dst_fn,
            dst_fn: l.src_fn,
            read_back: buffer ? l.read_back : undefined,
          },
    ),
  };
}

/** Whether a data link is a control line - its own traffic only, not the data (as datarate._payload): set so,
 * or "auto" into an ADC / a sensor, to or from a configuration memory, or on a control function. */
export function isControlLine(p: Project, l: SignalLink): boolean {
  const pay = l.payload ?? "auto";
  if (pay === "none") return true;
  if (pay !== "auto") return false;
  const block = (id: string) => p.blocks.find((b) => b.id === id);
  const src = block(l.provider);
  const dst = block(l.dependent);
  const kind = (b: Block | undefined, fn: string | undefined) =>
    b?.params.data_role === "processor" && fn
      ? stagesOf(b.params).find((x) => x.id === fn)?.kind
      : undefined;
  return (
    ["producer", "config"].includes(String(dst?.params.data_role)) ||
    src?.params.data_role === "config" ||
    kind(src, l.src_fn) === "control" ||
    kind(dst, l.dst_fn) === "control"
  );
}

/** The canvas node of a function inside a processor, and back. */
export const fnNodeId = (block: string, fn: string) => `${block}::${fn}`;
export function parseFnNode(id: string): { block: string; fn: string } | null {
  const i = id.indexOf("::");
  return i > 0 ? { block: id.slice(0, i), fn: id.slice(i + 2) } : null;
}

const setParams = (p: Project, id: string, patch: Record<string, unknown>) =>
  updateBlock(p, id, (b) => ({ ...b, params: { ...b.params, ...patch } }));

/** The block's functions written with their ids and its routes made explicit, so a change keeps meaning. */
function pinned(b: Block) {
  return { data_stages: stagesOf(b.params), data_routes: routesOf(b.params).routes };
}

/** Route data from one function to another inside a processor. */
export function addRoute(p: Project, block: string, from: string, to: string): Project {
  const b = p.blocks.find((x) => x.id === block);
  if (!b || from === to) return p;
  const { data_stages, data_routes } = pinned(b);
  if (data_routes.some((r) => r.from === from && r.to === to)) return p;
  return setParams(p, block, { data_stages, data_routes: [...data_routes, { from, to }] });
}

export function removeRoute(p: Project, block: string, from: string, to: string): Project {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return p;
  const { data_stages, data_routes } = pinned(b);
  return setParams(p, block, {
    data_stages,
    data_routes: data_routes.filter((r) => !(r.from === from && r.to === to)),
  });
}

/** Change one route's share of what leaves its function (0..1). */
export function setRouteShare(
  p: Project,
  block: string,
  from: string,
  to: string,
  share: number,
): Project {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return p;
  const { data_stages, data_routes } = pinned(b);
  return setParams(p, block, {
    data_stages,
    data_routes: data_routes.map((r) => (r.from === from && r.to === to ? { ...r, share } : r)),
  });
}

/** Change a function's fields, or where it sits inside its processor (x, y). */
export function updateStage(
  p: Project,
  block: string,
  fn: string,
  patch: Record<string, unknown>,
): Project {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return p;
  const { data_stages, data_routes } = pinned(b);
  return setParams(p, block, {
    data_stages: data_stages.map((x) => (x.id === fn ? { ...x, ...patch } : x)),
    data_routes,
  });
}

/** Add a function to a processor; it starts unconnected (draw its routes and links). */
export function addStage(
  p: Project,
  block: string,
  stage: Record<string, unknown>,
): { project: Project; id: string } {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return { project: p, id: "" };
  const id = randomId(3);
  const { data_stages, data_routes } = pinned(b);
  return {
    id,
    project: setParams(p, block, { data_stages: [...data_stages, { ...stage, id }], data_routes }),
  };
}

/** Copies of some functions (as stagesOf gives them), and the routes between them. */
export interface FnClip {
  stages: Stage[];
  routes: Route[];
}

export function copyFunctions(p: Project, block: string, fns: string[]): FnClip | null {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return null;
  const stages = stagesOf(b.params).filter((x) => fns.includes(x.id));
  if (!stages.length) return null;
  const ids = new Set(stages.map((x) => x.id));
  return {
    stages,
    routes: routesOf(b.params).routes.filter((r) => ids.has(r.from) && ids.has(r.to)),
  };
}

/** Paste copied functions into a processor: new ids, "(copy)" names, the routes between them kept, nothing
 * else wired - connect each copy to its own RAM, NAND, ... as you like. A function placed by hand lands a
 * step down and right of the original; the others join the end of the row. */
export function pasteFunctions(
  p: Project,
  block: string,
  clip: FnClip,
  offset = 24,
): { project: Project; ids: string[] } {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return { project: p, ids: [] };
  const { data_stages, data_routes } = pinned(b);
  const names = new Set(data_stages.map((x) => text(x.name, x.id)));
  const fresh = new Map(clip.stages.map((x) => [x.id, randomId(3)]));
  const copies = clip.stages.map((x) => {
    const base = text(x.name, x.id).replace(/ \(copy( \d+)?\)$/, "");
    let name = `${base} (copy)`;
    for (let k = 2; names.has(name); k++) name = `${base} (copy ${k})`;
    names.add(name);
    const placed = typeof x.x === "number" && typeof x.y === "number";
    return {
      ...x,
      id: fresh.get(x.id)!,
      name,
      x: placed ? (x.x as number) + offset : undefined,
      y: placed ? (x.y as number) + offset : undefined,
    };
  });
  const routes = clip.routes.map((r) => ({ ...r, from: fresh.get(r.from)!, to: fresh.get(r.to)! }));
  return {
    ids: copies.map((x) => x.id),
    project: setParams(p, block, {
      data_stages: [...data_stages, ...copies],
      data_routes: [...data_routes, ...routes],
    }),
  };
}

/** Remove a function: its routes go, and data links that started or ended on it attach to the processor. */
export function removeStage(p: Project, block: string, fn: string): Project {
  const b = p.blocks.find((x) => x.id === block);
  if (!b) return p;
  return setStages(
    setParams(p, block, pinned(b)),
    block,
    stagesOf(b.params).filter((x) => x.id !== fn),
  );
}

/** Replace a block's ports, dropping connections to ports that no longer exist (Project.set_ports). */
export function setPorts(project: Project, id: string, ports: Block["ports"]): Project {
  const p = updateBlock(project, id, (b) => ({ ...b, ports }));
  const b = p.blocks.find((x) => x.id === id)!;
  return {
    ...p,
    connections: p.connections.filter(
      (c) => !((c.src === id && c.src_port >= nOut(b)) || (c.dst === id && c.dst_port >= nIn(b))),
    ),
  };
}

/** Reorder (or drop) a block's rails: ``order[k]`` is the old index of the rail that goes to place ``k``; a
 * rail left out is removed with its wires. Wires follow their rails (Project.move_port / remove_port). */
export function reorderPorts(project: Project, id: string, order: number[]): Project {
  const b = project.blocks.find((x) => x.id === id);
  if (!b) return project;
  const now = new Map(order.map((old, k) => [old, k]));
  const inputs = b.kind === "load"; // a load's ports are its inputs; everyone else's are outputs
  return {
    ...project,
    blocks: project.blocks.map((x) =>
      x.id === id ? { ...x, ports: order.map((o) => b.ports[o]) } : x,
    ),
    connections: project.connections.flatMap((c) => {
      const mine = inputs ? c.dst === id : c.src === id;
      if (!mine) return [c];
      const k = now.get(inputs ? c.dst_port : c.src_port);
      if (k === undefined) return [];
      return [inputs ? { ...c, dst_port: k } : { ...c, src_port: k }];
    }),
  };
}

/** Move rail ``from`` to place ``to`` (the others shift up or down). */
export function movePort(project: Project, id: string, from: number, to: number): Project {
  const b = project.blocks.find((x) => x.id === id);
  if (!b || from === to || to < 0 || to >= b.ports.length) return project;
  const order = b.ports.map((_, i) => i);
  order.splice(to, 0, ...order.splice(from, 1));
  return reorderPorts(project, id, order);
}

/** Same part number = same reliability data (Project.push_part_reliability), unless the block opted out. */
export const PART_REL_KEYS = [
  "rel_unit",
  "rel_value",
  "rel_source",
  "t_ref",
  "ea",
  "failure_modes",
];

export function pushPartReliability(project: Project, id: string): Project {
  const b = project.blocks.find((x) => x.id === id);
  const mpn = text(b?.params.mpn).trim().toLowerCase();
  if (!b || !mpn || b.params.rel_own) return project;
  const shared = Object.fromEntries(PART_REL_KEYS.map((k) => [k, structuredClone(b.params[k])]));
  return {
    ...project,
    blocks: project.blocks.map((o) =>
      o.id !== id && !o.params.rel_own && text(o.params.mpn).trim().toLowerCase() === mpn
        ? { ...o, params: { ...o.params, ...shared } }
        : o,
    ),
  };
}

export const kindLabel: Record<Kind, string> = {
  source: "Source",
  regulator: "Regulator",
  switch: "Switch",
  load: "Load",
};

// -- copy / paste ---------------------------------------------------------------------------------------
export interface Clip {
  blocks: Block[];
  connections: Connection[];
  groups: RedundancyGroup[]; // groups wholly inside the copied blocks
  links?: SignalLink[]; // signal links between the copied blocks
}

/** Snapshot of the selected blocks, the wires between them and any redundancy group they fully contain. */
export function copySelection(p: Project, ids: string[]): Clip | null {
  const sel = new Set(ids);
  const blocks = p.blocks.filter((b) => sel.has(b.id));
  if (!blocks.length) return null;
  return structuredClone({
    blocks,
    connections: p.connections.filter((c) => sel.has(c.src) && sel.has(c.dst)),
    groups: groupsOf(p).filter((g) => g.branches.flat().every((id) => sel.has(id))),
    links: linksOf(p).filter((l) => sel.has(l.provider) && sel.has(l.dependent)),
  });
}

/** Add fresh copies of a clip: new ids, unique names, shifted by ``offset``; wires and groups re-made among the
 * copies (a wire that is no longer valid is skipped). Returns the new project and the new block ids. */
export function pasteClip(
  p: Project,
  clip: Clip,
  offset: number,
): { project: Project; ids: string[] } {
  const idMap = new Map<string, string>();
  let project: Project = { ...p, blocks: [...p.blocks] };
  for (const b of clip.blocks) {
    const copy: Block = {
      ...structuredClone(b),
      id: randomId(4),
      name: uniqueName(project, b.name),
      x: b.x + offset,
      y: b.y + offset,
    };
    // its own place on the Data view moves by the same step, so it doesn't land on the original there
    const dp = b.params.data_pos as { x?: unknown; y?: unknown } | undefined;
    if (dp && typeof dp.x === "number" && typeof dp.y === "number")
      copy.params = { ...copy.params, data_pos: { x: dp.x + offset, y: dp.y + offset } };
    idMap.set(b.id, copy.id);
    project.blocks.push(copy);
  }
  for (const c of clip.connections) {
    const conn = {
      src: idMap.get(c.src)!,
      src_port: c.src_port,
      dst: idMap.get(c.dst)!,
      dst_port: c.dst_port,
    };
    if (!connectError(project, conn))
      project = {
        ...project,
        connections: [...project.connections, { ...conn, priority: c.priority, share: c.share }],
      };
  }
  for (const l of clip.links ?? []) {
    // the link with all its settings (data link, interface, lanes, functions, two-way, own traffic ...)
    const before = new Set(linksOf(project).map((x) => x.id));
    project = addLink(project, idMap.get(l.provider)!, idMap.get(l.dependent)!, l.label, !!l.data);
    const made = linksOf(project).find((x) => !before.has(x.id));
    if (made) {
      const { id: _id, provider: _p, dependent: _d, ...rest } = structuredClone(l);
      project = updateLink(project, made.id, rest);
    }
  }
  for (const g of clip.groups)
    project = addGroup(
      project,
      g.branches.map((br) => br.map((id) => idMap.get(id)!)),
      {
        name: `${g.name} copy`,
        k: g.k,
        mode: g.mode,
      },
    );
  return { project, ids: [...idMap.values()] };
}

// -- align / distribute ---------------------------------------------------------------------------------
export type Arrange =
  | "left"
  | "hcenter"
  | "right"
  | "top"
  | "vmiddle"
  | "bottom"
  | "hspace"
  | "vspace";
export type Size = { width: number; height: number };

const MIN_GAP = 20; // distributing blocks that overlap spreads them this far apart

/** Align blocks to the edges / centre of their bounding box, or space them evenly (equal gaps, the first and
 * last block staying put). ``sizes``: rendered block sizes; a block without one counts as 224 x 100. */
export function arrange(
  p: Project,
  ids: string[],
  op: Arrange,
  sizes: Record<string, Size | undefined>,
): Project {
  const sel = new Set(ids);
  const boxes = p.blocks
    .filter((b) => sel.has(b.id))
    .map((b) => ({
      id: b.id,
      x: b.x,
      y: b.y,
      w: sizes[b.id]?.width ?? 224,
      h: sizes[b.id]?.height ?? 100,
    }));
  if (boxes.length < (op === "hspace" || op === "vspace" ? 3 : 2)) return p;
  const left = Math.min(...boxes.map((b) => b.x));
  const right = Math.max(...boxes.map((b) => b.x + b.w));
  const top = Math.min(...boxes.map((b) => b.y));
  const bottom = Math.max(...boxes.map((b) => b.y + b.h));
  const pos = new Map<string, { x: number; y: number }>();
  const along = (axis: "x" | "y") => {
    const size = axis === "x" ? "w" : "h";
    const sorted = [...boxes].sort(
      (a, b) => a[axis] - b[axis] || (axis === "x" ? a.y - b.y : a.x - b.x),
    );
    const span =
      (axis === "x" ? right - left : bottom - top) - sorted.reduce((s, b) => s + b[size], 0);
    const gap = Math.max(span / (sorted.length - 1), MIN_GAP);
    let at = sorted[0][axis];
    for (const b of sorted) {
      pos.set(b.id, axis === "x" ? { x: at, y: b.y } : { x: b.x, y: at });
      at += b[size] + gap;
    }
  };
  for (const b of boxes) {
    if (op === "left") pos.set(b.id, { x: left, y: b.y });
    if (op === "right") pos.set(b.id, { x: right - b.w, y: b.y });
    if (op === "hcenter") pos.set(b.id, { x: (left + right) / 2 - b.w / 2, y: b.y });
    if (op === "top") pos.set(b.id, { x: b.x, y: top });
    if (op === "bottom") pos.set(b.id, { x: b.x, y: bottom - b.h });
    if (op === "vmiddle") pos.set(b.id, { x: b.x, y: (top + bottom) / 2 - b.h / 2 });
  }
  if (op === "hspace") along("x");
  if (op === "vspace") along("y");
  return {
    ...p,
    blocks: p.blocks.map((b) => {
      const q = pos.get(b.id);
      return q ? { ...b, x: Math.round(q.x), y: Math.round(q.y) } : b;
    }),
  };
}
