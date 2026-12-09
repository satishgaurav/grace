import { describe, expect, it } from "vite-plus/test";
import { FN_TOP, layoutFunctions } from "./fnLayout";

describe("functions laid out inside a processor", () => {
  it("puts each function right of the one feeding it, parallel ones under each other", () => {
    const l = layoutFunctions(
      [{ id: "ram" }, { id: "pre" }, { id: "cmp" }, { id: "nc" }, { id: "ddc" }],
      [
        { from: "pre", to: "cmp" },
        { from: "cmp", to: "nc" },
        { from: "ddc", to: "nc" },
      ],
    );
    const x = (id: string) => l.at.get(id)!.x;
    expect(x("pre")).toBeLessThan(x("cmp"));
    expect(x("cmp")).toBeLessThan(x("nc"));
    expect(x("ddc")).toBe(x("cmp")); // starts a path, so it sits just before what it feeds
    expect(l.at.get("ddc")!.y).toBeGreaterThan(l.at.get("cmp")!.y);
    expect(l.at.get("ram")!.y).toBe(FN_TOP);
    expect(l.width).toBeGreaterThan(x("nc"));
  });

  it("keeps a function where the user put it", () => {
    const l = layoutFunctions([{ id: "a", x: 300, y: 200 }], []);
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
});
