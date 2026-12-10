"""JSON views of the engine's results for the web UI."""
from __future__ import annotations

import math
from dataclasses import asdict

from .. import datarate, mission, system, thermal
from ..analysis import AnalysisResult, subset_summary
from ..library import Template
from ..model import (BLOCK_FIELDS, COMPONENT_FIELDS, FAILURE_EFFECTS, KINDS, PORT_FIELDS, REDUNDANCY_CHOICES,
                     RELIABILITY_FIELDS, SEVERITY_CHOICES, STATE_FIELDS, FieldSpec, default_params, default_ports)
from ..reliability import ReliabilityResult, compute


def field_spec(f: FieldSpec) -> dict:
    return {"key": f.key, "label": f.label, "type": f.type, "default": f.default, "unit": f.unit, "scale": f.scale,
            "lo": f.lo, "hi": f.hi, "decimals": f.decimals, "choices": list(f.choices), "tip": f.tip,
            "units": [list(u) for u in f.units], **({"labels": list(f.labels)} if f.labels else {})}


def schema() -> dict:
    """Everything the UI needs to render the property editors (field types, limits, choices)."""
    return {
        "kinds": list(KINDS),
        "component_fields": [field_spec(f) for f in COMPONENT_FIELDS],
        "state_fields": [field_spec(f) for f in STATE_FIELDS],
        "block_fields": {k: [field_spec(f) for f in v] for k, v in BLOCK_FIELDS.items()},
        "port_fields": {k: [field_spec(f) for f in v] for k, v in PORT_FIELDS.items()},
        "reliability_fields": [field_spec(f) for f in RELIABILITY_FIELDS],
        "failure_effects": list(FAILURE_EFFECTS),
        "severity_choices": list(SEVERITY_CHOICES),
        "redundancy_choices": list(REDUNDANCY_CHOICES),
        "defaults": {k: {"params": default_params(k), "ports": default_ports(k)} for k in KINDS},
        "system": {
            "item_fields": {g: [field_spec(f) for f in fs] for g, fs in system.ITEM_FIELDS.items()},
            "model_fields": [field_spec(f) for f in system.MODEL_FIELDS],
            "interface_fields": [field_spec(f) for f in system.INTERFACE_FIELDS],
            "interface_type_fields": {k: list(v) for k, v in system.INTERFACE_TYPE_FIELDS.items()},
            "model_names": system.MODEL_NAMES,
            "mission_fields": {g: [field_spec(f) for f in fs] for g, fs in mission.MISSION_FIELDS.items()},
            "mode_fields": [field_spec(f) for f in mission.MODE_FIELDS],
            "thermal_node_fields": [field_spec(f) for f in thermal.NODE_FIELDS],
            "thermal_link_fields": [field_spec(f) for f in thermal.LINK_FIELDS],
        },
        "data": {
            "roles": list(datarate.ROLES),
            "block_fields": [field_spec(f) for f in datarate.DATA_FIELDS],
            "producer_fields": [field_spec(f) for f in datarate.PRODUCER_FIELDS],
            "channel_fields": [field_spec(f) for f in datarate.CHANNEL_FIELDS],
            "processor_fields": [field_spec(f) for f in datarate.PROCESSOR_FIELDS],
            "buffer_fields": [field_spec(f) for f in datarate.BUFFER_FIELDS],
            "memory_fields": [field_spec(f) for f in datarate.MEMORY_FIELDS],
            "storage_fields": [field_spec(f) for f in datarate.STORAGE_FIELDS],
            "link_fields": [field_spec(f) for f in datarate.LINK_FIELDS],
            "downlink_fields": [field_spec(f) for f in datarate.DOWNLINK_FIELDS],
            "stage_fields": [field_spec(f) for f in datarate.STAGE_FIELDS],
            "config_fields": [field_spec(f) for f in datarate.CONFIG_FIELDS],
            "modulations": dict(datarate.MODULATIONS),
            "link_standards": {k: {**datarate.link_defaults(k), "note": v[3]}
                               for k, v in datarate.LINK_STANDARDS.items()},
            "memory_standards": {k: datarate.memory_defaults(k) for k in datarate.MEMORY_STANDARDS},
            "nand_interfaces": dict(datarate.NAND_INTERFACES),
            "fpga_parts": {f.name: datarate.fpga_defaults(f.name) for f in datarate.FPGA_CATALOG},
        },
    }


def template(t: Template) -> dict:
    return {**t.to_dict(), "scope": t.scope}


