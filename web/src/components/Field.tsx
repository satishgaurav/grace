import { useState } from "react";
import { fieldLabel, text } from "../format";
import type { FieldSpec } from "../types";

const inputCls =
  "w-full rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs text-slate-900 focus:border-blue-500 focus:outline-none";

/** One editor for one schema field. Numbers are shown in the field's display unit (stored / scale). */
export function FieldInput({
  spec,
  value,
  onChange,
  unit,
  onUnit,
}: {
  spec: FieldSpec;
  value: unknown;
  onChange: (v: unknown) => void;
  /** the display unit chosen (one of spec.units), and choosing another */
  unit?: unknown;
  onUnit?: (u: string) => void;
}) {
  const v = value ?? spec.default;
  if (spec.units?.length && onUnit) {
    const label = spec.units.some(([u]) => u === unit) ? String(unit) : spec.unit;
    const scale = spec.units.find(([u]) => u === label)?.[1] ?? spec.scale;
    return (
      <div className="flex min-w-0 gap-0.5">
        <NumberInput spec={{ ...spec, scale }} value={Number(v)} onCommit={onChange} />
        <select
          className="w-[4.6rem] shrink-0 rounded border border-slate-300 bg-white px-0.5 py-0.5 text-[11px] text-slate-700"
          value={label}
          title="Unit to enter and show this value in (the value itself doesn't change)"
          aria-label={`${spec.label} unit`}
          onChange={(e) => onUnit(e.target.value)}
        >
          {spec.units.map(([u]) => (
            <option key={u}>{u}</option>
          ))}
        </select>
      </div>
    );
  }
  if (spec.type === "bool")
    return (
      <input
        type="checkbox"
        checked={Boolean(v)}
        title={spec.tip}
        onChange={(e) => onChange(e.target.checked)}
      />
    );
  if (spec.type === "choice")
    return (
      <select
        className={inputCls}
        value={String(v)}
        title={spec.tip}
        onChange={(e) => onChange(e.target.value)}
      >
        {spec.choices.map((c, i) => (
          <option key={c} value={c}>
            {spec.labels?.[i] ?? c}
          </option>
        ))}
      </select>
    );
  if (spec.type === "str") return <TextInput value={text(v)} tip={spec.tip} onCommit={onChange} />;
  return <NumberInput spec={spec} value={Number(v)} onCommit={onChange} />;
}

function TextInput({
  value,
  tip,
  onCommit,
}: {
  value: string;
  tip: string;
  onCommit: (v: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value); // the value changed outside this input (undo, another block): show it
    setDraft(value);
  }
  return (
    <input
      className={inputCls}
      value={draft}
      title={tip}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => draft !== value && onCommit(draft)}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

function NumberInput({
  spec,
  value,
  onCommit,
}: {
  spec: FieldSpec;
  value: number;
  onCommit: (v: number) => void;
}) {
  const shown = spec.type === "int" ? value : Number((value / spec.scale).toPrecision(6));
  const [draft, setDraft] = useState(String(shown));
  const [seen, setSeen] = useState(shown);
  if (seen !== shown) {
    setSeen(shown);
    setDraft(String(shown));
  }
  const commit = () => {
    const n = Number(draft);
    if (draft.trim() === "" || Number.isNaN(n)) return setDraft(String(shown));
    if (draft === String(shown)) return; // not edited: keep the exact stored value, not its rounded display
    const lo = spec.lo / spec.scale;
    const hi = spec.hi / spec.scale;
    const clamped = Math.min(Math.max(n, lo), hi);
    const stored =
      spec.type === "int" ? Math.round(clamped) : Number((clamped * spec.scale).toPrecision(12));
    setDraft(String(spec.type === "int" ? stored : clamped));
    if (stored !== value) onCommit(stored);
  };
  return (
    <input
      className={`${inputCls} text-right tabular-nums`}
      inputMode="decimal"
      value={draft}
      title={spec.tip}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

export function FieldRows({
  specs,
  values,
  onChange,
}: {
  specs: FieldSpec[];
  values: Record<string, unknown>;
  onChange: (key: string, v: unknown) => void;
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 gap-y-1">
      {specs.map((f) => (
        <label key={f.key} className="contents">
          <span className="truncate text-xs text-slate-600" title={f.tip || fieldLabel(f)}>
            {f.units?.length ? f.label : fieldLabel(f)}
          </span>
          <FieldInput
            spec={f}
            value={values[f.key]}
            onChange={(v) => onChange(f.key, v)}
            unit={values[`${f.key}__unit`]}
            onUnit={(u) => onChange(`${f.key}__unit`, u)}
          />
        </label>
      ))}
    </div>
  );
}
