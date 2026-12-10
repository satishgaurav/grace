import { beforeEach, describe, expect, it } from "vite-plus/test";
import { copy, cut, duplicate, paste } from "./clipboard";
import {
  acceptSuggestions,
  addLink,
  linkError,
  arrange,
  movePort,
  reorderPorts,
  addGroup,
  copySelection,
  pasteClip,
  blockFromTemplate,
  groupOf,
  removeBlocks,
  splitBranches,
  updateGroup,
  wireParallel,
  groupBuses,
  connectBus,
  setBusOffset,
  connect,
  connectError,
  nIn,
  nOut,
  newProject,
  pushPartReliability,
  setPorts,
  setStages,
  linksOf,
  updateLink,
  stagesOf,
  routesOf,
  addRoute,
  removeStage,
  parseFnNode,
  fnNodeId,
  uniqueName,
  namedStandard,
  suggestStandard,
  reverseLink,
  lanesFor,
} from "./project";
import { useStore, useView } from "./store";
import type { Block, Kind, Project, Schema, SignalLink } from "./types";

const block = (
  id: string,
  kind: Kind,
  ports: Block["ports"] = [{ name: "P" }],
  params = {},
): Block => ({
  id,
  kind,
  name: id,
  x: 0,
  y: 0,
  scale: 1,
  state_overrides: {},
  params,
  ports,
});

function tree(): Project {
  return {
    ...newProject(),
    blocks: [
      block("S", "source"),
      block("R", "regulator", [{ name: "A" }, { name: "B" }]),
      block("L", "load", [
        { name: "VDD", redundancy: "single" },
        { name: "VIO", redundancy: "hot_shared" },
      ]),
    ],
  };
}

describe("ports and connections follow the engine's rules", () => {
  it("counts ports per kind like model.Block", () => {
    const [s, r, l] = tree().blocks;
    expect([nIn(s), nOut(s)]).toEqual([0, 1]);
    expect([nIn(r), nOut(r)]).toEqual([1, 2]);
    expect([nIn(l), nOut(l)]).toEqual([2, 0]);
    expect([nIn(block("W", "switch")), nOut(block("W", "switch"))]).toEqual([1, 1]);
  });

  it("allows one driver per input unless the input has a redundancy mode", () => {
    let p = connect(tree(), { src: "S", src_port: 0, dst: "R", dst_port: 0 });
    p = connect(p, { src: "R", src_port: 0, dst: "L", dst_port: 0 });
    expect(connectError(p, { src: "R", src_port: 1, dst: "L", dst_port: 0 })).toMatch(
      /already driven/,
    );
    p = connect(p, { src: "R", src_port: 0, dst: "L", dst_port: 1 });
    expect(connectError(p, { src: "R", src_port: 1, dst: "L", dst_port: 1 })).toBeNull(); // hot_shared
    expect(connectError(p, { src: "R", src_port: 0, dst: "L", dst_port: 1 })).toMatch(
      /already connected/,
    );
  });

  it("rejects self-connections, missing ports and loops", () => {
    const p = connect(tree(), { src: "S", src_port: 0, dst: "R", dst_port: 0 });
    expect(connectError(p, { src: "R", src_port: 0, dst: "R", dst_port: 0 })).toMatch(/itself/);
    expect(connectError(p, { src: "R", src_port: 5, dst: "L", dst_port: 0 })).toMatch(
      /no such output/,
    );
    expect(connectError(p, { src: "S", src_port: 0, dst: "L", dst_port: 9 })).toMatch(
      /no such input/,
    );
    const withSwitch = { ...p, blocks: [...p.blocks, block("W", "switch")] };
    const looped = connect(withSwitch, { src: "R", src_port: 0, dst: "W", dst_port: 0 });
    expect(connectError(looped, { src: "W", src_port: 0, dst: "R", dst_port: 0 })).toMatch(
      /loop|already driven/,
    );
  });

  it("removing a port drops only the wires to it", () => {
    let p = connect(tree(), { src: "S", src_port: 0, dst: "R", dst_port: 0 });
    p = connect(p, { src: "R", src_port: 0, dst: "L", dst_port: 0 });
    p = connect(p, { src: "R", src_port: 1, dst: "L", dst_port: 1 });
    p = setPorts(p, "R", [{ name: "A" }]);
    expect(p.connections.map((c) => `${c.src}${c.src_port}->${c.dst}${c.dst_port}`)).toEqual([
      "S0->R0",
      "R0->L0",
    ]);
  });
});

