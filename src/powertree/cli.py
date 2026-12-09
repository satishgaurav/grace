"""Headless analysis:  python -m powertree.cli project.json [--scenario max] [--ambient 60]"""
from __future__ import annotations

import argparse
import sys

from . import datarate
from .analysis import analyze, status_label
from .model import Project
from .reliability import compute, fmt_fit


def fmt_mtbf(h: float | None) -> str:
    return "n/a" if h is None else f"{h:,.0f} h ({h / 8760:.1f} y)"


def report(project: Project, fmeca: bool = False) -> str:
    a = analyze(project)
    rel = compute(project, a)
    s = a.summary
    out = []
    out.append(f"Scenario: {project.settings['scenario']}   Source voltage corner: "
               f"{project.settings.get('source_corner', 'typ')}   System state: "
               f"{project.settings.get('active_system_state') or 'base'}   "
               f"Ambient: {project.settings['ambient_c']:g} C")
    out.append("")
    out.append(f"{'Block':<14}{'Kind':<10}{'State':<8}{'Vin[V]':>8}{'Iin[A]':>9}{'Pin[W]':>9}{'Pass[W]':>9}"
               f"{'Heat[W]':>9}{'Iq[mW]':>8}{'Eff':>7}{'Tj[C]':>7}")
    for bid in a.order:
        r = a.blocks[bid]
        vin = "-" if r.vin is None else f"{r.vin:.3f}"
        eff = "-" if r.eff is None else f"{r.eff * 100:.1f}%"
        tj = "-" if r.kind == "source" or r.tj is None else f"{r.tj:.1f}"
        out.append(f"{r.name:<14}{r.kind:<10}{status_label(r):<8}{vin:>8}{r.iin:>9.4f}{r.pin:>9.4f}"
                   f"{r.pout:>9.4f}{r.pdiss:>9.4f}{r.p_iq * 1e3:>8.3f}{eff:>7}{tj:>7}")
    out.append("")
    eff = "n/a" if s.eff is None else f"{s.eff * 100:.1f}%"
    out.append(f"Source power {s.p_source:.4f} W | load power {s.p_load:.4f} W | "
               f"converter+switch loss {s.p_conv_loss:.4f} W (of which Iq {s.p_iq * 1e3:.3f} mW) | "
               f"system efficiency {eff}")
    out.append("")
    out.append(f"{'Block':<14}{'Sev':<6}{'FIT':>10}{'Tj[C]':>8}{'AF':>7}{'Share':>8}   Note")
    for r in sorted((r for r in rel.blocks if r.included), key=lambda r: (r.worst_level, -r.share, -r.lam_eq)):
        share = f"{r.share * 100:>7.1f}%" if r.share > 0 else f"{'-':>8}"
        sev = r.severity_label + ("!" if r.critical_item else "")
        out.append(f"{r.name:<14}{sev:<6}{fmt_fit(r.fit):>10}{r.tj:>8.1f}{r.af:>7.2f}{share}   {r.note}")
    out.append("")
    rm = "n/a" if rel.r_mission is None else f"{rel.r_mission * 100:.3f}%"
    out.append(f"Loss of mission (severity 1-2): {fmt_fit(rel.fit)} FIT | MTBF {fmt_mtbf(rel.mtbf)} | "
               f"R({rel.mission_label}) = {rm}")
    for name, r in (("No major degradation (1-3)", rel.no_major), ("Full capability (all)", rel.full)):
        if r is not None:
            q = "n/a" if r.r_mission is None else f"{r.r_mission * 100:.3f}%"
            out.append(f"{name}: {fmt_fit(r.fit)} FIT | MTBF {fmt_mtbf(r.mtbf)} | R({rel.mission_label}) = {q}")
    n_items = sum(1 for r in rel.blocks if r.critical_item)
    if n_items:
        out.append(f"{n_items} dependability critical item(s) (single point, severity 1-3; marked '!')")
    if fmeca:
        out.append("")
        out.append("FMECA (ECSS-Q-ST-30C 6.4.2.2; CN = SN x PN per ECSS-Q-ST-30-02; ! = critical item)")
        out.append(f"{'Item':<14}{'Failure mode':<28}{'Share':>7}{'FIT':>10}  {'Sev':<5}{'P(mission)':>11}"
                   f"{'PN':>4}{'CN':>4}  End effect")
        for m in rel.fmeca:
            out.append(f"{m.block_name:<14}{m.mode[:27]:<28}{m.share * 100:>6.3g}%{fmt_fit(m.fit):>10}  "
                       f"{m.severity_label + ('!' if m.critical_item else ''):<5}{m.probability:>11.2e}{m.pn:>4}"
                       f"{m.cn:>4}  {m.end_effect}")
    d = datarate.compute(project)
    if d.active:
        out.append("")
        out.append(f"Data rates ({d.state or 'Base'}; busy = share of usable capacity, EOL = storage at end of life)")
        out.append(f"{'Link':<30}{'Interface':<20}{'Mbit/s':>12}{'Busy':>10}")
        for l in d.links:
            busy = "on block" if l.util is None else f"{l.util * 100:.0f}%"
            out.append(f"{(l.src_name + ' -> ' + l.dst_name)[:29]:<30}{l.standard[:19]:<20}{l.rate / 1e6:>12,.2f}"
                       f"{busy:>10}")
        for b in d.blocks:
            if b.util is not None:
                eol = f" (EOL {b.util_eol * 100:.0f}%)" if b.util_eol is not None and b.util_eol != b.util else ""
                out.append(f"{b.name:<14}{b.role:<10} {b.util * 100:.0f}% {'used' if b.role == 'processor' else 'busy'}"
                           f"{eol}")
    if a.issues or rel.notes or (d.active and d.issues):
        out.append("")
        for i in a.issues + (d.issues if d.active else []):
            out.append(f"[{i.severity.upper()}] {i.message}")
        for n in rel.notes:
            out.append(f"[NOTE] {n}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project")
    ap.add_argument("--scenario", choices=("typ", "max"))
    ap.add_argument("--source-corner", choices=("min", "typ", "max"),
                    help="Which voltage an uncontrolled/unregulated source outputs (e.g. a 22-38 V bus)")
    ap.add_argument("--system-state", help="Active system state/operating mode (e.g. IMAGING); "
                                           "omit for each block's base State")
    ap.add_argument("--ambient", type=float)
    ap.add_argument("--fmeca", action="store_true", help="Also print the FMECA table (every failure mode)")
    ap.add_argument("--export", metavar="FILE", help="Also write every results table to FILE (.csv, or .xlsx for Excel)")
    ns = ap.parse_args(argv)
    p = Project.load(ns.project)
    if ns.scenario:
        p.settings["scenario"] = ns.scenario
    if ns.source_corner:
        p.settings["source_corner"] = ns.source_corner
    if ns.system_state:
        if ns.system_state not in p.system_states:
            print(f"error: unknown system state '{ns.system_state}' (defined: {', '.join(p.system_states) or 'none'})",
                  file=sys.stderr)
            return 2
        p.settings["active_system_state"] = ns.system_state
    if ns.ambient is not None:
        p.settings["ambient_c"] = ns.ambient
    print(report(p, fmeca=ns.fmeca))
    if ns.export:
        from .export import write
        write(p, ns.export)
        print(f"\nResults written to {ns.export}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
