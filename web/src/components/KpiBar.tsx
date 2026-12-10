import clsx from "clsx";
import { Activity, Loader2, Scale, Zap } from "lucide-react";
import { fit, num, pct } from "../format";
import { useStore } from "../store";
import type { AnalyzeResponse, SuccessLevel, SystemResult } from "../types";

const rmission = (l: SuccessLevel) =>
  l.r_mission === null ? "n/a" : `${(l.r_mission * 100).toFixed(3)} %`;

const mtbf = (h: number | null) =>
  h === null
    ? "n/a"
    : h >= 8760
      ? `${(h / 8760).toLocaleString(undefined, { maximumFractionDigits: 1 })} y`
      : `${Math.round(h).toLocaleString()} h`;

/** Always-visible headline numbers of the whole design: total power and loss-of-mission reliability. */
export function KpiBar({ data, loading }: { data?: AnalyzeResponse; loading: boolean }) {
  const target = Number(useStore((s) => s.project.settings.target_r) ?? 0);
  if (!data)
    return (
      <span className="flex items-center gap-1 text-slate-400">
        {loading && <Loader2 size={12} className="animate-spin" />} no results yet
      </span>
    );
  const s = data.analysis.summary;
  const r = data.reliability;
  const lom = r.loss_of_mission;
  const errors = data.analysis.issues.filter((i) => i.severity === "error").length;
  const levels = [
    `Loss of mission (severity 1-2): MTBF ${mtbf(lom.mtbf)}, ${fit(lom.fit)} FIT, R(${r.mission_label}) ${rmission(lom)}`,
    r.no_major &&
      `No major degradation (1-3): MTBF ${mtbf(r.no_major.mtbf)}, ${fit(r.no_major.fit)} FIT, R ${rmission(r.no_major)}`,
    r.full &&
      `Full capability: MTBF ${mtbf(r.full.mtbf)}, ${fit(r.full.fit)} FIT, R ${rmission(r.full)}`,
  ].filter(Boolean);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 tabular-nums" aria-live="polite">
      <span
        className="flex items-center gap-1"
        title={`Source power ${num(s.p_source)} W · load ${num(s.p_load)} W · converter/switch loss ${num(s.p_conv_loss)} W (Iq ${num(s.p_iq * 1e3)} mW) · system efficiency ${pct(s.eff)}`}
      >
        <Zap size={13} className="text-amber-500" />
        <b className="text-slate-900">{num(s.p_source)} W</b>
        <span className="text-slate-500">
          in · load {num(s.p_load)} W · loss {num(s.p_conv_loss)} W · η {pct(s.eff)}
        </span>
      </span>
      <span className="flex items-center gap-1" title={levels.join("\n")}>
        <Activity size={13} className="text-blue-600" />
        <b className="text-slate-900">MTBF {mtbf(lom.mtbf)}</b>
        <span className="text-slate-500">
          · {fit(lom.fit)} FIT · R({r.mission_label}) {rmission(lom)}
        </span>
        {target > 0 && lom.r_mission !== null && (
          <span
            className={clsx(
              "rounded px-1 text-[10px] font-medium",
              lom.r_mission >= target
                ? "bg-emerald-100 text-emerald-800"
                : "bg-red-100 text-red-800",
            )}
            title={`Requirement R(${r.mission_label}) ≥ ${(target * 100).toPrecision(6)} %`}
          >
            {lom.r_mission >= target ? "✓ requirement" : "✗ requirement"}
          </span>
        )}
      </span>
      {(errors > 0 || loading) && (
        <span className={clsx("flex items-center gap-1", errors && "text-red-700")}>
          {loading && <Loader2 size={12} className="animate-spin text-slate-400" />}
          {errors > 0 && `${errors} error${errors === 1 ? "" : "s"}`}
        </span>
      )}
    </div>
  );
}

/** The satellite's headline numbers: mass with margins, orbit-average power, reliability over the mission. */
export function SystemKpis({ data, loading }: { data?: SystemResult | null; loading: boolean }) {
  if (!data)
    return (
      <span className="flex items-center gap-1 text-slate-400">
        {loading && <Loader2 size={12} className="animate-spin" />} no product tree yet
      </span>
    );
  const errors = data.issues.filter((i) => i.severity === "error").length;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 tabular-nums" aria-live="polite">
      <span
        className="flex items-center gap-1"
        title={`${num(data.mass, 4)} kg as designed · ${num(data.mass_margin, 4)} kg with item margins · ${num(data.mass_total, 4)} kg with the ${(data.system_margin * 100).toFixed(0)} % system margin`}
      >
        <Scale size={13} className="text-slate-500" />
        <b className="text-slate-900">{num(data.mass_total, 4)} kg</b>
        <span className="text-slate-500">with margins · {num(data.mass, 4)} kg basic</span>
      </span>
      <span className="flex items-center gap-1" title="Orbit-average power">
        <Zap size={13} className="text-amber-500" />
        <b className="text-slate-900">{num(data.power, 3)} W</b>
      </span>
      <span
        className="flex items-center gap-1"
        title="Chance the satellite still works at the end of the mission"
      >
        <Activity size={13} className="text-blue-600" />
        <b className="text-slate-900">R {(data.r_mission * 100).toFixed(2)} %</b>
      </span>
      {(errors > 0 || loading) && (
        <span className={clsx("flex items-center gap-1", errors && "text-red-700")}>
          {loading && <Loader2 size={12} className="animate-spin text-slate-400" />}
          {errors > 0 && `${errors} error${errors === 1 ? "" : "s"}`}
        </span>
      )}
    </div>
  );
}