describe("blocks", () => {
  it("names are made unique and templates merge onto the kind's defaults", () => {
    const p = tree();
    expect(uniqueName(p, "R")).toBe("R_2");
    const schema = {
      defaults: {
        regulator: { params: { iq: 5e-5, rel_n: 1 }, ports: [{ name: "VOUT", vout: 3.3 }] },
      },
      port_fields: {
        regulator: [
          { key: "vout", default: 3.3 },
          { key: "mode", default: "switching" },
        ],
      },
    } as unknown as Schema;
    const b = blockFromTemplate(
      p,
      schema,
      {
        key: "k",
        category: "c",
        label: "LDO",
        kind: "regulator",
        name: "R",
        params: { iq: 1e-6 },
        ports: [{ name: "OUT", vout: 1.8 }],
        scope: "builtin",
      },
      33,
      47,
    );
    expect(b.name).toBe("R_2");
    expect([b.x, b.y]).toEqual([40, 40]); // snapped to the 20 px grid
    expect(b.params).toEqual({ iq: 1e-6, rel_n: 1 });
    expect(b.ports).toEqual([{ name: "OUT", vout: 1.8, mode: "switching" }]);
  });

  it("same part number shares reliability data unless a block opts out", () => {
    const p: Project = {
      ...newProject(),
      blocks: [
        block("A", "regulator", [{}], { mpn: "LT3045", rel_value: 0.24, t_ref: 55 }),
        block("B", "regulator", [{}], { mpn: " lt3045 ", rel_value: 1 }),
        block("C", "regulator", [{}], { mpn: "LT3045", rel_value: 2, rel_own: true }),
        block("D", "regulator", [{}], { mpn: "LT3042", rel_value: 3 }),
      ],
    };
    const out = pushPartReliability(p, "A").blocks;
    expect(out.map((b) => b.params.rel_value)).toEqual([0.24, 0.24, 2, 3]);
    expect(out[1].params.t_ref).toBe(55);
  });
});

describe("undo / redo", () => {
  beforeEach(() => useStore.getState().load(newProject()));

  it("restores earlier projects and clears redo on a new edit", () => {
    const { edit, undo, redo } = useStore.getState();
    edit((p) => ({ ...p, system_states: ["A"] }));
    edit((p) => ({ ...p, system_states: ["A", "B"] }));
    undo();
    expect(useStore.getState().project.system_states).toEqual(["A"]);
    redo();
    expect(useStore.getState().project.system_states).toEqual(["A", "B"]);
    undo();
    edit((p) => ({ ...p, system_states: ["C"] }));
    expect(useStore.getState().future).toHaveLength(0);
    expect(useStore.getState().dirty).toBe(true);
  });
});

describe("view toggles", () => {
  it("hide and show each pane independently", () => {
    const { toggle } = useView.getState();
    toggle("minimap");
    toggle("palette");
    expect(useView.getState().shown).toEqual({
      minimap: false,
      palette: false,
      results: true,
      properties: true,
      arrange: true,
    });
    toggle("palette");
    expect(useView.getState().shown.palette).toBe(true);
    toggle("arrange");
    expect(useView.getState().shown.arrange).toBe(false);
    toggle("arrange"); // back to the defaults for the next test
    toggle("minimap");
  });

  it("show both kinds of wire until one is picked", () => {
    expect(useView.getState().wires).toBe("both");
    useView.getState().setWires("signal");
    expect(useView.getState().wires).toBe("signal");
    useView.getState().setWires("both");
  });

  it("start following the device's theme and cycle auto -> light -> dark -> auto", () => {
    const { toggleTheme } = useView.getState();
    expect(useView.getState().theme).toBe("system");
    const seen = [1, 2, 3].map(() => (toggleTheme(), useView.getState().theme));
    expect(seen).toEqual(["light", "dark", "system"]);
  });

  it("treat a stored light theme from before version 1 as the old default, not a choice", async () => {
    const migrate = useView.persist.getOptions().migrate!;
    expect(await migrate({ theme: "light" }, 0)).toMatchObject({ theme: "system" });
    expect(await migrate({ theme: "dark" }, 0)).toMatchObject({ theme: "dark" });
    expect(await migrate({ theme: "light" }, 1)).toMatchObject({ theme: "light" });
  });

  it("a saved preference from before a pane existed keeps the new pane shown", async () => {
    localStorage.setItem(
      "powertree-view",
      JSON.stringify({
        state: { shown: { minimap: false, palette: true, results: true, properties: true } },
        version: 0,
      }),
    );
    await useView.persist.rehydrate();
    expect(useView.getState().shown).toMatchObject({ minimap: false, arrange: true });
  });
});

