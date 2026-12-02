"""JSON views of the engine's results for the web UI."""
from __future__ import annotations

from dataclasses import asdict

from ..analysis import AnalysisResult
from ..library import Template
from ..model import (BLOCK_FIELDS, COMPONENT_FIELDS, FAILURE_EFFECTS, KINDS, PORT_FIELDS, REDUNDANCY_CHOICES,
                     RELIABILITY_FIELDS, SEVERITY_CHOICES, STATE_FIELDS, FieldSpec, default_params, default_ports)
from ..reliability import ReliabilityResult


def field_spec(f: FieldSpec) -> dict:
    return {"key": f.key, "label": f.label, "type": f.type, "default": f.default, "unit": f.unit, "scale": f.scale,
            "lo": f.lo, "hi": f.hi, "decimals": f.decimals, "choices": list(f.choices), "tip": f.tip}


def schema() -> dict:
    """Everything the UI needs to render the same property editors as the desktop app."""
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


def _level(r: ReliabilityResult | None, curve: bool = False) -> dict | None:
    if r is None:
        return None
    out = {"fit": r.fit, "mtbf": r.mtbf, "r_mission": r.r_mission}
    if curve:
        out["curve"] = [[t, rt] for t, rt in r.curve(160)] if r.mtbf else []
    return out


def reliability(r: ReliabilityResult) -> dict:
    blocks = []
    for b in r.blocks:
        blocks.append({
            "block_id": b.block_id, "name": b.name, "kind": b.kind, "included": b.included, "note": b.note,
            "tj": b.tj, "af": b.af, "fit": b.fit, "mtbf": b.mtbf, "share": b.share, "severity": b.severity,
            "severity_label": b.severity_label, "worst_level": b.worst_level, "critical_item": b.critical_item,
            "redundant": b.redundant, "in_group": b.in_group,
        })
    fmeca = [{
        "block_id": m.block_id, "block_name": m.block_name, "mode": m.mode, "share": m.share, "effect": m.effect,
        "fit": m.fit, "end_effect": m.end_effect, "severity_label": m.severity_label, "level": m.level,
        "probability": m.probability, "pn": m.pn, "pn_name": m.pn_name, "sn": m.sn, "cn": m.cn,
        "critical_item": m.critical_item, "propagates": m.propagates, "detection": m.detection, "hits": m.hits,
    } for m in r.fmeca]
    return {
        "mission_h": r.mission_h, "mission_label": r.mission_label, "notes": r.notes,
        "loss_of_mission": _level(r, curve=True), "no_major": _level(r.no_major), "full": _level(r.full),
        "blocks": blocks, "fmeca": fmeca,
    }
