// Where a processor's functions sit inside it on the Data view: one row per area of the design (data path,
// control & housekeeping, OBC communication, configuration ...), each in list order, so nothing is placed for
// you by how it is wired - unless the user moved one, then where they put it. Drag them where you like and
// connect them as you like. The processor is drawn big enough to hold them.

export const FN_W = 176; // a function node's width
export const FN_H = 84;
export const FN_TOP = 150; // room for the processor's header and summary above its functions
const PAD = 14;
const COL = FN_W + 64; // room for the rate label on a route between two functions
const LANE = FN_H + 40; // a row of functions with its area's name above it
const LABEL = 16;

export interface FnLayout {
  width: number;
  height: number;
  at: Map<string, { x: number; y: number }>; // relative to the processor
  lanes: { name: string; y: number }[]; // each area's row: its name sits just above y
}

/** A function's area: its own, else by what it does (as datarate.area_of). */
export function areaOf(st: { area?: unknown; kind?: unknown }): string {
  const own = typeof st.area === "string" ? st.area.trim() : "";
  return own || (st.kind === "control" ? "Control & housekeeping" : "Data path");
}

export function layoutFunctions(
  stages: { id: string; x?: unknown; y?: unknown; area?: unknown; kind?: unknown }[],
): FnLayout {
  const at = new Map<string, { x: number; y: number }>();
  const placed = (s: { x?: unknown; y?: unknown }) =>
    typeof s.x === "number" && typeof s.y === "number";
  for (const s of stages) if (placed(s)) at.set(s.id, { x: s.x as number, y: s.y as number });
  const areas = [...new Set(stages.map(areaOf))];
  const multi = areas.length > 1;
  const lanes = areas.map((name, i) => ({ name, y: FN_TOP + (multi ? LABEL : 0) + i * LANE }));
  // the others take their area row's slots in list order, skipping any a moved function already covers
  const taken = [...at.values()];
  for (const lane of lanes) {
    const free = (x: number) =>
      !taken.some((p) => Math.abs(p.x - x) < FN_W + 8 && Math.abs(p.y - lane.y) < FN_H + 8);
    let slot = 0;
    for (const s of stages) {
      if (placed(s) || areaOf(s) !== lane.name) continue;
      while (!free(PAD + slot * COL)) slot++;
      const p = { x: PAD + slot * COL, y: lane.y };
      at.set(s.id, p);
      taken.push(p);
      slot++;
    }
  }
  const right = Math.max(PAD + FN_W, ...[...at.values()].map((p) => p.x + FN_W));
  const bottom = Math.max(FN_TOP + FN_H, ...[...at.values()].map((p) => p.y + FN_H));
  return { width: Math.max(right + PAD, 260), height: bottom + PAD, at, lanes: multi ? lanes : [] };
}

// -- the Data view's own layout ------------------------------------------------------------------------------
// Each processor (FPGA) is a hub and the blocks around it go where they belong: what feeds it on the left (sensors,
// ADCs), its memories and storage above, where its data goes on the right in the order it goes there (PHYs, then
// the OBC, then the transmitters), and the peripherals on its control lines below (a level shifter, then the
// housekeeping ADCs behind it; the configuration flash). Each block belongs to the nearest processor; several
// processors stand side by side with their surroundings. Without a processor the data path runs left to right, a
// column per step. Blocks with no links go in a row at the bottom. A block the user moved on the Data view keeps
// its own place there (params.data_pos), apart from the power diagram.

const GAP_X = 120;
const GAP_Y = 48;
// within a column, before the ordering by links: memories, then storage, then the rest
const ROLE_ORDER: Record<string, number> = { memory: 0, storage: 1 };

export interface DataBlockBox {
  id: string;
  role: string;
  x: number; // on the power diagram
  y: number;
  width: number;
  height: number;
  to?: string[]; // the blocks it sends data to (data-carrying links)
  ctl?: string[]; // the blocks it shares a control line with (either way)
  // where the function it is linked to sits inside its processor (its centre, relative to the processor)
  fnAt?: { hub: string; x: number; y: number };
}

type Side = "left" | "right" | "top" | "bottom";
type Place = { x: number; y: number };