describe("redundancy groups", () => {
  // two chains on one supply: SW1 -> M1 (top) and SW2 -> M2 (below)
  function chains(): Project {
    const at = (b: Block, y: number) => ({ ...b, y });
    const p: Project = {
      ...newProject(),
      blocks: [
        block("UP", "regulator"),
        at(block("SW2", "switch"), 300),
        at(block("M2", "load", [{ name: "VIN", redundancy: "single" }]), 300),
        at(block("SW1", "switch"), 0),
        at(block("M1", "load", [{ name: "VIN", redundancy: "single" }]), 0),
      ],
    };
    return ["SW1", "SW2"].reduce(
      (q, sw, i) =>
        connect(connect(q, { src: "UP", src_port: 0, dst: sw, dst_port: 0 }), {
          src: sw,
          src_port: 0,
          dst: `M${i + 1}`,
          dst_port: 0,
        }),
      p,
    );
  }

  it("splits a selection into branches by its wiring, top to bottom", () => {
    expect(splitBranches(chains(), ["M2", "SW1", "SW2", "M1"])).toEqual([
      ["SW1", "M1"],
      ["SW2", "M2"],
    ]);
    // with the shared supply selected too, everything is connected: one branch, not a group
    expect(splitBranches(chains(), ["UP", "SW1", "M1", "SW2", "M2"])).toHaveLength(1);
  });

  it("creates a group, keeps each block in one group, and follows deletions", () => {
    let p = addGroup(
      chains(),
      [
        ["SW1", "M1"],
        ["SW2", "M2"],
      ],
      { name: "Drive", k: 1, mode: "active" },
    );
    expect(groupOf(p, "M2")).toMatchObject({ branch: 1, group: { name: "Drive", k: 1 } });
    expect(() => addGroup(p, [["M1"], ["UP"]], { name: "", k: 1, mode: "active" })).toThrow(
      /only one/,
    );
    p = updateGroup(p, p.redundancy_groups![0].id, { k: 9 });
    expect(p.redundancy_groups![0].k).toBe(2); // clamped to the branch count
    p = removeBlocks(p, new Set(["M1"]));
    expect(p.redundancy_groups![0].branches).toEqual([["SW1"], ["SW2", "M2"]]);
    p = removeBlocks(p, new Set(["SW1"]));
    expect(p.redundancy_groups).toEqual([]); // one branch left is no longer a group
  });
});

describe("copy and paste", () => {
  // S -> R -> L, with R and L copied (S stays behind)
  function chain(): Project {
    let p: Project = {
      ...newProject(),
      blocks: [
        block("S", "source"),
        block("R", "regulator"),
        block("L", "load", [{ name: "VIN", redundancy: "single" }]),
      ],
    };
    p = connect(p, { src: "S", src_port: 0, dst: "R", dst_port: 0 });
    return connect(p, { src: "R", src_port: 0, dst: "L", dst_port: 0 });
  }

  it("pastes new blocks with unique names, offset, and only the wires between the copies", () => {
    const p = chain();
    const clip = copySelection(p, ["R", "L"])!;
    const { project, ids } = pasteClip(p, clip, 40);
    const copies = project.blocks.filter((b) => ids.includes(b.id));
    expect(copies.map((b) => b.name)).toEqual(["R_2", "L_2"]);
    expect(copies.every((b) => !["R", "L"].includes(b.id) && b.x === 40 && b.y === 40)).toBe(true);
    const [r2, l2] = ids;
    expect(project.connections.filter((c) => ids.includes(c.src) || ids.includes(c.dst))).toEqual([
      { src: r2, src_port: 0, dst: l2, dst_port: 0, priority: 0, share: 1 },
    ]); // R_2 -> L_2 only: the copy isn't wired to S, which wasn't copied
    expect(p.blocks).toHaveLength(3); // the original project is untouched
  });

  it("re-creates a redundancy group the copy fully contains", () => {
    let p: Project = {
      ...newProject(),
      blocks: [block("A", "load", [{ name: "VIN" }]), block("B", "load", [{ name: "VIN" }])],
    };
    p = addGroup(p, [["A"], ["B"]], { name: "Pair", k: 1, mode: "active" });
    const { project, ids } = pasteClip(p, copySelection(p, ["A", "B"])!, 40);
    expect(project.redundancy_groups).toHaveLength(2);
    expect(project.redundancy_groups![1]).toMatchObject({
      name: "Pair copy",
      k: 1,
      branches: [[ids[0]], [ids[1]]],
    });
    expect(copySelection(p, ["A"])!.groups).toEqual([]); // half a group isn't a group
  });

  it("works from the keyboard actions: copy, paste twice, cut, duplicate", () => {
    useStore.getState().load(chain());
    useStore.getState().select(["R", "L"]);
    expect(copy()).toBe(true);
    paste();
    paste();
    const s = useStore.getState();
    expect(s.project.blocks.map((b) => b.name)).toEqual([
      "S",
      "R",
      "L",
      "R_2",
      "L_2",
      "R_3",
      "L_3",
    ]);
    expect(s.project.blocks.find((b) => b.name === "R_3")!.x).toBe(80); // second paste one step further
    expect(s.selected).toHaveLength(2); // the pasted copies are selected
    useStore
      .getState()
      .select(["L_3"].map((n) => useStore.getState().project.blocks.find((b) => b.name === n)!.id));
    cut();
    expect(useStore.getState().project.blocks.map((b) => b.name)).not.toContain("L_3");
    useStore.getState().select(["S"]);
    duplicate();
    expect(useStore.getState().project.blocks.map((b) => b.name)).toContain("S_2");
    useStore.getState().select([]);
    expect(copy()).toBe(false); // nothing selected: leave Cmd+C to the browser
  });
});

