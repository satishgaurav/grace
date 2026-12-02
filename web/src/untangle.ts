// Untangle the wiring: reorder the rails on blocks and the blocks within each column so wires cross less -
// the barycentre method for layered drawings. Rails are inputs on a load and outputs on a source or
// regulator; a wire stays on its rail (connections are re-indexed). Kept only if it removes crossings.
import { BLOCK_HEADER, BLOCK_ROW, BLOCK_WIDTH, nIn, nOut, type Size } from "./project";
import type { Block, Connection, Project } from "./types";

const FOOTER = 46; // heat / efficiency lines and the bar under a block's ports
const GAP = 24; // between blocks stacked in a column
const COLUMN = 120; // blocks whose left edges are this close share a column
const PASSES = 6;

type Sizes = Record<string, Size | undefined>;

const portY = (b: Block, i: number) => b.y + BLOCK_HEADER + i * BLOCK_ROW + BLOCK_ROW / 2;
const width = (b: Block, sizes: Sizes) => sizes[b.id]?.width ?? BLOCK_WIDTH;
const height = (b: Block, sizes: Sizes) =>
  sizes[b.id]?.height ?? BLOCK_HEADER + Math.max(nIn(b), nOut(b), 1) * BLOCK_ROW + FOOTER;

/** Wires as straight segments from an output port to an input port. */
function segments(p: Project, sizes: Sizes) {
  const at = new Map(p.blocks.map((b) => [b.id, b]));
  return p.connections.flatMap((c) => {
    const s = at.get(c.src);
    const d = at.get(c.dst);
    if (!s || !d) return [];
    return [
      { c, x0: s.x + width(s, sizes), y0: portY(s, c.src_port), x1: d.x, y1: portY(d, c.dst_port) },
    ];
  });
}

/** How many pairs of wires cross (wires sharing a port don't count). */
export function crossings(p: Project, sizes: Sizes = {}): number {
  const segs = segments(p, sizes);
  const yAt = (s: (typeof segs)[number], x: number) =>
    s.x1 === s.x0 ? (s.y0 + s.y1) / 2 : s.y0 + ((s.y1 - s.y0) * (x - s.x0)) / (s.x1 - s.x0);
  let n = 0;
  for (let i = 0; i < segs.length; i++)
    for (let j = i + 1; j < segs.length; j++) {
      const a = segs[i];
      const b = segs[j];
      const samePort =
        (a.c.src === b.c.src && a.c.src_port === b.c.src_port) ||
        (a.c.dst === b.c.dst && a.c.dst_port === b.c.dst_port);
      const lo = Math.max(Math.min(a.x0, a.x1), Math.min(b.x0, b.x1));
      const hi = Math.min(Math.max(a.x0, a.x1), Math.max(b.x0, b.x1));
      if (samePort || hi <= lo) continue;
      if ((yAt(a, lo) - yAt(b, lo)) * (yAt(a, hi) - yAt(b, hi)) < 0) n++;
    }
  return n;
}

/** Sort a block's rails by the height of what they connect to; unconnected rails keep their places. */
function reorderRails(p: Project, b: Block): Project {
  const inputs = b.kind === "load"; // a load's ports are inputs; a source's / regulator's are outputs
  if ((inputs ? nIn(b) : b.kind === "switch" ? 0 : nOut(b)) < 2) return p;
  const at = new Map(p.blocks.map((x) => [x.id, x]));
  const mine = (c: Connection) => (inputs ? c.dst === b.id : c.src === b.id);
  const key = new Map<number, number>();
  for (let i = 0; i < b.ports.length; i++) {
    const ys = p.connections
      .filter((c) => mine(c) && (inputs ? c.dst_port : c.src_port) === i)
      .flatMap((c) => {
        const o = at.get(inputs ? c.src : c.dst);
        return o ? [portY(o, inputs ? c.src_port : c.dst_port)] : [];
      });
    if (ys.length) key.set(i, ys.reduce((s, y) => s + y, 0) / ys.length);
  }
  const slots = [...key.keys()]; // ascending: the places connected rails occupy
  const sorted = [...slots].sort((x, y) => key.get(x)! - key.get(y)! || x - y);
  if (sorted.every((v, k) => v === slots[k])) return p;
  const newIndex = new Map(sorted.map((old, k) => [old, slots[k]]));
  const ports = [...b.ports];
  for (const [old, now] of newIndex) ports[now] = b.ports[old];
  const remap = (i: number) => newIndex.get(i) ?? i;
  return {
    ...p,
    blocks: p.blocks.map((x) => (x.id === b.id ? { ...x, ports } : x)),
    connections: p.connections.map((c) =>
      !mine(c)
        ? c
        : inputs
          ? { ...c, dst_port: remap(c.dst_port) }
          : { ...c, src_port: remap(c.src_port) },
    ),
  };
}

/** Sort one block's rails to match its wiring (unconnected rails keep their places). */
export function sortRails(p: Project, id: string): Project {
  const b = p.blocks.find((x) => x.id === id);
  return b ? reorderRails(p, b) : p;
}

/** Columns of blocks (by left edge), each sorted top to bottom. */
function columns(blocks: Block[]): Block[][] {
  const cols: Block[][] = [];
  for (const b of [...blocks].sort((a, c) => a.x - c.x)) {
    const col = cols.at(-1);
    if (col && b.x - col[0].x < COLUMN) col.push(b);
    else cols.push([b]);
  }
  return cols.map((c) => c.sort((a, b) => a.y - b.y));
}

