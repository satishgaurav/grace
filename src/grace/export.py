"""Results export: power, connections, reliability, FMECA, data rates, the satellite's product tree and issues as CSV (one file, a section per table) or
an Excel workbook (a sheet per table). Used by the web app (/api/export) and the CLI (--export)."""
from __future__ import annotations

import csv
import io

from . import datacalc, datarate, system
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


def data_tables(d: datarate.DataResult) -> list[tuple[str, list[str], list[list]]]:
    """The data-rate budget: one row per data link and per block that makes, moves or stores data."""
    def mb(bits_s: float) -> float:
        return bits_s / 8e6
    links = [[l.src_name, l.dst_name, l.label, l.standard, l.payload, l.rate / 1e6, l.capacity / 1e6, l.util,
              l.mission_avg / 1e6, l.severity] for l in d.links]
    blocks = []
    for b in d.blocks:
        if b.role == "processor":
            detail = (f"internal RAM {b.ram_int_need / datarate.MBIT:.3f} of {b.ram_int / datarate.MBIT:.3f} Mbit"
                      f"{f' ({b.ram_blocks_need} of {b.ram_blocks} blocks)' if b.ram_blocks else ''}; external "
                      f"{b.ram_ext_need / datarate.MBIT:.3f} Mbit; compressor cores {b.comp_cores}")
        elif b.role == "memory":
            detail = (f"{b.mem_demand / 1e6:.0f} of {b.mem_usable / 1e6:.0f} MB/s usable (peak {b.mem_peak / 1e6:.0f},"
                      f" packing {b.mem_packing:.3f}); buffers {b.mem_need / datarate.GBIT:.4g} of "
                      f"{b.mem_size / datarate.GBIT:.4g} Gbit")
        elif b.role == "storage":
            detail = (f"{b.devices} devices, {b.sto_write_typ / 1e6:.0f} (EOL {b.sto_write_eol / 1e6:.0f}) MB/s each; "
                      f"needed {b.devices_typ:.2f} (EOL {b.devices_eol:.2f}); fill "
                      f"{'-' if b.fill_s is None else f'{b.fill_s:.0f} s'}; {b.day_in / datarate.GBYTE:.3g} GB/day in, "
                      f"{b.day_out / datarate.GBYTE:.3g} out; mission writes {b.mission_writes:.0f}"
                      f"{f' of {b.endurance:.0f}' if b.endurance else ''}")
        elif b.role == "downlink":
            detail = (f"{b.dl_capacity / 1e6:.4g} Mbit/s usable; live {b.dl_live / 1e6:.4g}, playback "
                      f"{b.dl_playback / 1e6:.4g} Mbit/s")
        elif b.role == "producer":
            detail = "; ".join(f"{c['name']} {c['rate'] / 1e6:.4g} Mbit/s" for c in b.produced)
        else:
            detail = ""
        blocks.append([b.name, b.role, b.state, mb(b.rate_in), mb(b.rate_out), mb(b.mission_avg_in), b.util,
                       b.util_eol, detail, b.severity])
    return [
        ("Data links", ["from", "to", "label", "standard", "carries", "rate_Mbit_s", "capacity_Mbit_s",
                        "utilisation", "mission_avg_Mbit_s", "status"], links),
        ("Data blocks", ["block", "role", "state", "in_MB_s", "out_MB_s", "mission_avg_in_MB_s", "utilisation",
                         "utilisation_eol", "detail", "status"], blocks),
    ]


def results(project: Project) -> list[tuple[str, list[str], list[list]]]:
    a = analyze(project)
    out = tables(project, a, compute(project, a))
    d = datarate.compute(project)
    if d.active:
        issues = out.pop()
        issues[2].extend([i.severity, i.message] for i in d.issues)
        out += [*data_tables(d), ("Data calculations", ["section", "description", "value", "unit", "how", "comment",
                                                        "status"], sheet_rows(datacalc.sheet(project, d))), issues]
    s = system.compute(project, a)
    if s is not None:
        issues = out.pop()
        issues[2].extend([i.severity, i.message] for i in s.issues)
        out += [*system_tables(project, s), issues]
    return out


def system_tables(project: Project, s: system.SystemResult) -> list[tuple[str, list[str], list[list]]]:
    """The product tree with its roll-ups, one row per item (the path shows where it sits), and the totals."""
    items = {i["id"]: i for i in project.system.get("items", [])}
    path: list[str] = []
    rows = []
    for r in s.items:
        del path[r.depth:]
        path.append(r.name)
        i = items[r.id]
        rows.append([" / ".join(path), r.level, r.discipline, r.qty, i.get("part_no", ""), i.get("material", ""),
                     i.get("status", "planned"), r.mass, r.mass_margin, r.power, r.r_mission if r.has_rel else None,
                     r.t_env[0] if r.t_env else None, r.t_env[1] if r.t_env else None, r.t_margin])
    rows.append(["TOTAL", None, None, None, None, None, None, s.mass, s.mass_margin, s.power, s.r_mission, None,
                 None, None])
    rows.append([f"TOTAL with {s.system_margin:.0%} system margin", None, None, None, None, None, None, None,
                 s.mass_total, None, None, None, None, None])
    lines = {x.get("id"): x for x in project.system.get("interfaces", []) or [] if isinstance(x, dict)}
    names = {i.id: i.name for i in s.items}
    iface_rows = [[r.type, names.get(r.a), names.get(r.b), r.label, lines.get(r.id, {}).get("v") or None,
                   r.power if r.type == "power" else None, lines.get(r.id, {}).get("standard") or None,
                   r.rate / 1e6 if r.rate else None, lines.get(r.id, {}).get("fasteners") or None,
                   lines.get(r.id, {}).get("fastener") or None, lines.get(r.id, {}).get("g") or None]
                  for r in s.interfaces]
    return [("Product tree", ["item", "level", "discipline", "qty", "part_no", "material", "status", "mass_kg",
                              "mass_with_margin_kg", "power_W", "r_mission", "t_pred_min_C", "t_pred_max_C",
                              "t_margin_C"], rows),
            ("Interfaces", ["type", "from", "to", "name", "v_V", "power_W", "standard", "rate_Mbit_s", "fasteners",
                            "fastener", "conductance_W_K"], iface_rows)]


def sheet_rows(sections: list[dict]) -> list[list]:
    """The calculation sheet flattened to rows: tables become a header row and one row per line."""
    out = []
    for sec in sections:
        out.append([sec["title"], None, None, None, None, None, sec["status"]])
        for it in sec["items"]:
            if "head" in it:
                out.append([None, it["head"], None, None, None, None, None])
            elif "columns" in it:
                out.append([None, " | ".join(it["columns"]), None, None, None, None, None])
                for r, st in zip(it["rows"], it["status"]):
                    out.append([None, " | ".join(_cell(v) for v in r), None, None, None, None, st])
            else:
                out.append([None, it["label"], it["value"], it["unit"], it["how"], it["note"], it["status"]])
    return out


def _cell(v) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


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