describe("align and distribute", () => {
  // three blocks of different sizes, scattered
  const sizes = {
    A: { width: 100, height: 50 },
    B: { width: 200, height: 80 },
    C: { width: 100, height: 60 },
  };
  const scattered = (): Project => ({
    ...newProject(),
    blocks: [
      { ...block("A", "load"), x: 0, y: 0 },
      { ...block("B", "load"), x: 300, y: 100 },
      { ...block("C", "load"), x: 900, y: 40 },
    ],
  });
  const at = (p: Project) => Object.fromEntries(p.blocks.map((b) => [b.id, [b.x, b.y]]));

  it("aligns edges and centres to the selection's bounding box", () => {
    const ids = ["A", "B", "C"];
    expect(at(arrange(scattered(), ids, "left", sizes))).toEqual({
      A: [0, 0],
      B: [0, 100],
      C: [0, 40],
    });
    expect(at(arrange(scattered(), ids, "right", sizes))).toEqual({
      A: [900, 0],
      B: [800, 100],
      C: [900, 40],
    });
    expect(at(arrange(scattered(), ids, "top", sizes))).toEqual({
      A: [0, 0],
      B: [300, 0],
      C: [900, 0],
    });
    expect(at(arrange(scattered(), ids, "bottom", sizes))).toEqual({
      A: [0, 130],
      B: [300, 100],
      C: [900, 120],
    });
    // box spans y 0..180: centre 90
    expect(at(arrange(scattered(), ids, "vmiddle", sizes))).toEqual({
      A: [0, 65],
      B: [300, 50],
      C: [900, 60],
    });
    expect(at(arrange(scattered(), ids, "hcenter", sizes)).B).toEqual([400, 100]); // centre of 0..1000
  });

  it("distributes with equal gaps, keeping the first and last block in place", () => {
    const p = arrange(scattered(), ["A", "B", "C"], "hspace", sizes);
    // span 0..1000 holds 400 px of blocks: two gaps of 300
    expect(at(p)).toEqual({ A: [0, 0], B: [400, 100], C: [900, 40] });
  });

  it("spreads out blocks that overlap instead of stacking them", () => {
    const tight: Project = {
      ...newProject(),
      blocks: ["A", "B", "C"].map((id, i) => ({ ...block(id, "load"), x: 0, y: i * 10 })),
    };
    const p = arrange(tight, ["A", "B", "C"], "vspace", sizes);
    expect(p.blocks.map((b) => b.y)).toEqual([0, 70, 170]); // 50 + 20 gap, then 80 + 20 gap
  });

  it("needs two blocks to align and three to distribute; other blocks never move", () => {
    const p = scattered();
    expect(arrange(p, ["A"], "left", sizes)).toBe(p);
    expect(arrange(p, ["A", "C"], "hspace", sizes)).toBe(p);
    expect(at(arrange(p, ["A", "C"], "top", sizes)).B).toEqual([300, 100]);
  });
});

describe("reordering and removing rails", () => {
  // load L with rails A_IN, B_IN, C_IN fed by A, B, C
  const fed = (): Project => {
    const reg = (id: string) => ({ ...block(id, "regulator"), ports: [{ name: `${id}_OUT` }] });
    const L = {
      ...block("L", "load"),
      ports: [{ name: "A_IN" }, { name: "B_IN" }, { name: "C_IN" }],
    };
    const w = (src: string, port: number) => ({
      src,
      src_port: 0,
      dst: "L",
      dst_port: port,
      priority: 0,
      share: 1,
    });
    return {
      ...newProject(),
      blocks: [reg("A"), reg("B"), reg("C"), L],
      connections: [w("A", 0), w("B", 1), w("C", 2)],
    };
  };
  const wiring = (p: Project) => {
    const L = p.blocks.find((b) => b.id === "L")!;
    return Object.fromEntries(p.connections.map((c) => [c.src, L.ports[c.dst_port]?.name]));
  };

  it("moves a rail and its wire together", () => {
    const p = movePort(fed(), "L", 2, 0);
    expect(p.blocks.find((b) => b.id === "L")!.ports.map((x) => x.name)).toEqual([
      "C_IN",
      "A_IN",
      "B_IN",
    ]);
    expect(wiring(p)).toEqual({ A: "A_IN", B: "B_IN", C: "C_IN" });
  });

  it("removing a middle rail keeps the wires below it on their own rails", () => {
    const p = reorderPorts(fed(), "L", [0, 2]);
    expect(p.connections).toHaveLength(2);
    expect(wiring(p)).toEqual({ A: "A_IN", C: "C_IN" });
  });

  it("moves a regulator's outputs with their wires", () => {
    const P: Project = {
      ...newProject(),
      blocks: [
        { ...block("R", "regulator"), ports: [{ name: "O1" }, { name: "O2" }] },
        block("X", "load"),
        block("Y", "load"),
      ],
      connections: [
        { src: "R", src_port: 0, dst: "X", dst_port: 0, priority: 0, share: 1 },
        { src: "R", src_port: 1, dst: "Y", dst_port: 0, priority: 0, share: 1 },
      ],
    };
    const q = movePort(P, "R", 0, 1);
    const R = q.blocks.find((b) => b.id === "R")!;
    expect(Object.fromEntries(q.connections.map((c) => [c.dst, R.ports[c.src_port].name]))).toEqual(
      { X: "O1", Y: "O2" },
    );
  });
});

