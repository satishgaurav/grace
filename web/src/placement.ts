// A block never sits inside or on top of another block - only a processor's own functions live inside it. A block
// dragged, dropped or pasted onto others moves to the nearest place just outside them. The canvas registers where
// every block is drawn in the current view (the Data view has its own places), so a paste can check too.

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

const GAP = 20;

export const overlaps = (a: Box, b: Box) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

/** The place nearest ``want`` where it overlaps none of ``others`` (keeping a small gap), or ``want`` itself. */
export function freeSpot(want: Box, others: Box[]): { x: number; y: number } {
  const clear = (x: number, y: number) => !others.some((o) => overlaps({ ...want, x, y }, o));
  if (clear(want.x, want.y)) return { x: want.x, y: want.y };
  // just outside each side of what is in the way - and, a step further, of what is in the way there
  let front = [{ x: want.x, y: want.y }];
  const seen = new Set<string>();
  let best: { x: number; y: number; d: number } | null = null;
  for (let round = 0; round < 4 && front.length; round++) {
    const next: { x: number; y: number }[] = [];
    for (const at of front) {
      for (const o of others) {
        if (!overlaps({ ...want, ...at }, o)) continue;
        for (const c of [
          { x: o.x - want.width - GAP, y: at.y },
          { x: o.x + o.width + GAP, y: at.y },
          { x: at.x, y: o.y - want.height - GAP },
          { x: at.x, y: o.y + o.height + GAP },
        ]) {
          const key = `${Math.round(c.x)},${Math.round(c.y)}`;
          if (seen.has(key)) continue;
          seen.add(key);
          const d = Math.hypot(c.x - want.x, c.y - want.y);
          if (clear(c.x, c.y)) {
            if (!best || d < best.d) best = { ...c, d };
          } else next.push(c);
        }
      }
    }
    if (best) break;
    front = next.slice(0, 200);
  }
  const found = best as { x: number; y: number } | null;
  if (found) return { x: found.x, y: found.y };
  // nowhere near: under everything
  return { x: want.x, y: Math.max(...others.map((o) => o.y + o.height)) + GAP };
}

let drawn: () => Map<string, Box> = () => new Map();

/** The canvas: where each block is drawn now, in the current view. */
export const setDrawn = (f: () => Map<string, Box>) => {
  drawn = f;
};
export const drawnBoxes = () => drawn();
