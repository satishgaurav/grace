"""Headless analysis:  python -m powertree.cli project.json [--scenario max] [--ambient 60]"""
from __future__ import annotations

import argparse
import sys

from .analysis import analyze, status_label
from .model import Project
from .reliability import compute, fmt_fit


def fmt_mtbf(h: float | None) -> str:
    return "n/a" if h is None else f"{h:,.0f} h ({h / 8760:.1f} y)"


def report(project: Project) -> str:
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
    out.append(f"{'Block':<14}{'FIT':>10}{'Tj[C]':>8}{'AF':>7}{'Share':>8}   Note")
    for r in sorted((r for r in rel.blocks if r.included), key=lambda r: -r.lam_eq):
        out.append(f"{r.name:<14}{fmt_fit(r.fit):>10}{r.tj:>8.1f}{r.af:>7.2f}{r.share * 100:>7.1f}%   {r.note}")
    out.append("")
    rm = "n/a" if rel.r_mission is None else f"{rel.r_mission * 100:.3f}%"
    out.append(f"System: {fmt_fit(rel.fit)} FIT | MTBF {fmt_mtbf(rel.mtbf)} | "
               f"R({project.settings['mission_h']:g} h) = {rm}")
    if a.issues or rel.notes:
        out.append("")
        for i in a.issues:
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
    print(report(p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