describe("signal links", () => {
  const base = (): Project => ({
    ...newProject(),
    blocks: [block("OSC", "load"), block("S1", "load"), block("S2", "load")],
  });

  it("adds the ticked KiCad suggestions as links and drops the rest", () => {
    const why = "Y1 OUT -> U2 MCLK";
    const p: Project = {
      ...addLink(base(), "OSC", "S2", "CLK"),
      link_suggestions: [
        { provider: "OSC", dependent: "S1", label: "CLK", why },
        { provider: "OSC", dependent: "S2", label: "CLK", why }, // already linked: skipped
        { provider: "S1", dependent: "S2", label: "EN", why },
      ],
    };
    const q = acceptSuggestions(p, new Set([0, 1]));
    expect(q.link_suggestions).toBeUndefined();
    expect(q.signal_links?.map((l) => `${l.provider}>${l.dependent}`)).toEqual([
      "OSC>S2",
      "OSC>S1",
    ]);
    expect(acceptSuggestions(p, new Set()).signal_links).toHaveLength(1);
    expect(removeBlocks(p, new Set(["S1"])).link_suggestions).toHaveLength(1);
  });

  it("refuses self-links and duplicates", () => {
    const p = addLink(base(), "OSC", "S1", " CLK ");
    expect(p.signal_links).toMatchObject([{ provider: "OSC", dependent: "S1", label: "CLK" }]);
    expect(linkError(p, "OSC", "S1")).toMatch(/already/);
    expect(linkError(p, "S1", "S1")).toMatch(/itself/);
    expect(() => addLink(p, "OSC", "S1")).toThrow();
  });

  it("go when either block is deleted", () => {
    const p = addLink(addLink(base(), "OSC", "S1"), "OSC", "S2");
    expect(removeBlocks(p, new Set(["S1"])).signal_links).toHaveLength(1);
    expect(removeBlocks(p, new Set(["OSC"])).signal_links).toHaveLength(0);
  });

  it("are copied with the blocks they join", () => {
    const p = addLink(base(), "OSC", "S1", "CLK");
    const clip = copySelection(p, ["OSC", "S1"])!;
    const { project, ids } = pasteClip(p, clip, 40);
    const copies = project.signal_links!.filter((l) => ids.includes(l.provider));
    expect(copies).toHaveLength(1);
    expect(ids).toContain(copies[0].dependent);
    expect(copies[0].label).toBe("CLK");
  });

  it("put a branch's own oscillator in its redundancy branch", () => {
    // two sensors each with its own clock, no power wires inside the selection
    const p = addLink(
      addLink({ ...base(), blocks: [...base().blocks, block("OSC2", "load")] }, "OSC", "S1"),
      "OSC2",
      "S2",
    );
    const branches = splitBranches(p, ["OSC", "S1", "OSC2", "S2"]).map((br) => [...br].sort());
    expect(branches).toEqual(
      expect.arrayContaining([
        ["OSC", "S1"],
        ["OSC2", "S2"],
      ]),
    );
    expect(branches).toHaveLength(2);
  });
});

