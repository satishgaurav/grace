import { describe, expect, it } from "vite-plus/test";
import { newProject } from "./project";
import {
  addInterface,
  addItem,
  boardSize,
  diagramLines,
  interfacesOf,
  removeInterface,
  showBoard,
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

describe("boards", () => {
  it("swaps an item's board into the editor and back, losing nothing", () => {
    let { p, eps, rw } = tree();
    p = { ...p, blocks: [block("root")] }; // the project's own board
    p = showBoard(p, eps);
    expect(p.blocks).toEqual([]);
    expect(p.system?.board_item).toBe(eps);
    expect(p.system?.root_board?.blocks.map((b) => b.id)).toEqual(["root"]);
    p = { ...p, blocks: [block("pcdu")] }; // drawn on EPS's board
    p = showBoard(p, rw);
    expect(
      itemsOf(p)
        .find((i) => i.id === eps)
        ?.board?.blocks.map((b) => b.id),
    ).toEqual(["pcdu"]);
    expect(boardSize(p, eps)).toBe(1);
    p = showBoard(p, eps);
    expect(p.blocks.map((b) => b.id)).toEqual(["pcdu"]);
    expect(itemsOf(p).find((i) => i.id === eps)?.board).toBeUndefined();
    p = showBoard(p, null);
    expect(p.blocks.map((b) => b.id)).toEqual(["root"]);
    expect(showBoard(p, "nope")).toBe(p);
  });

  it("gives a project's board to its first item", () => {
    const p = { ...newProject(), blocks: [block("fpga")] };
    const [q, id] = addItem(p, null);
    expect(q.system?.board_item).toBe(id);
    expect(q.blocks).toHaveLength(1);
  });

  it("removing the item whose board is shown puts the project's board back", () => {
    let { p, eps } = tree();
    p = showBoard(p, eps);
    p = { ...p, blocks: [block("pcdu")] };
    p = removeItem(p, eps);
    expect(p.system?.board_item).toBeNull();
    expect(p.blocks).toEqual([]);
  });

  it("models keep every board and the lines", () => {
    let { p, eps, aocs } = tree();
    let a: string;
    [p, a] = newModel(p, "EM");
    p = showBoard(p, eps);
    p = { ...p, blocks: [block("pcdu")] };
    p = addInterface(p, eps, aocs, "power")[0];
    [p] = newModel(p, "EM");
    p = removeInterface(p, interfacesOf(p)[0].id);
    p = { ...p, blocks: [] };
    p = switchModel(p, a);
    expect(interfacesOf(p)).toHaveLength(1);
    expect(boardSize(p, eps)).toBe(1);
  });
});

describe("diagram lines", () => {
  it("draws lines between the children holding their ends, and ports for items outside", () => {
    let { p, sat, eps, aocs, rw } = tree();
    let wheel: string;
    [p, wheel] = addItem(p, rw);
    p = addInterface(p, eps, wheel, "power")[0]; // reaches deep into AOCS
    p = addInterface(p, eps, aocs, "data")[0];
    p = addInterface(p, rw, wheel, "mechanical")[0]; // inside AOCS only
    const items = itemsOf(p);
    const top = diagramLines(items, interfacesOf(p), sat);
    expect(top.pairs).toHaveLength(1);
    expect(top.pairs[0].lines.map((x) => x.type)).toEqual(["power", "data"]);
    expect(top.ports.size).toBe(0);
    const inside = diagramLines(items, interfacesOf(p), aocs);
    expect(inside.pairs.map((x) => [x.a, x.b])).toEqual([[`port:${eps}`, rw]]);
    expect([...inside.ports.keys()]).toEqual([eps]);
    // a duplicate keeps its lines among what it copied
    const [q] = duplicateItem(p, rw);
    expect(interfacesOf(q)).toHaveLength(4);
  });
});
