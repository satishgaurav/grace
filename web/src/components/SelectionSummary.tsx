import clsx from "clsx";
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowUpFromLine,
  CircleAlert,
  Loader2,
} from "lucide-react";
import type { ReactNode } from "react";
import { fit, fixed, hours, num, pct } from "../format";
import { useSelectionMetrics } from "../hooks";
import { useStore } from "../store";
import type { Crossing, Kind, SelectionMetrics, SuccessLevel } from "../types";
import { Section } from "./Section";

const KIND_NAMES: Record<Kind, [string, string]> = {
  source: ["source", "sources"],
  regulator: ["regulator", "regulators"],
  switch: ["switch", "switches"],
  load: ["load", "loads"],
};

function Stat({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "warn" | "bad";
}) {
  return (
    <div className="rounded border border-slate-200 bg-white px-2 py-1">
      <div className="truncate text-[10px] tracking-wide text-slate-500 uppercase" title={label}>
        {label}
      </div>
      <div
        className={clsx(
          "text-sm font-semibold tabular-nums",
          tone === "bad" ? "text-red-700" : tone === "warn" ? "text-amber-700" : "text-slate-900",
        )}
      >
        {value}
      </div>
      {sub && <div className="truncate text-[10px] text-slate-500">{sub}</div>}
    </div>
  );
}