describe("wire a redundancy group in parallel", () => {
  const reg = (id: string, vout: number): Block => ({
    ...block(id, "regulator"),
    ports: [{ name: "VOUT", vout, mode: "switching" }],
  });
  const src = (id: string): Block => ({ ...block(id, "source"), ports: [{ name: "12V", v: 12 }] });
  const wire = (s: string, d: string, dp = 0) => ({
    src: s,
    src_port: 0,
    dst: d,
    dst_port: dp,
    priority: 0,
    share: 1,
  });
  const base = (mode: "active" | "standby", vout2 = 3.6): Project => ({
    ...newProject(),
    blocks: [
      src("S1"),
      reg("B1", 3.6),
      src("S2"),
      reg("B2", vout2),
      reg("PMIC", 1.2),
      block("LDO_LOAD", "load"),
    ],
    connections: [wire("S1", "B1"), wire("S2", "B2"), wire("B1", "PMIC"), wire("B1", "LDO_LOAD")],
    redundancy_groups: [
      {
        id: "g",
        name: "G",
        mode,
        k: 1,
        branches: [
          ["S2", "B2"],
          ["S1", "B1"],
        ],
      },
    ],
  });

  it("feeds every input the group feeds from each branch, shared when active", () => {
    const { project: p, added, problems } = wireParallel(base("active"), "g");
    expect([added, problems]).toEqual([2, []]);
    const into = (d: string) =>
      p.connections.filter((c) => c.dst === d).map((c) => `${c.src}@${c.priority}`);
    expect(into("PMIC")).toEqual(["B1@0", "B2@1"]);
    expect(into("LDO_LOAD")).toEqual(["B1@0", "B2@1"]);
    expect(p.blocks.find((b) => b.id === "PMIC")!.params.vin_redundancy).toBe("hot_shared");
    expect(p.blocks.find((b) => b.id === "LDO_LOAD")!.ports[0].redundancy).toBe("hot_shared");
    expect(wireParallel(p, "g").added).toBe(0); // already parallel
  });

  it("joins the parallel wires at one junction per set of branch outputs", () => {
    expect(groupBuses(base("active"))).toEqual([]); // only one branch feeds them yet
    const buses = groupBuses(wireParallel(base("active"), "g").project);
    expect(buses).toHaveLength(1);
    expect(buses[0].sources).toEqual([
      { src: "B2", src_port: 0 },
      { src: "B1", src_port: 0 },
    ]); // branch order
    expect(buses[0].targets.map((t) => t.dst)).toEqual(["PMIC", "LDO_LOAD"]);
    expect(buses[0].conns).toHaveLength(4);
  });

  it("remembers where a bus bar was moved, per set of branch outputs", () => {
    const p = wireParallel(base("active"), "g").project;
    const key = groupBuses(p)[0].key;
    const moved = setBusOffset(p, "g", key, { dx: 40, dy: -20 });
    expect(moved.redundancy_groups![0].bus_offsets).toEqual({ [key]: { dx: 40, dy: -20 } });
    expect(groupBuses(moved)[0].key).toBe(key); // same wiring, same bar
    expect(setBusOffset(moved, "g", key, null).redundancy_groups![0].bus_offsets).toEqual({});
    const long = setBusOffset(moved, "g", key, { dx: 40, dy: -50, h: 120 }); // an end dragged out
    expect(long.redundancy_groups![0].bus_offsets![key]).toEqual({ dx: 40, dy: -50, h: 120 });
  });

  it("wires a new input from the bus: every branch, in the order the bus runs them, on the group's mode", () => {
    const p = wireParallel(base("standby"), "g").project;
    const extra: Project = { ...p, blocks: [...p.blocks, reg("PMIC_2", 1.2)] };
    const q = connectBus(extra, groupBuses(extra)[0], "PMIC_2", 0);
    expect(
      q.connections.filter((c) => c.dst === "PMIC_2").map((c) => `${c.src}@${c.priority}`),
    ).toEqual(["B1@0", "B2@1"]); // B1 already runs the bus (wired first), so it runs PMIC_2 too
    expect(q.blocks.find((b) => b.id === "PMIC_2")!.params.vin_redundancy).toBe("cold_standby");
    expect(groupBuses(q)[0].targets.map((t) => t.dst)).toContain("PMIC_2"); // drawn through the same bar
    expect(() => connectBus(q, groupBuses(q)[0], "B1", 0)).toThrow(/outside its redundancy group/);
  });

  it("moves the inputs to the group's new mode when it changes", () => {
    const p = wireParallel(base("active"), "g").project;
    const mode = (q: Project) => [
      q.blocks.find((b) => b.id === "PMIC")!.params.vin_redundancy,
      q.blocks.find((b) => b.id === "LDO_LOAD")!.ports[0].redundancy,
    ];
    const sb = updateGroup(p, "g", { mode: "standby" });
    expect(mode(sb)).toEqual(["cold_standby", "cold_standby"]);
    expect(mode(updateGroup(sb, "g", { mode: "active" }))).toEqual(["hot_shared", "hot_shared"]);
    expect(updateGroup(p, "g", { k: 2 })).toMatchObject({ blocks: p.blocks }); // only a mode change does this
  });

  it("makes the other branches spares in standby, and reports an output that doesn't match", () => {
    const sb = wireParallel(base("standby"), "g").project;
    expect(sb.blocks.find((b) => b.id === "PMIC")!.params.vin_redundancy).toBe("cold_standby");
    const r = wireParallel(base("active", 5), "g");
    expect(r.added).toBe(0);
    expect(r.problems[0]).toMatch(/branch 1 has no regulator 3.6 V output/);
  });
});

describe("reordering a processor's pipeline stages", () => {
  const withStages = (payloads: SignalLink["payload"][]): Project => {
    let p: Project = {
      ...newProject(),
      blocks: ["F", "A", "B", "C"].map((id) => ({
        id,
        kind: "load" as const,
        name: id,
        x: 0,
        y: 0,
        scale: 1,
        state_overrides: {},
        params: id === "F" ? { data_role: "processor" } : {},
        ports: [],
      })),
    };
    ["A", "B", "C"].forEach((to, i) => {
      p = addLink(p, "F", to);
      p = updateLink(p, linksOf(p)[i].id, { data: true, payload: payloads[i] });
    });
    return p;
  };
  const stages = [{ name: "drop" }, { name: "compress" }, { name: "packets" }];
  const payloads = (p: Project) => linksOf(p).map((l) => l.payload);

  it("keeps each link on the stage it took the data after", () => {
    const p = withStages(["stage:1", "stage:2", "processed"]);
    // drop moved from first to last: [compress, packets, drop]
    const next = setStages(p, "F", [stages[1], stages[2], stages[0]], [2, 0, 1]);
    expect(payloads(next)).toEqual(["stage:3", "stage:1", "processed"]);
    const saved = next.blocks[0].params.data_stages as { name: string; id: string }[];
    expect(saved.map((x) => x.name)).toEqual(["compress", "packets", "drop"]);
    expect(saved.every((x) => x.id)).toBe(true); // routes and links refer to functions by id
  });

  it("moves a link to the stage before when its stage is removed, or to the raw input", () => {
    const p = withStages(["stage:1", "stage:2", "stage:3"]);
    const next = setStages(p, "F", [stages[1], stages[2]], [null, 0, 1]); // drop removed
    expect(payloads(next)).toEqual(["raw", "stage:1", "stage:2"]);
    const next2 = setStages(p, "F", [stages[0], stages[2]], [0, null, 1]); // compress removed
    expect(payloads(next2)).toEqual(["stage:1", "stage:1", "stage:2"]);
  });
});

