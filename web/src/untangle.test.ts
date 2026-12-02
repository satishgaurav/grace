import { describe, expect, it } from "vite-plus/test";
import { newProject } from "./project";
import type { Block, Project } from "./types";
import { crossings, untangle } from "./untangle";

const reg = (id: string, y: number): Block => ({
  id,
  kind: "regulator",
  name: id,
  x: 0,
  y,
  scale: 1,
  state_overrides: {},
  params: {},
  ports: [{ name: `${id}_OUT` }],
});
const load = (id: string, rails: string[]): Block => ({
  id,
  kind: "load",
  name: id,
  x: 500,
  y: 0,
  scale: 1,
  state_overrides: {},
  params: {},
  ports: rails.map((name) => ({ name })),
});
const wire = (src: string, dst: string, dst_port: number) => ({
  src,
  src_port: 0,
  dst,
  dst_port,
  priority: 0,
  share: 1,
});

/** Three regulators top to bottom A, B, C feeding a load whose rails are in the opposite order. */
const tangled = (): Project => ({
  ...newProject(),
  blocks: [reg("A", 0), reg("B", 120), reg("C", 240), load("L", ["C_IN", "B_IN", "A_IN"])],
  connections: [wire("C", "L", 0), wire("B", "L", 1), wire("A", "L", 2)],
});

describe("untangle", () => {
  it("counts crossing wires", () => {
    expect(crossings(tangled())).toBe(3);
  });

  it("reorders a load's rails to match its suppliers, keeping every wire on its rail", () => {
    const { project, before, after } = untangle(tangled(), ["L"]);
    expect([before, after]).toEqual([3, 0]);
    const L = project.blocks.find((b) => b.id === "L")!;
    expect(L.ports.map((p) => p.name)).toEqual(["A_IN", "B_IN", "C_IN"]);
    for (const c of project.connections) expect(L.ports[c.dst_port].name).toBe(`${c.src}_IN`);
  });

  it("reorders blocks in a column when the rails can't move", () => {
    const p = tangled();
    const { project, after } = untangle(p, ["A", "B", "C"]); // the load is left alone
    expect(after).toBe(0);
    const y = Object.fromEntries(project.blocks.map((b) => [b.id, b.y]));
    expect(y.C < y.B && y.B < y.A).toBe(true);
    expect(project.blocks.find((b) => b.id === "L")).toEqual(p.blocks.find((b) => b.id === "L"));
  });

  it("returns the project unchanged when nothing would improve", () => {
    const p = untangle(tangled(), ["L"]).project;
    expect(untangle(p, ["A", "B", "C", "L"]).project).toBe(p);
  });
});
