import { describe, expect, it } from "vite-plus/test";
import { newProject } from "./project";
import {
  addItem,
  duplicateItem,
  itemsOf,
  moveItem,
  newModel,
  nextRev,
  parentChoices,
  removeItem,
  removeModel,
  switchModel,
  treeRows,
  updateItem,
} from "./system";
import type { Block, SystemModel } from "./types";

const block = (id: string): Block => ({
  id,
  kind: "load",
  name: id,
  x: 0,
  y: 0,
  scale: 1,
  state_overrides: {},
  params: {},
  ports: [],
});

function tree() {
  let p = newProject();
  let sat: string, eps: string, aocs: string, rw: string;
  [p, sat] = addItem(p, null);
  [p, eps] = addItem(p, sat);
  [p, aocs] = addItem(p, sat);
  [p, rw] = addItem(p, aocs);
  return { p, sat, eps, aocs, rw };
}

describe("product tree", () => {
  it("adds items one level down, in their parent's discipline", () => {
    const { p, sat, eps, rw } = tree();
    const by = Object.fromEntries(itemsOf(p).map((i) => [i.id, i]));
    expect(by[sat].level).toBe("system");
    expect(by[eps]).toMatchObject({ level: "subsystem", parent: sat });
    expect(by[rw].level).toBe("assembly");
  });

  it("lists rows depth first and hides what's inside collapsed items", () => {
    const { p, sat, eps, aocs, rw } = tree();
    expect(treeRows(itemsOf(p)).map((r) => [r.item.id, r.depth])).toEqual([
      [sat, 0],
      [eps, 1],
      [aocs, 1],
      [rw, 2],
    ]);
    expect(treeRows(itemsOf(p), new Set([aocs])).map((r) => r.item.id)).toEqual([sat, eps, aocs]);
  });

  it("removes an item with everything inside it", () => {
    const { p, sat, eps, aocs } = tree();
    expect(itemsOf(removeItem(p, aocs)).map((i) => i.id)).toEqual([sat, eps]);
  });

  it("moves items among their siblings only", () => {
    const { p, sat, eps, aocs, rw } = tree();
    const q = moveItem(p, aocs, -1);
    expect(treeRows(itemsOf(q)).map((r) => r.item.id)).toEqual([sat, aocs, rw, eps]);
    expect(moveItem(p, sat, -1)).toBe(p);
  });

  it("never offers an item as its own parent", () => {
    const { p, sat, eps, aocs, rw } = tree();
    expect(parentChoices(itemsOf(p), aocs).map((i) => i.id)).toEqual([sat, eps]);
    expect(parentChoices(itemsOf(p), rw).map((i) => i.id)).toEqual([sat, eps, aocs]);
  });

  it("duplicates a subtree with fresh ids", () => {
    const { p, aocs } = tree();
    const [q, copy] = duplicateItem(p, aocs);
    const items = itemsOf(q);
    expect(items).toHaveLength(6);
    expect(items.find((i) => i.id === copy)?.name).toBe("New subsystem copy");
    expect(items.filter((i) => i.parent === copy)).toHaveLength(1);
  });
});

describe("development models", () => {
  it("names revisions A, B ... per model level", () => {
    const m = (level: string, rev: string) => ({ level, rev }) as SystemModel;
    expect(nextRev([], "EM")).toBe("A");
    expect(nextRev([m("EM", "A"), m("EM", "b"), m("QM", "C")], "EM")).toBe("C");
  });

  it("freezes the model shown and brings another one back", () => {
    let { p, rw } = tree();
    p = { ...p, blocks: [block("fpga")] };
    let em: string, emB: string;
    [p, em] = newModel(p, "EM");
    expect(p.system?.models?.[0]).toMatchObject({ level: "EM", rev: "A", status: "planned" });
    expect(p.system?.models?.[0].snapshot).toBeUndefined();

    // rev B: the reaction wheels go to 4, a block is added
    [p, emB] = newModel(p, "EM");
    p = updateItem(p, rw, { qty: 4 });
    p = { ...p, blocks: [...p.blocks, block("ddr")] };
    expect(p.system?.models?.map((m) => m.rev)).toEqual(["A", "B"]);

    p = switchModel(p, em);
    expect(p.system?.active_model).toBe(em);
    expect(itemsOf(p).find((i) => i.id === rw)?.qty).toBeUndefined();
    expect(p.blocks.map((b) => b.id)).toEqual(["fpga"]);
    expect(p.system?.models?.find((m) => m.id === em)?.snapshot).toBeUndefined();

    p = switchModel(p, emB);
    expect(itemsOf(p).find((i) => i.id === rw)?.qty).toBe(4);
    expect(p.blocks.map((b) => b.id)).toEqual(["fpga", "ddr"]);

    expect(removeModel(p, emB)).toBe(p); // the one shown stays
    expect(removeModel(p, em).system?.models).toHaveLength(1);
  });
});