describe("functions inside a processor", () => {
  const proc = (): Project => ({
    ...newProject(),
    blocks: [
      {
        id: "F",
        kind: "load",
        name: "F",
        x: 0,
        y: 0,
        scale: 1,
        state_overrides: {},
        params: {
          data_role: "processor",
          data_stages: [{ name: "a" }, { name: "b" }, { name: "c" }],
        },
        ports: [],
      },
    ],
  });

  it("reads saved functions with ids and a chain of routes until routes are drawn", () => {
    const p = proc();
    expect(stagesOf(p.blocks[0].params).map((x) => x.id)).toEqual(["s1", "s2", "s3"]);
    expect(routesOf(p.blocks[0].params)).toEqual({
      explicit: false,
      routes: [
        { from: "s1", to: "s2" },
        { from: "s2", to: "s3" },
      ],
    });
  });

  it("adds a parallel route, keeping the chain it had", () => {
    const p = addRoute(proc(), "F", "s1", "s3");
    expect(routesOf(p.blocks[0].params).routes).toEqual([
      { from: "s1", to: "s2" },
      { from: "s2", to: "s3" },
      { from: "s1", to: "s3" },
    ]);
  });

  it("removes a function with its routes, and links to it attach to the processor", () => {
    let p = proc();
    p = { ...p, blocks: [...p.blocks, { ...p.blocks[0], id: "N", name: "N", params: {} }] };
    p = addLink(p, "F", "N");
    p = updateLink(p, linksOf(p)[0].id, { data: true, src_fn: "s2" });
    p = removeStage(p, "F", "s2");
    expect(stagesOf(p.blocks[0].params).map((x) => x.name)).toEqual(["a", "c"]);
    expect(routesOf(p.blocks[0].params).routes).toEqual([]);
    expect(linksOf(p)[0].src_fn).toBeUndefined();
  });

  it("names function nodes on the canvas and reads them back", () => {
    expect(parseFnNode(fnNodeId("F", "s2"))).toEqual({ block: "F", fn: "s2" });
    expect(parseFnNode("F")).toBeNull();
  });
});

describe("copying functions inside a processor", () => {
  const fpga = (): Project => ({
    ...newProject(),
    blocks: [
      block("F", "load", [{ name: "P" }], {
        data_role: "processor",
        data_stages: [
          { id: "ram", name: "RAM controller", kind: "pass", count: 1 },
          { id: "cmp", name: "Compression", kind: "reduce", ratio: 2, x: 300, y: 140 },
        ],
        data_routes: [{ from: "ram", to: "cmp" }],
      }),
    ],
  });

  it("pastes unconnected copies with their own ids and names, keeping routes between copies", () => {
    useStore.getState().load(fpga(), "f.json");
    useStore.getState().select([fnNodeId("F", "ram"), fnNodeId("F", "cmp")]);
    expect(copy()).toBe(true);
    expect(paste()).toBe(true);
    const b = useStore.getState().project.blocks[0];
    const st = stagesOf(b.params);
    expect(st.map((x) => x.name)).toEqual([
      "RAM controller",
      "Compression",
      "RAM controller (copy)",
      "Compression (copy)",
    ]);
    expect(new Set(st.map((x) => x.id)).size).toBe(4);
    expect(st[3]).toMatchObject({ x: 324, y: 164, ratio: 2 }); // placed by hand: a step away
    const routes = routesOf(b.params).routes;
    expect(routes).toContainEqual({ from: st[2].id, to: st[3].id });
    expect(routes.filter((r) => r.to === st[2].id)).toEqual([]); // the copy starts unwired
    expect(useStore.getState().selected).toEqual([
      fnNodeId("F", st[2].id),
      fnNodeId("F", st[3].id),
    ]);
    paste();
    expect(stagesOf(useStore.getState().project.blocks[0].params)[4].name).toBe(
      "RAM controller (copy 2)",
    );
  });
});

describe("copying blocks on the data path", () => {
  it("keeps the data links' settings and moves the Data-view place too", () => {
    const p: Project = {
      ...newProject(),
      blocks: [
        block("A", "load", [{ name: "P" }], {
          data_role: "processor",
          data_pos: { x: 100, y: 50 },
        }),
        block("B", "load", [{ name: "P" }], { data_role: "storage" }),
      ],
      signal_links: [
        {
          id: "l1",
          provider: "A",
          dependent: "B",
          label: "nand",
          data: true,
          standard: "Memory / NAND bus",
          src_fn: "nc",
          read_back: true,
          own_fwd: 1000,
        },
      ],
    };
    const { project, ids } = pasteClip(p, copySelection(p, ["A", "B"])!, 40);
    const link = linksOf(project).find((l) => l.provider === ids[0])!;
    expect(link).toMatchObject({
      dependent: ids[1],
      label: "nand",
      data: true,
      standard: "Memory / NAND bus",
      src_fn: "nc",
      read_back: true,
      own_fwd: 1000,
    });
    expect(link.id).not.toBe("l1");
    expect(project.blocks.find((b) => b.id === ids[0])!.params.data_pos).toEqual({ x: 140, y: 90 });
  });
});

