import { describe, expect, it } from "vite-plus/test";
import { bitRate, bits, byteRate, bytes, duration, setRateUnit, sheetValue } from "./format";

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

  it("shows every rate in bit/s or in B/s when the project asks", () => {
    setRateUnit("byte");
    expect(bitRate(10e9)).toBe("1.25 GB/s");
    expect(byteRate(200e6)).toBe("200 MB/s");
    setRateUnit("bit");
    expect(bitRate(10e9)).toBe("10 Gbit/s");
    expect(byteRate(200e6)).toBe("1.6 Gbit/s");
    setRateUnit("anything else");
    expect(byteRate(200e6)).toBe("200 MB/s");
  });

  it("picks a readable unit for a duration", () => {
    expect(duration(88)).toBe("88 s");
    expect(duration(471)).toBe("7.85 min");
    expect(duration(3 * 3600)).toBe("3 h");
    expect(duration(5 * 86400)).toBe("5 days");
    expect(duration(null)).toBe("–");
  });
});

describe("calculation sheet values", () => {
  it("groups whole numbers and rounds the rest to 4 significant figures", () => {
    expect(sheetValue(16384)).toBe("16,384");
    expect(sheetValue(7141.136632)).toBe("7,141");
    expect(sheetValue(28.03603)).toBe("28.04");
    expect(sheetValue(1.25)).toBe("1.25");
    expect(sheetValue(9.18e-12)).toBe("9.180e-12");
    expect(sheetValue("–")).toBe("–");
  });
});