function Rails({ title, icon, rails }: { title: string; icon: ReactNode; rails: Crossing[] }) {
  if (!rails.length) return null;
  return (
    <div className="mb-1.5">
      <div className="mb-0.5 flex items-center gap-1 text-[11px] font-medium text-slate-600">
        {icon} {title}
      </div>
      <ul className="space-y-0.5 text-[11px]">
        {rails.map((r, k) => (
          <li key={k} className="flex justify-between gap-2">
            <span className="truncate" title={`${r.from} → ${r.to}`}>
              {r.from} → {r.to} <span className="text-slate-400">({r.rail})</span>
            </span>
            <span className="shrink-0 text-slate-600 tabular-nums">
              {num(r.v)} V · {num(r.i)} A · {num(r.p)} W
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function LevelLine({
  name,
  level,
  mission,
}: {
  name: string;
  level: SuccessLevel;
  mission: string;
}) {
  return (
    <div className="flex justify-between gap-2 text-[11px]">
      <span className="text-slate-600">{name}</span>
      <span className="tabular-nums">
        {fit(level.fit)} FIT · R({mission}){" "}
        {level.r_mission === null ? "n/a" : `${(level.r_mission * 100).toFixed(3)} %`}
      </span>
    </div>
  );
}

function Body({ m, part }: { m: SelectionMetrics; part: "summary" | "details" }) {
  const select = useStore((s) => s.select);
  const p = m.power;
  const r = m.reliability;
  const lom = r.loss_of_mission;
  const errors = m.issues.filter((i) => i.severity === "error").length;
  const warns = m.issues.filter((i) => i.severity === "warn").length;
  const critical = m.blocks.filter((b) => b.critical_item).length;
  const composition = (Object.keys(m.kinds) as Kind[])
    .filter((k) => m.kinds[k])
    .map((k) => `${m.kinds[k]} ${KIND_NAMES[k][m.kinds[k] === 1 ? 0 : 1]}`)
    .join(", ");
  const margin = m.thermal.min_headroom;
  if (part === "details")
    return (
      <>
        {(errors > 0 || warns > 0) && (
          <Section title={`Issues in the section (${m.issues.length})`}>
            <ul className="space-y-0.5 text-[11px]">
              {m.issues.map((i, k) => (
                <li
                  key={k}
                  className="flex cursor-pointer items-start gap-1 hover:text-blue-700"
                  onClick={() => i.block_id && select([i.block_id])}
                >
                  {i.severity === "error" ? (
                    <CircleAlert size={12} className="mt-0.5 shrink-0 text-red-600" />
                  ) : (
                    <AlertTriangle size={12} className="mt-0.5 shrink-0 text-amber-600" />
                  )}
                  {i.message}
                </li>
              ))}
            </ul>
          </Section>
        )}
        <Section title="Supply rails">
          <Rails title="Into the section" icon={<ArrowDownToLine size={12} />} rails={m.inputs} />
          <Rails
            title="Out of the section"
            icon={<ArrowUpFromLine size={12} />}
            rails={m.outputs}
          />
          {!m.inputs.length && !m.outputs.length && (
            <p className="text-[11px] text-slate-500">No rails cross the selection's boundary.</p>
          )}
        </Section>
        <Section title="Blocks">
          <table className="w-full text-[11px] tabular-nums">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left font-normal">Block</th>
                <th className="text-right font-normal">Heat W</th>
                <th className="text-right font-normal">Tj °C</th>
                <th className="text-right font-normal">FIT</th>
                <th className="text-right font-normal">Share</th>
              </tr>
            </thead>
            <tbody>
              {[...m.blocks]
                .sort((a, b) => b.share - a.share || b.pdiss - a.pdiss)
                .map((b) => (
                  <tr
                    key={b.block_id}
                    className={clsx(
                      "cursor-pointer hover:bg-blue-50",
                      b.severity === "error" && "text-red-700",
                      b.severity === "warn" && "text-amber-700",
                    )}
                    onClick={() => select([b.block_id])}
                    title="Select only this block"
                  >
                    <td className="max-w-28 truncate">
                      {b.name}
                      {b.critical_item && " ⚠"}
                    </td>
                    <td className="text-right">{num(b.pdiss)}</td>
                    <td className="text-right">{fixed(b.tj)}</td>
                    <td className="text-right">{b.fit === null ? "–" : fit(b.fit)}</td>
                    <td className="text-right">{b.share > 0 ? pct(b.share, 0) : "–"}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </Section>
      </>
    );
  return (
    <>
      <Section title={`Section: ${p.n_blocks} blocks`}>
        <p className="mb-1.5 text-[11px] text-slate-500">{composition}</p>
        <div className="grid grid-cols-2 gap-1">
          <Stat
            label="Power in"
            value={`${num(p.p_in_total)} W`}
            sub={
              p.p_in_internal > 0
                ? `${num(p.p_in_internal)} W from sources inside`
                : `${pct(p.share_of_source)} of system input`
            }
          />
          <Stat
            label={p.p_out_external > 0 ? "Passed on" : "Load power"}
            value={`${num(p.p_out_external > 0 ? p.p_out_external : p.p_load)} W`}
            sub={
              p.p_out_external > 0 && p.p_load > 0
                ? `+ ${num(p.p_load)} W in loads inside`
                : undefined
            }
          />
          <Stat
            label="Heat inside"
            value={`${num(p.p_heat)} W`}
            sub={`${pct(p.share_of_heat)} of system heat`}
          />
          <Stat
            label="Section efficiency"
            value={pct(p.eff)}
            sub={`Iq loss ${num(p.p_iq * 1e3)} mW`}
          />
          <Stat
            label="Hottest"
            value={m.thermal.hottest ? `${fixed(m.thermal.hottest.tj)} °C` : "–"}
            sub={m.thermal.hottest?.name}
            tone={
              margin && margin.headroom < 0
                ? "bad"
                : margin && margin.headroom < 10
                  ? "warn"
                  : undefined
            }
          />
          <Stat
            label="Min. Tj margin"
            value={margin ? `${fixed(margin.headroom)} °C` : "–"}
            sub={margin ? `${margin.name} (Tj max ${fixed(margin.tj_max, 0)} °C)` : undefined}
            tone={
              margin && margin.headroom < 0
                ? "bad"
                : margin && margin.headroom < 10
                  ? "warn"
                  : undefined
            }
          />
        </div>
      </Section>
      <Section title="Reliability of this section">
        <div className="mb-1 grid grid-cols-2 gap-1">
          <Stat
            label="MTBF (loss of mission)"
            value={hours(lom.mtbf).split(" (")[0]}
            sub={
              lom.mtbf
                ? `${(lom.mtbf / 8760).toLocaleString(undefined, { maximumFractionDigits: 1 })} years`
                : undefined
            }
          />
          <Stat
            label={`R(${r.mission_label})`}
            value={lom.r_mission === null ? "n/a" : `${(lom.r_mission * 100).toFixed(3)} %`}
            sub={`${fit(lom.fit)} FIT`}
          />
          <Stat
            label="Share of system failures"
            value={pct(m.share_of_system_fit)}
            sub="of the system's loss-of-mission rate"
          />
          <Stat
            label="Critical items"
            value={critical}
            sub="ECSS-Q-ST-30C 6.5a"
            tone={critical ? "warn" : undefined}
          />
        </div>
        {r.no_major && (
          <LevelLine
            name="No major degradation (1-3)"
            level={r.no_major}
            mission={r.mission_label}
          />
        )}
        {r.full && (
          <LevelLine name="Full capability (all)" level={r.full} mission={r.mission_label} />
        )}
        <p className="mt-1 text-[10px] text-slate-500">
          Counts only failures of the selected blocks; a redundant pair forms only if both members
          are selected.
        </p>
      </Section>
    </>
  );
}

/** Power, heat, thermal margin and reliability of the selected section of the design. ``part``: the summary
 * figures (shown first), or the details - supply rails and the per-block table (shown below the bulk edits).
 * Both read the same cached query. */
export function SelectionSummary({
  ids,
  part = "summary",
}: {
  ids: string[];
  part?: "summary" | "details";
}) {
  const q = useSelectionMetrics(ids);
  if (q.error)
    return (
      <p className="p-3 text-xs text-red-700">Cannot compute the section: {q.error.message}</p>
    );
  if (!q.data)
    return (
      <p className="flex items-center gap-1 p-3 text-xs text-slate-500">
        <Loader2 size={12} className="animate-spin" /> Computing the section…
      </p>
    );
  return <Body m={q.data} part={part} />;
}
