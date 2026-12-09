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
  it("lays blocks out the way data flows, left to right, without overlaps", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const box = (id: string, role: string, y: number, width = 224, height = 150) => ({
      id,
      role,
      x: 500,
      y,
      width,
      height,
    });
    const at = layoutDataView([
      box("TX", "downlink", 0),
      box("NAND", "storage", 50),
      box("DDR", "memory", 300),
      box("FPGA", "processor", 0, 420, 300),
      box("SENSOR", "producer", 0),
    ]);
    const x = (id: string) => at.get(id)!.x;
    expect(x("SENSOR")).toBeLessThan(x("FPGA"));
    expect(x("FPGA") + 420).toBeLessThan(x("DDR"));
    expect(x("DDR")).toBe(x("NAND"));
    expect(at.get("DDR")!.y).toBeLessThan(at.get("NAND")!.y); // memory above storage
    expect(at.get("NAND")!.y).toBeGreaterThanOrEqual(at.get("DDR")!.y + 150);
    expect(x("TX")).toBeGreaterThan(x("NAND") + 224);
  });

  it("puts a relay just before the blocks it feeds", async () => {
    const { layoutDataView } = await import("./fnLayout");
    const box = (id: string, role: string, to: string[] = []) => ({
      id,
      role,
      x: 0,
      y: 0,
      width: 200,
      height: 100,
      to,
    });
    const at = layoutDataView([
      box("FPGA", "processor", ["NAND", "OBC"]),
      box("NAND", "storage", ["FPGA"]),
      box("OBC", "none", ["KA", "X"]),
      box("KA", "downlink"),
      box("X", "downlink"),
      box("HUB", "none"),
    ]);
    const x = (id: string) => at.get(id)!.x;
    expect(x("OBC")).toBeGreaterThan(x("NAND"));
    expect(x("OBC")).toBeLessThan(x("KA"));
    expect(x("HUB")).toBe(x("FPGA")); // feeding nothing: with the processors
  });
});