export function layoutDataView(boxes: DataBlockBox[]): Map<string, Place> {
  if (!boxes.length) return new Map();
  const hubs = boxes.filter((b) => b.role === "processor");
  if (!hubs.length) return flowLayout(boxes);
  const byId = new Map(boxes.map((b) => [b.id, b]));
  const outs = new Map(
    boxes.map((b) => [b.id, (b.to ?? []).filter((t) => byId.has(t) && t !== b.id)]),
  );
  const ins = new Map(boxes.map((b) => [b.id, [] as string[]]));
  for (const [from, to] of outs) for (const t of to) ins.get(t)!.push(from);
  const adj = new Map(boxes.map((b) => [b.id, new Set<string>()]));
  for (const b of boxes) {
    for (const t of [
      ...outs.get(b.id)!,
      ...(b.ctl ?? []).filter((t) => byId.has(t) && t !== b.id),
    ]) {
      adj.get(b.id)!.add(t);
      adj.get(t)!.add(b.id);
    }
  }
  // each block belongs to the nearest processor (over any link), and is that many hops out
  const owner = new Map<string, string>();
  const dist = new Map<string, number>();
  let wave = hubs.map((h) => h.id);
  for (const h of wave) {
    owner.set(h, h);
    dist.set(h, 0);
  }
  while (wave.length) {
    const next: string[] = [];
    for (const id of wave)
      for (const n of adj.get(id)!) {
        if (owner.has(n)) continue;
        owner.set(n, byId.get(n)!.role === "processor" ? n : owner.get(id)!);
        dist.set(n, dist.get(id)! + 1);
        next.push(n);
      }
    wave = next;
  }
  // hops along the data links from a block, forward or back, not through another processor
  const hops = (from: string, step: Map<string, string[]>) => {
    const d = new Map<string, number>([[from, 0]]);
    let front = [from];
    while (front.length) {
      const next: string[] = [];
      for (const id of front)
        for (const n of step.get(id)!) {
          if (d.has(n) || byId.get(n)!.role === "processor") continue;
          d.set(n, d.get(id)! + 1);
          next.push(n);
        }
      front = next;
    }
    return d;
  };

  const clusters = hubs
    .sort((p, q) => p.x - q.x || p.y - q.y)
    .map((hub) => {
      const at = new Map<string, Place>([[hub.id, { x: 0, y: 0 }]]);
      const members = boxes.filter((b) => b.id !== hub.id && owner.get(b.id) === hub.id);
      const down = hops(hub.id, outs);
      const up = hops(hub.id, ins);
      const side = (b: DataBlockBox): Side =>
        b.role === "memory" || b.role === "storage"
          ? "top"
          : b.role === "producer"
            ? "left"
            : b.role === "downlink" || down.has(b.id)
              ? "right"
              : up.has(b.id)
                ? "left"
                : "bottom";
      const depthOf = (b: DataBlockBox, sd: Side) =>
        sd === "right"
          ? (down.get(b.id) ?? dist.get(b.id)!)
          : sd === "left"
            ? (up.get(b.id) ?? dist.get(b.id)!)
            : dist.get(b.id)!;
      const groups: Record<Side, DataBlockBox[][]> = { left: [], right: [], top: [], bottom: [] };
      for (const b of members) {
        const sd = side(b);
        const k = Math.max(depthOf(b, sd), 1) - 1;
        (groups[sd][k] ??= []).push(b);
      }
      const cx = hub.width / 2;
      const cy = hub.height / 2;
      const index = (id: string) => at.get(id) ?? null;
      // the left and right columns: stacked, centred on the processor, each ordered after the column before
      for (const sd of ["right", "left"] as const) {
        let edge = sd === "right" ? hub.width + GAP_X : -GAP_X;
        for (const col of groups[sd].filter(Boolean)) {
          const near = (b: DataBlockBox) => {
            if (b.fnAt?.hub === hub.id) return b.fnAt.y; // level with its function
            const n = [...adj.get(b.id)!].map(index).filter((p): p is Place => p !== null);
            return n.length ? n.reduce((t, p) => t + p.y, 0) / n.length : b.y;
          };
          col.sort((p, q) => near(p) - near(q) || p.y - q.y);
          const h = col.reduce((t, b) => t + b.height, 0) + GAP_Y * (col.length - 1);
          const w = Math.max(...col.map((b) => b.width));
          let y = cy - h / 2;
          for (const b of col) {
            at.set(b.id, { x: sd === "right" ? edge : edge - b.width, y });
            y += b.height + GAP_Y;
          }
          edge += sd === "right" ? w + GAP_X : -(w + GAP_X);
        }
      }
      // the rows above and below: each block over / under what it hangs on, pushed apart where they meet
      const placed = () => [...at.entries()].map(([id, p]) => ({ p, b: byId.get(id)! }));
      for (const sd of ["top", "bottom"] as const) {
        const sides = placed();
        let edge =
          sd === "top"
            ? Math.min(0, ...sides.map(({ p }) => p.y)) - GAP_Y * 2
            : Math.max(hub.height, ...sides.map(({ p, b }) => p.y + b.height)) + GAP_Y * 2;
        for (const row of groups[sd].filter(Boolean)) {
          const want = (b: DataBlockBox) => {
            if (b.fnAt?.hub === hub.id) return b.fnAt.x; // over / under its function
            const n = [...adj.get(b.id)!].map(index).filter((p): p is Place => p !== null);
            const xs = [...adj.get(b.id)!]
              .filter((id) => at.has(id))
              .map((id) => at.get(id)!.x + byId.get(id)!.width / 2);
            return n.length ? xs.reduce((t, x) => t + x, 0) / xs.length : cx;
          };
          const wanted = new Map(row.map((b) => [b.id, want(b)]));
          row.sort(
            (p, q) =>
              wanted.get(p.id)! - wanted.get(q.id)! ||
              (ROLE_ORDER[p.role] ?? 2) - (ROLE_ORDER[q.role] ?? 2) ||
              p.x - q.x,
          );
          // blocks hanging on the same thing share its centre: spread them around it
          const total = row.reduce((t, b) => t + b.width, 0) + GAP_Y * (row.length - 1);
          const shared = new Set(row.map((b) => Math.round(wanted.get(b.id)!))).size === 1;
          let x = shared ? wanted.get(row[0].id)! - total / 2 : -Infinity;
          const h = Math.max(...row.map((b) => b.height));
          for (const b of row) {
            const left = Math.max(shared ? x : wanted.get(b.id)! - b.width / 2, x);
            at.set(b.id, { x: left, y: sd === "top" ? edge - b.height : edge });
            x = left + b.width + GAP_Y;
          }
          edge += sd === "top" ? -(h + GAP_Y) : h + GAP_Y;
        }
      }
      const all = [...at.entries()].map(([id, p]) => ({ p, b: byId.get(id)! }));
      const box = {
        left: Math.min(...all.map(({ p }) => p.x)),
        right: Math.max(...all.map(({ p, b }) => p.x + b.width)),
        top: Math.min(...all.map(({ p }) => p.y)),
        bottom: Math.max(...all.map(({ p, b }) => p.y + b.height)),
      };
      return { hub, at, box };
    });

  // the processors side by side, their centres level; then the blocks no link reaches, in a row at the bottom
  const out = new Map<string, Place>();
  const x0 = Math.min(...boxes.map((b) => b.x));
  const y0 = Math.min(...boxes.map((b) => b.y));
  const above = Math.max(...clusters.map((c) => -c.box.top));
  let x = x0;
  for (const c of clusters) {
    const dx = x - c.box.left;
    for (const [id, p] of c.at) out.set(id, { x: p.x + dx, y: p.y + y0 + above });
    x += c.box.right - c.box.left + GAP_X;
  }
  const bottom = Math.max(...[...out.entries()].map(([id, p]) => p.y + byId.get(id)!.height));
  let lx = x0;
  for (const b of boxes.filter((b) => !out.has(b.id)).sort((p, q) => p.x - q.x || p.y - q.y)) {
    out.set(b.id, { x: lx, y: bottom + GAP_Y * 2 });
    lx += b.width + GAP_Y;
  }
  return out;
}