describe("pasting on the Data view", () => {
  it("puts the copies next to where the originals are drawn there", async () => {
    const { setDataPlaces } = await import("./dataPlaces");
    const p: Project = {
      ...newProject(),
      blocks: [block("PHY", "load", [{ name: "P" }], { data_role: "none" })],
    };
    useStore.getState().load(p, "p.json");
    useView.getState().setWires("data");
    setDataPlaces(new Map([["PHY", { x: 500, y: 300 }]])); // the automatic layout put it here
    useStore.getState().select(["PHY"]);
    expect(copy()).toBe(true);
    expect(paste()).toBe(true);
    const copyOf = useStore.getState().project.blocks[1];
    expect(copyOf.params.data_pos).toEqual({ x: 540, y: 340 });
    useView.getState().setWires("both");
  });
});

describe("a new data link's interface and turning a link round", () => {
  const fpga = block("F", "load", [{ name: "P" }], {
    data_role: "processor",
    data_stages: [
      { id: "eth", name: "10G Ethernet MAC", kind: "pass" },
      { id: "hk", name: "HK SPI master", kind: "control" },
      { id: "nc", name: "NAND controller", kind: "pass" },
    ],
  });
  const p = (): Project => ({
    ...newProject(),
    blocks: [
      fpga,
      block("PHY", "load", [{ name: "P" }], { data_role: "none" }),
      block("OBC", "load", [{ name: "P" }], { data_role: "none" }),
      block("OBC2", "load", [{ name: "P" }], { data_role: "none" }),
      block("TX", "load", [{ name: "P" }], { data_role: "downlink" }),
      block("NAND", "load", [{ name: "P" }], { data_role: "storage" }),
      block("CFG", "load", [{ name: "P" }], { data_role: "config" }),
      block("ADC", "load", [{ name: "P" }], { data_role: "producer" }),
    ],
    signal_links: [
      {
        id: "l1",
        provider: "F",
        dependent: "PHY",
        label: "",
        data: true,
        standard: "Ethernet 10G",
      },
      {
        id: "l2",
        provider: "OBC",
        dependent: "TX",
        label: "",
        data: true,
        standard: "SERDES 8b/10b",
      },
    ],
  });

  it("follows the function's name, the chain, the far block's other links and the roles", () => {
    expect(namedStandard("10G Ethernet MAC")).toBe("Ethernet 10G");
    expect(namedStandard("SpaceWire codec (TC/HK)")).toBe("SpaceWire");
    expect(namedStandard("Sensor SPI master")).toBe("SPI");
    expect(suggestStandard(p(), { block: "F", fn: "eth" }, { block: "OBC" })).toBe("Ethernet 10G");
    expect(suggestStandard(p(), { block: "F", fn: "hk" }, { block: "ADC" })).toBe("SPI");
    expect(suggestStandard(p(), { block: "PHY" }, { block: "OBC" })).toBe("Ethernet 10G"); // the chain
    expect(suggestStandard(p(), { block: "OBC2" }, { block: "TX" })).toBe("SERDES 8b/10b"); // as into TX
    expect(suggestStandard(p(), { block: "F", fn: "nc" }, { block: "NAND" })).toBe(
      "Memory / NAND bus",
    );
    expect(suggestStandard(p(), { block: "CFG" }, { block: "F" })).toBe("Quad SPI");
    expect(suggestStandard(p(), { block: "F" }, { block: "ADC" })).toBe("SPI");
  });

  it("reverses a link with its functions", () => {
    const q: Project = {
      ...p(),
      signal_links: [
        {
          id: "r",
          provider: "NAND",
          dependent: "F",
          label: "",
          data: true,
          dst_fn: "nc",
          read_back: true,
        },
      ],
    };
    const l = linksOf(reverseLink(q, "r"))[0];
    expect(l).toMatchObject({ provider: "F", dependent: "NAND", src_fn: "nc", read_back: true });
    expect(l.dst_fn).toBeUndefined();
  });
});

describe("a new link from something that makes data", () => {
  it("uses its usual interface and enough lanes", () => {
    const p: Project = {
      ...newProject(),
      blocks: [
        block("ADC", "load", [{ name: "P" }], {
          data_role: "producer",
          data_channels: [{ type: "samples", adc_ch: 2, sps: 125e6, bits: 14 }],
        }),
        block("F", "load", [{ name: "P" }], { data_role: "processor" }),
      ],
    };
    expect(suggestStandard(p, { block: "ADC" }, { block: "F" })).toBe("LVDS (raw)");
    // 3.5 Gbit/s over 1 Gbit/s LVDS lanes, 80 % busy at most: 5 lanes
    expect(lanesFor("LVDS (raw)", 1e9, 1, 3.5e9)).toBe(5);
    expect(lanesFor("SpaceWire", 200e6, 0.75, 1e9)).toBeNull(); // no lanes to add
    expect(lanesFor("LVDS (raw)", 1e9, 1, 0.5e9)).toBeNull(); // one is enough
  });
});
