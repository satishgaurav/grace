import clsx from "clsx";
import type { FmecaRow } from "../types";

// ECSS-Q-ST-30-02 numbers, as reliability.py assigns them: PN from the mission probability, SN = 5 - severity
const PN_NAMES = [
  "extremely remote (< 1e-5)",
  "remote (1e-5 to 1e-3)",
  "occasional (1e-3 to 0.1)",
  "probable (> 0.1)",
];
const SN_NAMES = ["", "minor", "major", "critical", "catastrophic"];
const CRITICAL_CN = 6; // ECSS-Q-ST-30C 6.5a.2

/** FMECA criticality matrix: failure modes counted by severity number (rows) and probability number
 * (columns); red cells reach the critical CN = SN x PN >= 6. Clicking a cell filters the table. */
export function CriticalityMatrix({
  rows,
  pick,
  onPick,
}: {
  rows: FmecaRow[];
  pick: { sn: number; pn: number } | null;
  onPick: (cell: { sn: number; pn: number } | null) => void;
}) {
  const count = (sn: number, pn: number) => rows.filter((m) => m.sn === sn && m.pn === pn).length;
  return (
    <table
      className="border-separate border-spacing-0.5 text-[10px]"
      aria-label="Criticality matrix"
    >
      <thead>
        <tr>
          <th className="pr-1 text-right font-normal text-slate-500">SN \ PN</th>
          {[1, 2, 3, 4].map((pn) => (
            <th key={pn} className="w-14 font-normal text-slate-500" title={PN_NAMES[pn - 1]}>
              {pn}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {[4, 3, 2, 1].map((sn) => (
          <tr key={sn}>
            <th className="pr-1 text-right font-normal whitespace-nowrap text-slate-500">
              {sn} {SN_NAMES[sn]}
            </th>
            {[1, 2, 3, 4].map((pn) => {
              const n = count(sn, pn);
              const cn = sn * pn;
              const on = pick?.sn === sn && pick?.pn === pn;
              return (
                <td key={pn} className="p-0">
                  <button
                    disabled={!n}
                    onClick={() => onPick(on ? null : { sn, pn })}
                    title={`SN ${sn} x PN ${pn} = CN ${cn}: ${n} failure mode${n === 1 ? "" : "s"}`}
                    className={clsx(
                      "h-6 w-14 rounded tabular-nums",
                      cn >= CRITICAL_CN
                        ? "bg-red-100 text-red-900"
                        : cn >= 4
                          ? "bg-amber-100 text-amber-900"
                          : "bg-emerald-50 text-emerald-900",
                      n ? "font-semibold hover:ring-2 hover:ring-blue-400" : "opacity-40",
                      on && "ring-2 ring-blue-600",
                    )}
                  >
                    {n || ""}
                  </button>
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
