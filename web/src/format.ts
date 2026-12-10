export const fieldLabel = (f: { label: string; unit: string }) =>
  f.unit ? `${f.label} [${f.unit}]` : f.label;

/** A loosely typed project value as text: strings and numbers as-is, anything else as ``fallback``. */
export const text = (v: unknown, fallback = ""): string =>
  typeof v === "string"
    ? v
    : typeof v === "number" || typeof v === "boolean"
      ? String(v)
      : fallback;

export const num = (v: number | null | undefined, digits = 3) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v.toPrecision(digits)).toString();

export const fixed = (v: number | null | undefined, decimals = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : v.toFixed(decimals);

export const pct = (v: number | null | undefined, decimals = 1) =>
  v === null || v === undefined ? "–" : `${(v * 100).toFixed(decimals)} %`;

/** A chance of survival as a percentage, with more decimals close to 100 %. */
export const rPct = (r: number | null | undefined) =>
  r === null || r === undefined ? "–" : `${(r * 100).toFixed(r > 0.9999 ? 4 : 2)} %`;

/** FIT: one decimal normally, 3 significant figures below 1 (as reliability.fmt_fit). */
export const fit = (v: number) =>
  v >= 1 || v <= 0 ? v.toLocaleString(undefined, { maximumFractionDigits: 1 }) : v.toPrecision(3);

export const hours = (h: number | null | undefined) =>
  h === null || h === undefined
    ? "n/a"
    : `${Math.round(h).toLocaleString()} h (${(h / 8760).toLocaleString(undefined, { maximumFractionDigits: 1 })} y)`;

const scaled = (v: number, steps: [number, string][], unit: string) => {
  const [div, prefix] = steps.find(([d]) => Math.abs(v) >= d) ?? steps[steps.length - 1];
  return `${Number((v / div).toPrecision(3))} ${prefix}${unit}`;
};
const DECIMAL: [number, string][] = [
  [1e12, "T"],
  [1e9, "G"],
  [1e6, "M"],
  [1e3, "k"],
  [1, ""],
];
const BINARY: [number, string][] = [
  [1024 ** 4, "T"],
  [1024 ** 3, "G"],
  [1024 ** 2, "M"],
  [1024, "k"],
  [1, ""],
];

/** How rates read (settings.rate_unit): "auto" = links and downlinks in bit/s, memory and storage in B/s; "bit" =
 * all in bit/s (as networks quote them); "byte" = all in B/s (as storage and computers quote them). */
export type RateUnit = "auto" | "bit" | "byte";
let rateUnit: RateUnit = "auto";
export const setRateUnit = (u: unknown) => {
  rateUnit = u === "bit" || u === "byte" ? u : "auto";
};

const rate = (bps: number, native: "bit" | "byte") =>
  (rateUnit === "auto" ? native : rateUnit) === "byte"
    ? scaled(bps / 8, DECIMAL, "B/s")
    : scaled(bps, DECIMAL, "bit/s");

/** A link's rate given in bit/s, as Mbit/s, Gbit/s... (decimal, as interfaces are quoted) - or in B/s, as set. */
export const bitRate = (bps: number | null | undefined) =>
  bps === null || bps === undefined ? "–" : rate(bps, "bit");

/** A memory's / storage's rate given in bytes/s, as MB/s, GB/s... (decimal) - or in bit/s, as set. */
export const byteRate = (Bps: number | null | undefined) =>
  Bps === null || Bps === undefined ? "–" : rate(Bps * 8, "byte");

/** A RAM size given in bits, as kbit, Mbit, Gbit (binary: 1 Mbit = 1024² bit, as FPGA/DRAM datasheets). */
export const bits = (b: number | null | undefined) =>
  b === null || b === undefined ? "–" : scaled(b, BINARY, "bit");

/** A storage size given in bytes, as MB, GB, TB (binary: 1 GB = 1024³ B). */
export const bytes = (b: number | null | undefined) =>
  b === null || b === undefined ? "–" : scaled(b, BINARY, "B");

/** A duration given in seconds, as s, min, h or days. */
export const duration = (s: number | null | undefined) =>
  s === null || s === undefined
    ? "–"
    : s < 120
      ? `${Number(s.toPrecision(3))} s`
      : s < 7200
        ? `${Number((s / 60).toPrecision(3))} min`
        : s < 172800
          ? `${Number((s / 3600).toPrecision(3))} h`
          : `${Number((s / 86400).toPrecision(3))} days`;

/** A sheet value: whole numbers with digit grouping, others to 4 significant figures. */
export function sheetValue(v: number | string): string {
  if (typeof v === "string") return v;
  if (!Number.isFinite(v)) return "–";
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  const a = Math.abs(v);
  if (a >= 1e4) return Math.round(v).toLocaleString("en-US");
  if (a !== 0 && a < 1e-3) return v.toExponential(3);
  return Number(v.toPrecision(4)).toLocaleString("en-US", { maximumFractionDigits: 6 });
}
