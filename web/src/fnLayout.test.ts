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
  it("follows the data links: a column per step, peripherals under their master, no overlaps", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const box = (
      id: string,
      role: string,
      to: string[] = [],
      ctl: string[] = [],
      width = 224,
      height = 150,
    ) => ({ id, role, x: 0, y: 0, width, height, to, ctl });
    const at = layoutDataView([
      box("KA", "downlink"),
      box("X", "downlink"),
      box("OBC", "none", ["KA", "X"]),
      box("PHYA", "none", ["OBC"]),
      box("PHYB", "none", ["OBC"]),
      box("NAND", "storage"),
      box("DDR", "memory"),
      box("FPGA", "processor", ["DDR", "NAND", "PHYA", "PHYB"], ["HK1", "HK2", "CFG"], 900, 400),
      box("SENSOR", "producer", ["FPGA"]),
      box("HK1", "none", [], ["FPGA"]),
      box("HK2", "none", [], ["FPGA"]),
      box("CFG", "config", [], ["FPGA"]),
      box("SPARE", "none"),
    ]);
    const x = (id: string) => at.get(id)!.x;
    const y = (id: string) => at.get(id)!.y;
    expect(x("SENSOR")).toBeLessThan(x("FPGA"));
    expect(x("FPGA") + 900).toBeLessThan(x("DDR"));
    for (const id of ["NAND", "PHYA", "PHYB"]) expect(x(id)).toBe(x("DDR")); // one step after the FPGA
    expect(y("DDR")).toBeLessThan(y("NAND")); // memory above storage
    expect(x("OBC")).toBeGreaterThan(x("PHYA"));
    expect(x("KA")).toBeGreaterThan(x("OBC"));
    expect(x("KA")).toBe(x("X"));
    // the peripherals on the FPGA's control lines: a row under the flow, starting under the FPGA
    const flowBottom = Math.max(...["FPGA", "DDR", "NAND", "PHYA", "PHYB"].map((id) => y(id)));
    for (const id of ["HK1", "HK2", "CFG"]) expect(y(id)).toBeGreaterThan(flowBottom);
    expect(Math.min(x("HK1"), x("HK2"), x("CFG"))).toBe(x("FPGA"));
    expect(y("SPARE")).toBeGreaterThan(y("HK1")); // unlinked: at the bottom
    // nothing overlaps
    const ids = [...at.keys()];
    const size = (id: string) => (id === "FPGA" ? [900, 400] : [224, 150]);
    for (const p of ids)
      for (const q of ids) {
        if (p >= q) continue;
        const [pw, ph] = size(p);
        const [qw, qh] = size(q);
        const apart =
          x(p) + pw <= x(q) || x(q) + qw <= x(p) || y(p) + ph <= y(q) || y(q) + qh <= y(p);
        expect(apart, `${p} and ${q} overlap`).toBe(true);
      }
  });
});
