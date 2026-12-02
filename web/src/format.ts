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

/** FIT: one decimal normally, 3 significant figures below 1 (as reliability.fmt_fit). */
export const fit = (v: number) =>
  v >= 1 || v <= 0 ? v.toLocaleString(undefined, { maximumFractionDigits: 1 }) : v.toPrecision(3);

export const hours = (h: number | null | undefined) =>
  h === null || h === undefined
    ? "n/a"
    : `${Math.round(h).toLocaleString()} h (${(h / 8760).toLocaleString(undefined, { maximumFractionDigits: 1 })} y)`;
