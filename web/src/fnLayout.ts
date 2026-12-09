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
// Blocks on the data path are laid out the way the data flows, left to right: a column per step along the data
// links (a sensor, the FPGA, its RAM / NAND / PHYs, the OBC, the transmitters), each column ordered to follow the
// columns before it so lines cross less, and centred on the tallest. Blocks reached only over control lines (a
// housekeeping ADC on an SPI bus, the configuration flash) sit in a row under the block that drives them; blocks
// with no links in a row at the bottom. A block the user moved on the Data view keeps its own place there
// (params.data_pos), apart from the power diagram.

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
}

export function layoutDataView(boxes: DataBlockBox[]): Map<string, { x: number; y: number }> {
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
