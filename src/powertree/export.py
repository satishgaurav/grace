"""Results export: power, connections, reliability, FMECA and issues as CSV (one file, a section per table) or
an Excel workbook (a sheet per table). Used by the web app (/api/export) and the CLI (--export)."""
from __future__ import annotations

import csv
import io

from .analysis import AnalysisResult, analyze
from .model import Project
from .reliability import ReliabilityResult, compute

# in the order of an ECSS-Q-ST-30-02 FMECA worksheet, then the criticality numbers
FMECA_HEADER = ["item", "function", "failure_mode", "failure_cause", "share", "effect", "local_effect", "mode_fit",
                "end_effect", "severity", "p_mission", "pn", "sn", "cn", "critical_item", "propagates",
                "detection", "compensating_provisions", "remarks"]


def tables(project: Project, a: AnalysisResult, rel: ReliabilityResult) -> list[tuple[str, list[str], list[list]]]:
    """(title, header, rows) for each results table; a missing value is None."""
    power = [[r.name, r.kind, r.vin, r.iin, r.pin, r.pout, r.pdiss, r.p_iq, r.eff,
              r.tj if r.kind != "source" else None, r.severity] for r in (a.blocks[bid] for bid in a.order)]
    conns = []
    for e in a.edges:
        s, d = project.blocks[e.conn.src], project.blocks[e.conn.dst]
        conns.append([f"{s.name}.{s.out_label(e.conn.src_port)}", f"{d.name}.{d.in_label(e.conn.dst_port)}",
                      e.v, e.i, e.p])
    relrows = [[b.name, b.included, b.severity_label, b.critical_item, b.fit if b.included else None, b.mtbf,
                b.tj if b.included else None, b.af if b.included else None, b.share if b.included else None,
                b.note] for b in rel.blocks]
    for name, sev, r in (("LOSS_OF_MISSION", "1-2", rel), ("NO_MAJOR_DEGRADATION", "1-3", rel.no_major),
                         ("FULL_CAPABILITY", "1-4", rel.full)):
        if r is not None:
            relrows.append([name, None, sev, None, r.fit, r.mtbf, None, None, None,
                            f"R({rel.mission_h:g}h)={r.r_mission}"])
    target = float(project.settings.get("target_r") or 0)
    if target > 0 and rel.r_mission is not None:
        relrows.append(["REQUIREMENT", None, "1-2", None, None, None, None, None, None,
                        f"R({rel.mission_h:g}h) >= {target}: {'met' if rel.r_mission >= target else 'NOT met'}"])
    fmeca = [[m.block_name, m.function, m.mode, m.cause, m.share, m.effect, m.local_effect, m.fit, m.end_effect,
              m.severity_label, m.probability, m.pn, m.sn, m.cn, m.critical_item, m.propagates, m.detection,
              m.provisions, m.remarks] for m in rel.fmeca]
    return [
        ("Power", ["block", "kind", "vin_V", "iin_A", "pin_W", "pout_W", "heat_W", "iq_loss_W", "efficiency",
                   "tj_C", "status"], power),
        ("Connections", ["from", "to", "v_V", "i_A", "p_W"], conns),
        ("Reliability", ["block", "included", "severity", "critical_item", "fit", "mtbf_h", "tj_C",
                         "accel_factor", "share", "note"], relrows),
        ("FMECA", FMECA_HEADER, fmeca),
        ("Issues", ["severity", "message"], [[i.severity, i.message] for i in a.issues]),
    ]


def results(project: Project) -> list[tuple[str, list[str], list[list]]]:
    a = analyze(project)
    return tables(project, a, compute(project, a))


def to_csv(project: Project) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for n, (title, header, rows) in enumerate(results(project)):
        if n:
            w.writerow([])
        w.writerow([f"# {title}"])
        w.writerow(header)
        w.writerows([["" if v is None else v for v in row] for row in rows])
    return buf.getvalue()


def to_xlsx(project: Project) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for title, header, rows in results(project):
        sh = wb.create_sheet(title)
        sh.append(header)
        for row in rows:
            sh.append(row)
        for col in sh.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            sh.column_dimensions[col[0].column_letter].width = min(width + 2, 60)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write(project: Project, path: str) -> None:
    """Export to ``path``: Excel for .xlsx, CSV otherwise."""
    if path.lower().endswith(".xlsx"):
        with open(path, "wb") as fh:
            fh.write(to_xlsx(project))
    else:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write(to_csv(project))
