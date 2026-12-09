import { describe, expect, it } from "vite-plus/test";
import { bitRate, bits, byteRate, bytes, duration } from "./format";

describe("data-rate formatting", () => {
  it("shows rates in decimal units and sizes in binary ones", () => {
    expect(bitRate(15.4968e9)).toBe("15.5 Gbit/s");
    expect(bitRate(115200)).toBe("115 kbit/s");
    expect(byteRate(1937.1e6)).toBe("1.94 GB/s");
    expect(byteRate(0)).toBe("0 B/s");
    expect(bits(54.1845703125 * 1024 ** 2)).toBe("54.2 Mbit");
    expect(bytes(567 * 1024 ** 3)).toBe("567 GB");
    expect(bitRate(null)).toBe("–");
  });

  it("picks a readable unit for a duration", () => {
    expect(duration(88)).toBe("88 s");
    expect(duration(471)).toBe("7.85 min");
    expect(duration(3 * 3600)).toBe("3 h");
    expect(duration(5 * 86400)).toBe("5 days");
    expect(duration(null)).toBe("–");
  });
});
