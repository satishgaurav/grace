import { describe, expect, it } from "vite-plus/test";
import { linkPorts, type Rect } from "./linkPorts";
import type { SignalLink } from "./types";

const link = (id: string, provider: string, dependent: string): SignalLink => ({
  id,
  provider,
  dependent,
  label: "",
  data: true,
});
const box = (x: number, y: number): Rect => ({ x, y, width: 200, height: 100 });

describe("link connection points", () => {
  it("gives each link its own point, on the side facing the other block", () => {
    const rects = new Map([
      ["FPGA", box(0, 0)],
      ["RAM", box(400, -100)], // to the right
      ["NAND", box(400, 150)], // to the right, lower
      ["SENSOR", box(0, -300)], // above
    ]);
    const ports = linkPorts(
      [link("a", "FPGA", "RAM"), link("b", "FPGA", "NAND"), link("c", "SENSOR", "FPGA")],
      rects,
    );
    const fpga = ports.get("FPGA")!;
    const right = fpga.filter((p) => p.side === "right");
    expect(right.map((p) => p.id)).toEqual(["ls-a", "ls-b"]); // RAM above NAND, so RAM's point is higher
    expect(right.map((p) => p.at)).toEqual([1 / 3, 2 / 3]);
    expect(fpga.find((p) => p.id === "lt-c")).toMatchObject({
      side: "top",
      type: "target",
      at: 0.5,
    });
    expect(ports.get("RAM")).toEqual([{ id: "lt-a", type: "target", side: "left", at: 0.5 }]);
    expect(ports.get("SENSOR")).toEqual([{ id: "ls-c", type: "source", side: "bottom", at: 0.5 }]);
  });
});
