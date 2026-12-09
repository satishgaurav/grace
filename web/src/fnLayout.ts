// Where a processor's functions sit inside it on the Data view: in columns by how far along the flow they are
// (a function its routes feed goes right of the one feeding it), in list order down each column - unless the
// user moved one, then where they put it. The processor is drawn big enough to hold them.

import type { Route } from "./project";

export const FN_W = 176; // a function node's width
export const FN_H = 70;
export const FN_TOP = 132; // room for the processor's header and summary above its functions
const PAD = 14;
const COL = FN_W + 64; // room for the rate label on a route between two functions
const ROW = FN_H + 16;

export interface FnLayout {
  width: number;
  height: number;
  at: Map<string, { x: number; y: number }>; // relative to the processor
}

export function layoutFunctions(
  stages: { id: string; x?: unknown; y?: unknown }[],
  routes: Route[],
): FnLayout {
  const ids = stages.map((s) => s.id);
  // depth: the longest chain of routes leading to it (a loop stops counting)
  const depth = new Map(ids.map((id) => [id, 0]));
  for (let pass = 0; pass < ids.length; pass++) {
    let changed = false;
    for (const r of routes) {
      const d = (depth.get(r.from) ?? 0) + 1;
      if (depth.has(r.to) && d > depth.get(r.to)! && d < ids.length) {
        depth.set(r.to, d);
        changed = true;
      }
    }
    if (!changed) break;
  }
  // a function nothing feeds sits just before the first one it feeds, not at the far left
  const fed = new Set(routes.map((r) => r.to));
  for (const id of ids) {
    if (fed.has(id)) continue;
    const next = routes.filter((r) => r.from === id).map((r) => depth.get(r.to) ?? 0);
    if (next.length) depth.set(id, Math.max(Math.min(...next) - 1, 0));
  }
  const rows = new Map<number, number>();
  const at = new Map<string, { x: number; y: number }>();
  for (const s of stages) {
    const d = depth.get(s.id) ?? 0;
    const row = rows.get(d) ?? 0;
    rows.set(d, row + 1);
    const placed = typeof s.x === "number" && typeof s.y === "number";
    at.set(
      s.id,
      placed ? { x: s.x as number, y: s.y as number } : { x: PAD + d * COL, y: FN_TOP + row * ROW },
    );
  }
  const right = Math.max(PAD + FN_W, ...[...at.values()].map((p) => p.x + FN_W));
  const bottom = Math.max(FN_TOP + FN_H, ...[...at.values()].map((p) => p.y + FN_H));
  return { width: Math.max(right + PAD, 260), height: bottom + PAD, at };
}

// -- the Data view's own layout ------------------------------------------------------------------------------
// Blocks on the data path are laid out the way data flows, left to right - producers, processors, memories and
// storage, downlinks - each column stacked in the order the blocks have on the power diagram. A block the user
// moved on the Data view keeps its own place there (params.data_pos), apart from the power diagram.

const ROLE_COLUMN: Record<string, number> = {
  producer: 0,
  none: 1,
  processor: 1,
  memory: 2,
  storage: 2,
  downlink: 3,
};

export interface DataBlockBox {
  id: string;
  role: string;
  x: number; // on the power diagram
  y: number;
  width: number;
  height: number;
  to?: string[]; // the blocks it sends data to (data-carrying links)
}

export function layoutDataView(boxes: DataBlockBox[]): Map<string, { x: number; y: number }> {
  const at = new Map<string, { x: number; y: number }>();
  if (!boxes.length) return at;
  const x0 = Math.min(...boxes.map((b) => b.x));
  const y0 = Math.min(...boxes.map((b) => b.y));
  const byId = new Map(boxes.map((b) => [b.id, b]));
  // a relay (an OBC passing playback on to the transmitters) sits just before what it feeds
  const column = (b: DataBlockBox, seen: Set<string>): number => {
    if (b.role !== "none") return ROLE_COLUMN[b.role] ?? 1;
    const next = (b.to ?? [])
      .filter((id) => byId.has(id) && !seen.has(id))
      .map((id) => column(byId.get(id)!, new Set([...seen, b.id])));
    return next.length ? Math.min(...next) - 0.5 : 1;
  };
  const cols = new Map<number, DataBlockBox[]>();
  for (const b of boxes) {
    const c = column(b, new Set([b.id]));
    cols.set(c, [...(cols.get(c) ?? []), b]);
  }
  let x = x0;
  for (const c of [...cols.keys()].sort((a, b) => a - b)) {
    // memories above storage in their column, otherwise as on the power diagram
    const list = cols
      .get(c)!
      .sort((a, b) => (a.role === b.role ? a.y - b.y : a.role === "memory" ? -1 : 1));
    let y = y0;
    for (const b of list) {
      at.set(b.id, { x, y });
      y += b.height + 48;
    }
    x += Math.max(...list.map((b) => b.width)) + 130;
  }
  return at;
}