function flowLayout(boxes: DataBlockBox[]): Map<string, { x: number; y: number }> {
  const at = new Map<string, { x: number; y: number }>();
  if (!boxes.length) return at;
  const x0 = Math.min(...boxes.map((b) => b.x));
  const y0 = Math.min(...boxes.map((b) => b.y));
  const byId = new Map(boxes.map((b) => [b.id, b]));
  const outs = new Map(
    boxes.map((b) => [b.id, (b.to ?? []).filter((t) => byId.has(t) && t !== b.id)]),
  );
  const ins = new Map(boxes.map((b) => [b.id, [] as string[]]));
  for (const [from, to] of outs) for (const t of to) ins.get(t)!.push(from);
  const onPath = (id: string) => outs.get(id)!.length > 0 || ins.get(id)!.length > 0;

  // the column: the longest way along the data links from a block nothing feeds (a loop stops counting)
  const layer = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    if (layer.has(id)) return layer.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const d =
      Math.max(
        -1,
        ...ins
          .get(id)!
          .filter((f) => !visiting.has(f))
          .map(depth),
      ) + 1;
    visiting.delete(id);
    layer.set(id, d);
    return d;
  };
  const flow = boxes.filter((b) => onPath(b.id));
  for (const b of flow) depth(b.id);
  const columns: DataBlockBox[][] = [];
  for (const b of flow) (columns[layer.get(b.id)!] ??= []).push(b);
  const cols = columns.filter(Boolean);

  // order each column: by role and power-diagram place first, then by where its feeders sit (twice over)
  for (const c of cols)
    c.sort((p, q) => (ROLE_ORDER[p.role] ?? 2) - (ROLE_ORDER[q.role] ?? 2) || p.y - q.y);
  const index = new Map<string, number>();
  const reindex = () => cols.forEach((c) => c.forEach((b, i) => index.set(b.id, i)));
  reindex();
  for (let sweep = 0; sweep < 2; sweep++) {
    for (const c of cols.slice(1)) {
      const centre = (b: DataBlockBox) => {
        const from = ins.get(b.id)!.filter((f) => index.has(f));
        return from.length
          ? from.reduce((t, f) => t + index.get(f)!, 0) / from.length
          : index.get(b.id)!;
      };
      const key = new Map(c.map((b) => [b.id, centre(b)]));
      c.sort(
        (p, q) =>
          key.get(p.id)! - key.get(q.id)! || (ROLE_ORDER[p.role] ?? 2) - (ROLE_ORDER[q.role] ?? 2),
      );
      reindex();
    }
  }

  // place the columns left to right, each centred on the tallest
  const heightOf = (c: DataBlockBox[]) =>
    c.reduce((t, b) => t + b.height, 0) + GAP_Y * (c.length - 1);
  const tallest = Math.max(0, ...cols.map(heightOf));
  let x = x0;
  const colX: number[] = [];
  for (const c of cols) {
    let y = y0 + (tallest - heightOf(c)) / 2;
    colX.push(x);
    for (const b of c) {
      at.set(b.id, { x, y });
      y += b.height + GAP_Y;
    }
    x += Math.max(...c.map((b) => b.width)) + GAP_X;
  }
  let bottom = y0 + tallest;

  // off the data path: under the block that drives them over a control line, in a row each
  const rest = boxes.filter((b) => !onPath(b.id));
  const anchorOf = (b: DataBlockBox) =>
    (b.ctl ?? []).map((id) => byId.get(id)).find((a) => a && at.has(a.id) && onPath(a.id));
  const under = new Map<string, DataBlockBox[]>();
  const loose: DataBlockBox[] = [];
  for (const b of rest) {
    const a = anchorOf(b);
    if (a) under.set(a.id, [...(under.get(a.id) ?? []), b]);
    else loose.push(b);
  }
  // rows hang below the whole flow, starting under their anchor, one row per anchor
  let rowY = bottom + GAP_Y * 2;
  for (const [aid, list] of under) {
    let rx = at.get(aid)!.x;
    for (const b of list.sort((p, q) => p.x - q.x || p.y - q.y)) {
      at.set(b.id, { x: rx, y: rowY });
      rx += b.width + GAP_Y;
    }
    rowY += Math.max(...list.map((b) => b.height)) + GAP_Y;
  }
  bottom = rowY;
  let lx = x0;
  for (const b of loose.sort((p, q) => p.x - q.x || p.y - q.y)) {
    at.set(b.id, { x: lx, y: bottom + GAP_Y });
    lx += b.width + GAP_Y;
  }
  return at;
}
