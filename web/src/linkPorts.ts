// Where each signal / data link joins its blocks: its own connection point on the side of each block that faces
// the other one, spread along that side in the order of the far ends - so links to different blocks (a RAM and
// a NAND, say) leave and arrive separately instead of sharing one point and overlapping.

import type { SignalLink } from "./types";

export type Side = "top" | "right" | "bottom" | "left";

export interface LinkPort {
  id: string; // the React Flow handle id
  type: "source" | "target";
  side: Side;
  at: number; // 0..1 along the side (left to right, top to bottom)
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

const OPPOSITE: Record<Side, Side> = { top: "bottom", bottom: "top", left: "right", right: "left" };

export const sourceHandle = (l: SignalLink) => `ls-${l.id}`;
export const targetHandle = (l: SignalLink) => `lt-${l.id}`;

/** Which side a link end must use, if the caller knows better than "the side facing the other end" (e.g. a
 * function inside a processor talking to a block outside it), else null. */
export type SideHint = (end: string, other: string, type: "source" | "target") => Side | null;

/** Block id -> its link connection points. Links between blocks that have no rect are skipped. */
export function linkPorts(
  links: SignalLink[],
  rects: Map<string, Rect>,
  hint: SideHint = () => null,
): Map<string, LinkPort[]> {
  const center = (r: Rect) => ({ x: r.x + r.width / 2, y: r.y + r.height / 2 });
  // per block and side: the ports there, with the coordinate of the far end along that side
  const groups = new Map<string, { port: LinkPort; along: number }[]>();
  const add = (block: string, port: LinkPort, far: { x: number; y: number }) => {
    const key = `${block}|${port.side}`;
    const along = port.side === "top" || port.side === "bottom" ? far.x : far.y;
    groups.set(key, [...(groups.get(key) ?? []), { port, along }]);
  };
  for (const l of links) {
    const a = rects.get(l.provider);
    const b = rects.get(l.dependent);
    if (!a || !b) continue;
    const ca = center(a);
    const cb = center(b);
    const dx = cb.x - ca.x;
    const dy = cb.y - ca.y;
    // mostly sideways: leave from the right / left; mostly up or down: from the bottom / top
    const facing: Side =
      Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : dy > 0 ? "bottom" : "top";
    const hs = hint(l.provider, l.dependent, "source");
    const ht = hint(l.dependent, l.provider, "target");
    // a hinted end takes its side; the other end still faces it
    const side = hs ?? facing;
    const tside = ht ?? OPPOSITE[facing];
    add(l.provider, { id: sourceHandle(l), type: "source", side, at: 0.5 }, cb);
    add(l.dependent, { id: targetHandle(l), type: "target", side: tside, at: 0.5 }, ca);
  }
  const out = new Map<string, LinkPort[]>();
  for (const [key, list] of groups) {
    const block = key.split("|")[0];
    list.sort((p, q) => p.along - q.along);
    list.forEach((e, i) => (e.port.at = (i + 1) / (list.length + 1)));
    out.set(block, [...(out.get(block) ?? []), ...list.map((e) => e.port)]);
  }
  return out;
}
