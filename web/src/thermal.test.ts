import { describe, expect, it } from "vite-plus/test";
import { newProject } from "./project";
import { addItem, duplicateItem, itemsOf, removeItem } from "./system";
import {
  addLink,
  addMode,
  addNode,
  modesOf,
  netOf,
  nodesForChildren,
  removeNode,
  toggleOn,
  updateMission,
} from "./thermal";
import type { Project } from "./types";

/** A satellite with two units inside. */
function sat(): [Project, string, string, string] {
  let p = newProject();
  let s: string, a: string, b: string;
  [p, s] = addItem(p, null);
  [p, a] = addItem(p, s);
  [p, b] = addItem(p, s);
  return [p, s, a, b];
}

describe("thermal network", () => {
  it("starts with a node for each part, once", () => {
    const [p0, s, a, b] = sat();
    const p = nodesForChildren(p0, s);
    expect(netOf(p, s).nodes.map((n) => n.item)).toEqual([a, b]);
    expect(nodesForChildren(p, s)).toBe(p);
  });

  it("drops a node's links with it", () => {
    let [p] = sat();
    const s = itemsOf(p)[0].id;
    let n1: string, n2: string;
    [p, n1] = addNode(p, s, { x: 0, y: 0 });
    [p, n2] = addNode(p, s, { x: 200, y: 0 });
    [p] = addLink(p, s, n1, n2, "radiative");
    expect(netOf(p, s).links[0]).toMatchObject({ kind: "radiative", gr: 0.05 });
    p = removeNode(p, s, n1);
    expect(netOf(p, s)).toEqual({ nodes: [expect.objectContaining({ id: n2 })], links: [] });
  });

  it("forgets a removed item in nodes and modes, and a copy's nodes stand for the copies", () => {
    const [p0, s, a] = sat();
    let p = nodesForChildren(p0, s);
    [p] = addMode(p, [a]);
    p = removeItem(p, a);
    expect(
      netOf(p, s).nodes.find((n) => n.name === "New subsystem" && n.item === null),
    ).toBeTruthy();
    expect(modesOf(p)[0].on).toEqual([]);

    const [q0, s2, a2] = sat();
    let q = nodesForChildren(q0, s2);
    let copy: string;
    [q, copy] = duplicateItem(q, s2);
    const copied = netOf(q, copy).nodes.map((n) => n.item);
    expect(copied).not.toContain(a2);
    expect(copied.every((id) => itemsOf(q).find((i) => i.id === id)?.parent === copy)).toBe(true);
  });
});

describe("modes", () => {
  it("adds modes with what is on, and toggles items", () => {
    const [p0, , a, b] = sat();
    let [p, m1] = addMode(p0, [a, b]);
    expect(modesOf(p)[0]).toMatchObject({ name: "Nominal", share: 1, on: [a, b] });
    let m2: string;
    [p, m2] = addMode(p, []);
    expect(modesOf(p)[1]).toMatchObject({ share: 0, on: [a, b] }); // as the mode before
    p = toggleOn(p, m2, a);
    expect(modesOf(p).find((m) => m.id === m2)?.on).toEqual([b]);
    p = toggleOn(p, m1, a);
    expect(modesOf(p).find((m) => m.id === m1)?.on).toEqual([b]);
    p = updateMission(p, { altitude_km: 500 });
    expect(p.system?.mission).toMatchObject({ altitude_km: 500, modes: expect.any(Array) });
  });
});
