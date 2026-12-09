import { describe, expect, it } from "vite-plus/test";
import { freeSpot, overlaps } from "./placement";

describe("a block never sits on another", () => {
  const fpga = { x: 0, y: 0, width: 800, height: 400 };
  const ddr = { x: 900, y: 0, width: 200, height: 100 };

  it("stays where it is when nothing is in the way", () => {
    expect(freeSpot({ x: 0, y: 500, width: 200, height: 100 }, [fpga, ddr])).toEqual({
      x: 0,
      y: 500,
    });
  });

  it("moves just outside the box it was dropped into, on the nearest side", () => {
    const want = { x: 600, y: 150, width: 200, height: 100 }; // inside the FPGA, near its right edge
    const at = freeSpot(want, [fpga, ddr]);
    expect(overlaps({ ...want, ...at }, fpga)).toBe(false);
    expect(overlaps({ ...want, ...at }, ddr)).toBe(false);
    expect(at.x).toBeGreaterThanOrEqual(800); // out of the right side, not all the way round
    expect(at.y).toBe(150);
  });

  it("finds a place clear of everything when the nearest side is taken too", () => {
    const want = { x: 700, y: 10, width: 200, height: 100 }; // over the FPGA's edge and the DDR
    const at = freeSpot(want, [fpga, ddr]);
    for (const o of [fpga, ddr]) expect(overlaps({ ...want, ...at }, o)).toBe(false);
  });
});
