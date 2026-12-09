import { describe, expect, it } from "vite-plus/test";
import { FN_TOP, layoutFunctions } from "./fnLayout";

describe("functions laid out inside a processor", () => {
  it("puts the functions in one row, in list order, whatever their routes", () => {
    const l = layoutFunctions([{ id: "ram" }, { id: "pre" }, { id: "cmp" }, { id: "nc" }]);
    const x = (id: string) => l.at.get(id)!.x;
    expect(x("ram")).toBeLessThan(x("pre"));
    expect(x("pre")).toBeLessThan(x("cmp"));
    expect(x("cmp")).toBeLessThan(x("nc"));
    for (const id of ["ram", "pre", "cmp", "nc"]) expect(l.at.get(id)!.y).toBe(FN_TOP);
    expect(l.width).toBeGreaterThan(x("nc"));
  });

  it("doesn't put a new function on one the user moved into the row", () => {
    const l = layoutFunctions([{ id: "a" }, { id: "b", x: 254, y: 132 }, { id: "c" }]);
    expect(l.at.get("b")).toEqual({ x: 254, y: 132 });
    const xs = ["a", "b", "c"].map((id) => l.at.get(id)!.x).sort((p, q) => p - q);
    expect(xs[1] - xs[0]).toBeGreaterThanOrEqual(176);
    expect(xs[2] - xs[1]).toBeGreaterThanOrEqual(176);
  });

  it("keeps a function where the user put it", () => {
    const l = layoutFunctions([{ id: "a", x: 300, y: 200 }]);
    expect(l.at.get("a")).toEqual({ x: 300, y: 200 });
    expect(l.height).toBeGreaterThan(200);
  });
});

describe("the Data view's own layout", () => {
  const box = (
    id: string,
    role: string,
    to: string[] = [],
    ctl: string[] = [],
    width = 224,
    height = 150,
  ) => ({ id, role, x: 0, y: 0, width, height, to, ctl });
  const apart = (at: Map<string, { x: number; y: number }>, size: (id: string) => number[]) => {
    const ids = [...at.keys()];
    for (const p of ids)
      for (const q of ids) {
        if (p >= q) continue;
        const [a, b] = [at.get(p)!, at.get(q)!];
        const [pw, ph] = size(p);
        const [qw, qh] = size(q);
        const ok = a.x + pw <= b.x || b.x + qw <= a.x || a.y + ph <= b.y || b.y + qh <= a.y;
        expect(ok, `${p} and ${q} overlap`).toBe(true);
      }
  };

  it("puts the blocks around the FPGA: inputs left, memory above, outputs right, peripherals below", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const at = layoutDataView([
      box("KA", "downlink"),
      box("X", "downlink"),
      box("OBC", "none", ["KA", "X"]),
      box("PHYA", "none", ["OBC"]),
      box("PHYB", "none", ["OBC"]),
      box("NAND", "storage"),
      box("DDR", "memory"),
      box("FPGA", "processor", ["DDR", "NAND", "PHYA", "PHYB"], ["LS", "CFG", "SENSOR"], 900, 400),
      box("SENSOR", "producer", ["FPGA"], ["FPGA"]),
      box("LS", "none", [], ["FPGA", "HK1", "HK2"]), // a level shifter in front of two HK ADCs
      box("HK1", "none", [], ["LS"]),
      box("HK2", "none", [], ["LS"]),
      box("CFG", "config", [], ["FPGA"]),
      box("SPARE", "none"),
    ]);
    const p = (id: string) => at.get(id)!;
    const f = p("FPGA");
    expect(p("SENSOR").x + 224).toBeLessThanOrEqual(f.x); // left
    for (const id of ["DDR", "NAND"]) expect(p(id).y + 150).toBeLessThanOrEqual(f.y); // above
    for (const id of ["PHYA", "PHYB"]) expect(p(id).x).toBeGreaterThanOrEqual(f.x + 900); // right
    expect(p("OBC").x).toBeGreaterThan(p("PHYA").x); // further right, in the order the data goes
    expect(p("KA").x).toBeGreaterThan(p("OBC").x);
    for (const id of ["LS", "CFG"]) expect(p(id).y).toBeGreaterThanOrEqual(f.y + 400); // below
    for (const id of ["HK1", "HK2"]) expect(p(id).y).toBeGreaterThan(p("LS").y); // behind the level shifter
    // the ADCs hang around the level shifter
    const mid = (id: string) => p(id).x + 112;
    expect(Math.min(mid("HK1"), mid("HK2"))).toBeLessThan(mid("LS"));
    expect(Math.max(mid("HK1"), mid("HK2"))).toBeGreaterThan(mid("LS"));
    expect(p("SPARE").y).toBeGreaterThan(p("HK1").y); // unlinked: at the bottom
    apart(at, (id) => (id === "FPGA" ? [900, 400] : [224, 150]));
  });

  it("runs left to right, a column per step, without a processor", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const at = layoutDataView([
      box("TX", "downlink"),
      box("S", "producer", ["R"]),
      box("R", "none", ["M"]),
      box("M", "storage", ["TX"]),
    ]);
    const x = (id: string) => at.get(id)!.x;
    expect(x("S")).toBeLessThan(x("R"));
    expect(x("R")).toBeLessThan(x("M"));
    expect(x("M")).toBeLessThan(x("TX"));
  });
});

describe("lining blocks up with the function they are linked to", () => {
  it("puts a memory over its controller and a storage over its own", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const b = (id: string, role: string, extra = {}) => ({
      id,
      role,
      x: 0,
      y: 0,
      width: 200,
      height: 100,
      ...extra,
    });
    const at = layoutDataView([
      b("F", "processor", { width: 1000, height: 300, to: ["DDR", "NAND"] }),
      b("NAND", "storage", { fnAt: { hub: "F", x: 150, y: 200 } }), // its controller on the left
      b("DDR", "memory", { fnAt: { hub: "F", x: 850, y: 200 } }), // the RAM controller on the right
    ]);
    const mid = (id: string) => at.get(id)!.x + 100 - at.get("F")!.x;
    expect(mid("NAND")).toBeCloseTo(150);
    expect(mid("DDR")).toBeCloseTo(850);
  });
});