def analysis(a: AnalysisResult) -> dict:
    return {
        "blocks": {bid: asdict(r) for bid, r in a.blocks.items()},
        "edges": [{"src": e.conn.src, "src_port": e.conn.src_port, "dst": e.conn.dst, "dst_port": e.conn.dst_port,
                   "v": e.v, "i": e.i, "p": e.p} for e in a.edges],
        "issues": [asdict(i) for i in a.issues],
        "summary": asdict(a.summary),
        "order": a.order,
        "converged": a.converged,
    }


def data(d: datarate.DataResult) -> dict:
    return {"blocks": [asdict(b) for b in d.blocks], "links": [asdict(l) for l in d.links],
            "issues": [asdict(i) for i in d.issues], "state": d.state, "max_util": d.max_util, "run_s": d.run_s,
            "mission_h": d.mission_h, "total_produced": d.total_produced, "total_stored": d.total_stored,
            "mission_stored": d.mission_stored, "day_produced": d.day_produced, "day_downlinked": d.day_downlinked,
            "paths": d.paths}


def _level(r: ReliabilityResult | None, curve: bool = False) -> dict | None:
    if r is None:
        return None
    out = {"fit": r.fit, "mtbf": r.mtbf, "r_mission": r.r_mission}
    if curve:
        out["curve"] = [[t, rt] for t, rt in r.curve(160)] if r.mtbf else []
    return out


def system_result(r: "system.SystemResult | None") -> dict | None:
    return asdict(r) if r else None


def reliability(r: ReliabilityResult) -> dict:
    blocks = []
    for b in r.blocks:
        blocks.append({
            "block_id": b.block_id, "name": b.name, "kind": b.kind, "included": b.included, "note": b.note,
            "tj": b.tj, "af": b.af, "fit": b.fit, "mtbf": b.mtbf, "share": b.share, "severity": b.severity,
            "severity_label": b.severity_label, "worst_level": b.worst_level, "critical_item": b.critical_item,
            "redundant": b.redundant, "in_group": b.in_group, "in_branch": b.in_branch, "takes_out": b.takes_out,
            "duty": b.duty,
        })
    fmeca = [{
        "block_id": m.block_id, "block_name": m.block_name, "mode": m.mode, "share": m.share, "effect": m.effect,
        "fit": m.fit, "end_effect": m.end_effect, "severity_label": m.severity_label, "level": m.level,
        "probability": m.probability, "pn": m.pn, "pn_name": m.pn_name, "sn": m.sn, "cn": m.cn,
        "critical_item": m.critical_item, "propagates": m.propagates, "detection": m.detection, "hits": m.hits,
        "cause": m.cause, "local_effect": m.local_effect, "provisions": m.provisions, "remarks": m.remarks,
        "function": m.function,
    } for m in r.fmeca]
    groups = []
    for g in r.branch_groups:  # as counted at loss of mission
        rm = g.reliability_at(r.mission_h)
        groups.append({"name": g.name, "mode": g.mode, "k": g.k, "n": len(g.branches),
                       "branches": [[m.name for m in br] for br in g.branches],
                       "r_mission": rm, "fit": g.lam_eq_at(r.mission_h) / 1e-9,
                       "r_branches": [math.prod(g._member_r(m, r.mission_h) for m in br) for br in g.branches]})
    return {
        "mission_h": r.mission_h, "mission_label": r.mission_label, "notes": r.notes,
        "loss_of_mission": _level(r, curve=True), "no_major": _level(r.no_major), "full": _level(r.full),
        "blocks": blocks, "fmeca": fmeca, "redundancy_groups": groups,
    }