/** Restack each column in the order of where its blocks' wires lead, as level with them as overlaps allow. */
function reorderColumns(p: Project, ids: Set<string>, sizes: Sizes): Project {
  let q = p;
  for (const col of columns(p.blocks.filter((b) => ids.has(b.id)))) {
    const at = new Map(q.blocks.map((x) => [x.id, x]));
    const want = new Map<string, number>();
    for (const b0 of col) {
      const b = at.get(b0.id)!;
      const tops = q.connections.flatMap((c) => {
        if (c.dst === b.id && c.src !== b.id) {
          const o = at.get(c.src);
          return o ? [portY(o, c.src_port) - (portY(b, c.dst_port) - b.y)] : [];
        }
        if (c.src === b.id && c.dst !== b.id) {
          const o = at.get(c.dst);
          return o ? [portY(o, c.dst_port) - (portY(b, c.src_port) - b.y)] : [];
        }
        return [];
      });
      want.set(b.id, tops.length ? tops.reduce((s, y) => s + y, 0) / tops.length : b.y);
    }
    const order = col.map((b) => at.get(b.id)!).sort((a, b) => want.get(a.id)! - want.get(b.id)!);
    const placed = new Map<string, number>();
    let bottom = -Infinity;
    for (const b of order) {
      const y = Math.round(Math.max(want.get(b.id)!, bottom + GAP));
      placed.set(b.id, y);
      bottom = y + height(b, sizes);
    }
    // keep the column where it was: shift it so its top stays put
    const shift = Math.min(...col.map((b) => b.y)) - Math.min(...placed.values());
    q = {
      ...q,
      blocks: q.blocks.map((b) => (placed.has(b.id) ? { ...b, y: placed.get(b.id)! + shift } : b)),
    };
  }
  return q;
}

/** Swap rails ``i`` and ``i + 1`` of a block, wires following their rails. */
function swapRails(p: Project, b: Block, i: number): Project {
  const inputs = b.kind === "load";
  const ports = [...b.ports];
  [ports[i], ports[i + 1]] = [ports[i + 1], ports[i]];
  const flip = (k: number) => (k === i ? i + 1 : k === i + 1 ? i : k);
  return {
    ...p,
    blocks: p.blocks.map((x) => (x.id === b.id ? { ...x, ports } : x)),
    connections: p.connections.map((c) =>
      inputs && c.dst === b.id
        ? { ...c, dst_port: flip(c.dst_port) }
        : !inputs && c.src === b.id
          ? { ...c, src_port: flip(c.src_port) }
          : c,
    ),
  };
}

/** Swap two blocks stacked in a column (``a`` above ``b``), keeping the gap between them. */
function swapBlocks(p: Project, a: Block, b: Block, sizes: Sizes): Project {
  const gap = b.y - (a.y + height(a, sizes));
  const y = new Map([
    [b.id, a.y],
    [a.id, a.y + height(b, sizes) + gap],
  ]);
  return { ...p, blocks: p.blocks.map((x) => (y.has(x.id) ? { ...x, y: y.get(x.id)! } : x)) };
}

/** Local search after the barycentre passes: keep any neighbour swap (rails, or blocks in a column) that
 * removes crossings, until none does. */
function polish(p: Project, scope: Set<string>, sizes: Sizes, n: number): [Project, number] {
  let q = p;
  let best = n;
  for (let round = 0, better = true; better && round < 20 && best > 0; round++) {
    better = false;
    const tryIt = (next: Project) => {
      const m = crossings(next, sizes);
      if (m < best) [q, best, better] = [next, m, true];
      return m < best;
    };
    for (const id of scope) {
      const b = q.blocks.find((x) => x.id === id)!;
      const rails = b.kind === "load" ? nIn(b) : b.kind === "switch" ? 0 : nOut(b);
      for (let i = 0; i + 1 < rails; i++)
        tryIt(
          swapRails(
            q,
            q.blocks.find((x) => x.id === id)!,
            i,
          ),
        );
    }
    for (const col of columns(q.blocks.filter((b) => scope.has(b.id))))
      for (let i = 0; i + 1 < col.length; i++) {
        const a = q.blocks.find((x) => x.id === col[i].id)!;
        const b = q.blocks.find((x) => x.id === col[i + 1].id)!;
        tryIt(swapBlocks(q, a, b, sizes));
      }
  }
  return [q, best];
}

/** Untangle ``ids`` (blocks outside stay put). Returns the result only if it has fewer crossings. */
export function untangle(
  p: Project,
  ids: string[],
  sizes: Sizes = {},
): { project: Project; before: number; after: number } {
  const scope = new Set(ids);
  const before = crossings(p, sizes);
  let best = p;
  let bestN = before;
  let q = p;
  for (let pass = 0; pass < PASSES && bestN > 0; pass++) {
    for (const b of q.blocks.filter((x) => scope.has(x.id)))
      q = reorderRails(
        q,
        q.blocks.find((x) => x.id === b.id)!,
      );
    q = reorderColumns(q, scope, sizes);
    for (const b of q.blocks.filter((x) => scope.has(x.id)))
      q = reorderRails(
        q,
        q.blocks.find((x) => x.id === b.id)!,
      );
    const n = crossings(q, sizes);
    if (n < bestN) [best, bestN] = [q, n];
  }
  if (bestN > 0) [best, bestN] = polish(best, scope, sizes, bestN);
  return { project: best, before, after: bestN };
}

/** A freshly imported design, untangled as a whole (its layout is the importer's, so nothing to preserve). */
export const untangleImport = (p: Project): Project =>
  untangle(
    p,
    p.blocks.map((b) => b.id),
  ).project;