def selection(project, a: AnalysisResult, system_rel: ReliabilityResult, block_ids: set[str]) -> dict:
    """Metrics for one section of the design (an on-canvas multi-selection): power balance across its
    boundary, heat and thermal margin, its reliability on its own and its share of the system's."""
    ids = {b for b in block_ids if b in project.blocks}
    s = subset_summary(a, project, ids)
    rel = compute(project, a, block_ids=ids)
    edges = {(e.conn.src, e.conn.src_port, e.conn.dst, e.conn.dst_port): e for e in a.edges}

    def crossing(c, inward: bool) -> dict:
        e = edges.get((c.src, c.src_port, c.dst, c.dst_port))
        src, dst = project.blocks[c.src], project.blocks[c.dst]
        return {"from": src.name, "to": dst.name, "rail": src.out_label(c.src_port) if inward else dst.in_label(c.dst_port),
                "v": e.v if e else None, "i": e.i if e else 0.0, "p": e.p if e else 0.0}
    inputs = [crossing(c, True) for c in project.connections if c.dst in ids and c.src not in ids]
    outputs = [crossing(c, False) for c in project.connections if c.src in ids and c.dst not in ids]

    rel_rows = {r.block_id: r for r in rel.blocks}
    rows, kinds = [], {k: 0 for k in ("source", "regulator", "switch", "load")}
    hottest = margin = None
    for bid in sorted(ids, key=lambda b: a.order.index(b) if b in a.order else 0):
        b, r, rr = project.blocks[bid], a.blocks.get(bid), rel_rows.get(bid)
        kinds[b.kind] += 1
        tj_max = float(b.get("tj_max") or 0) if b.kind != "source" else 0.0
        tj = r.tj if r is not None and b.kind != "source" else None
        headroom = tj_max - tj if tj is not None and tj_max > 0 else None
        if tj is not None and (hottest is None or tj > hottest["tj"]):
            hottest = {"name": b.name, "tj": tj}
        if headroom is not None and (margin is None or headroom < margin["headroom"]):
            margin = {"name": b.name, "headroom": headroom, "tj_max": tj_max}
        rows.append({
            "block_id": bid, "name": b.name, "kind": b.kind, "state": r.state if r else "on",
            "pin": r.pin if r else 0.0, "pdiss": r.pdiss if r else 0.0, "p_iq": r.p_iq if r else 0.0,
            "eff": r.eff if r else None, "tj": tj, "headroom": headroom,
            "included": bool(rr and rr.included), "fit": rr.fit if rr and rr.included else None,
            "share": rr.share if rr else 0.0, "severity_label": rr.severity_label if rr else "",
            "critical_item": bool(rr and rr.critical_item), "severity": r.severity if r else "ok",
        })
    p_heat_system = sum(r.pdiss for r in a.blocks.values())
    sys_fit = system_rel.fit
    issues = [{"severity": i.severity, "block_id": i.block_id, "message": i.message}
              for i in a.issues if i.block_id in ids]
    return {
        "power": {**asdict(s), "p_iq": sum(r["p_iq"] for r in rows), "p_in_total": s.p_in_external + s.p_in_internal,
                  "share_of_source": (s.p_in_external + s.p_in_internal) / a.summary.p_source
                  if a.summary.p_source > 0 else None,
                  "share_of_heat": s.p_heat / p_heat_system if p_heat_system > 0 else None},
        "kinds": kinds,
        "inputs": inputs,
        "outputs": outputs,
        "thermal": {"hottest": hottest, "min_headroom": margin},
        "issues": issues,
        "reliability": reliability(rel),
        "share_of_system_fit": rel.fit / sys_fit if sys_fit > 0 else None,
        "blocks": rows,
    }


def _license(meta) -> str:
    """A package's licence as its metadata states it: SPDX expression, else a short single-line License field,
    else the trove classifier (a License field holding the whole licence text is skipped)."""
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    lic = (meta.get("License") or "").strip()
    if lic and len(lic) <= 80 and "\n" not in lic:
        return lic
    for c in meta.get_all("Classifier") or []:
        if c.startswith("License :: ") and c.count("::") >= 2:
            return c.split("::")[-1].strip()
    return ""


def _homepage(meta) -> str:
    urls = {}
    for entry in meta.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        urls[label.strip().lower()] = url.strip()
    for label in ("homepage", "home", "repository", "source", "source code", "documentation"):
        if urls.get(label):
            return urls[label]
    return next(iter(urls.values()), "") or (meta.get("Home-page") or "")


def about() -> dict:
    """Grace's version and the open-source Python packages it uses directly (as installed here)."""
    import importlib.metadata as md
    import platform
    import re as _re
    from .. import __version__
    packages = []
    try:
        reqs = md.requires("grace") or []
    except md.PackageNotFoundError:
        reqs = []
    for req in reqs:
        name = _re.match(r"[A-Za-z0-9_.\-]+", req).group(0)
        extra = _re.search(r"extra == '([^']+)'", req)
        try:
            meta = md.metadata(name)
        except md.PackageNotFoundError:
            continue  # an optional extra that isn't installed here
        packages.append({"name": meta["Name"], "version": meta["Version"], "license": _license(meta),
                         "url": _homepage(meta), "summary": meta.get("Summary") or "",
                         "used_for": f"extra '{extra.group(1)}'" if extra else "engine / server"})
    try:
        own_license = _license(md.metadata("grace"))
    except md.PackageNotFoundError:
        own_license = ""
    return {"version": __version__, "license": own_license, "python": platform.python_version(),
            "packages": sorted(packages, key=lambda p: p["name"].lower())}
