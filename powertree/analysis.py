"""Steady-state power / heat analysis of a power tree.

Method
------
The tree is a DAG (sources -> regulators/switches -> loads).  Voltages flow
downstream, currents flow upstream, and the two depend on each other (series
voltage drops, constant-power loads, efficiency curves), so the solver simply
alternates a forward voltage pass and a backward current pass until the
currents stop changing.

Per-block energy balance (this is what the GUI shows)::

    Pin  = Vin * Iin                 power taken from the upstream rail
    Pout = sum(Vout_j * Iout_j)      power passed on to the next stage(s)
    Pdiss = Pin - Pout               heat in the block
          = conversion loss + Vin*Iq  (quiescent part is reported separately)

Loads convert everything they draw into heat (Pdiss = Pin).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .model import Block, Connection, Project, parse_curve

MAX_ITER = 100
TOL = 1e-12
V_FLOOR = 0.05  # avoids division by ~0 V for constant-power loads


@dataclass
class PortResult:
    name: str
    v: float | None
    i: float
    p: float


@dataclass
class BlockResult:
    block_id: str
    name: str
    kind: str
    powered: bool = True
    vin: float | None = None
    iin: float = 0.0
    pin: float = 0.0
    pout: float = 0.0
    pdiss: float = 0.0
    p_iq: float = 0.0
    eff: float | None = None
    tj: float | None = None
    inputs: list[PortResult] = field(default_factory=list)
    outputs: list[PortResult] = field(default_factory=list)
    severity: str = "ok"  # ok | warn | error


@dataclass
class EdgeResult:
    conn: Connection
    v: float | None
    i: float
    p: float


@dataclass
class Issue:
    severity: str  # error | warn | info
    block_id: str | None
    message: str


@dataclass
class Summary:
    p_source: float = 0.0
    p_load: float = 0.0
    p_conv_loss: float = 0.0  # heat in regulators + switches
    p_iq: float = 0.0  # portion of the above caused by quiescent current
    eff: float | None = None


@dataclass
class AnalysisResult:
    blocks: dict[str, BlockResult]
    edges: list[EdgeResult]
    issues: list[Issue]
    summary: Summary
    order: list[str]
    iterations: int = 0
    converged: bool = True


# --------------------------------------------------------------------------
def topo_order(project: Project) -> list[str]:
    indeg = {bid: 0 for bid in project.blocks}
    down = defaultdict(list)
    for c in project.connections:
        indeg[c.dst] += 1
        down[c.src].append(c.dst)
    ready = [b for b, d in indeg.items() if d == 0]
    order = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for m in down[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                ready.append(m)
    if len(order) != len(project.blocks):  # pragma: no cover - connect() prevents loops
        raise ValueError("power tree contains a loop")
    return order


def eta_at(port: dict, iout: float, issues: list | None = None, bid: str | None = None) -> float:
    """Efficiency of a switching output at load current ``iout``."""
    eta = float(port.get("eta", 0.9))
    text = port.get("eta_curve", "")
    if text and text.strip():
        try:
            pts = parse_curve(text)
        except ValueError as e:
            if issues is not None:
                issues.append(Issue("warn", bid, f"{port.get('name')}: efficiency curve ignored ({e})"))
            return max(eta, 1e-3)
        if pts:
            if iout <= pts[0][0]:
                return pts[0][1]
            if iout >= pts[-1][0]:
                return pts[-1][1]
            for (i0, e0), (i1, e1) in zip(pts, pts[1:]):
                if i0 <= iout <= i1:
                    if i1 == i0:
                        return e1
                    return e0 + (e1 - e0) * (iout - i0) / (i1 - i0)
    return max(eta, 1e-3)


def _linear_vout(port: dict, vin: float | None) -> float | None:
    if vin is None:
        return None
    vout = float(port["vout"])
    return max(min(vout, vin - float(port.get("dropout", 0.0))), 0.0)


# --------------------------------------------------------------------------
def analyze(project: Project) -> AnalysisResult:
    st = project.settings
    scenario = st.get("scenario", "typ")
    ambient = float(st.get("ambient_c", 25.0))
    order = topo_order(project)
    blocks = project.blocks

    inc: dict[tuple[str, int], Connection] = {(c.dst, c.dst_port): c for c in project.connections}
    outc: dict[tuple[str, int], list[Connection]] = defaultdict(list)
    for c in project.connections:
        outc[(c.src, c.src_port)].append(c)

    v_out: dict[tuple[str, int], float | None] = {}
    i_out: dict[tuple[str, int], float] = defaultdict(float)
    i_in: dict[tuple[str, int], float] = defaultdict(float)

    def v_in(bid: str, p: int) -> float | None:
        c = inc.get((bid, p))
        return v_out.get((c.src, c.src_port)) if c else None

    def load_current(port: dict, qty: int, v: float | None) -> float:
        val = float(port["max"] if scenario == "max" else port["typ"]) * qty
        if port.get("model") == "power":
            return val / max(v if v is not None else float(port["vnom"]), V_FLOOR)
        return val

    def forward() -> None:
        for bid in order:
            b = blocks[bid]
            if b.kind == "source":
                for j, p in enumerate(b.ports):
                    v_out[(bid, j)] = float(p["v"])
            elif b.kind == "regulator":
                vin = v_in(bid, 0)
                for j, p in enumerate(b.ports):
                    if vin is None:
                        v_out[(bid, j)] = None
                    elif p["mode"] == "linear":
                        v_out[(bid, j)] = _linear_vout(p, vin)
                    else:
                        v_out[(bid, j)] = float(p["vout"])
            elif b.kind == "switch":
                vin = v_in(bid, 0)
                if vin is None:
                    v_out[(bid, 0)] = None
                else:
                    drop = float(b.get("vdrop")) + i_out[(bid, 0)] * float(b.get("ron"))
                    v_out[(bid, 0)] = max(vin - drop, 0.0)

    def backward() -> float:
        delta = 0.0
        for bid in reversed(order):
            b = blocks[bid]
            for j in range(b.n_out()):
                i_out[(bid, j)] = sum(i_in[(c.dst, c.dst_port)] for c in outc[(bid, j)])
            new: dict[int, float] = {}
            if b.kind == "load":
                qty = int(b.get("quantity", 1))
                for k, p in enumerate(b.ports):
                    v = v_in(bid, k)
                    new[k] = load_current(p, qty, v) if v is not None else 0.0
            elif b.kind == "regulator":
                vin = v_in(bid, 0)
                if vin is None or vin <= 0:
                    new[0] = 0.0
                else:
                    tot = float(b.get("iq"))
                    for j, p in enumerate(b.ports):
                        io = i_out[(bid, j)]
                        if p["mode"] == "linear":
                            tot += io
                        else:
                            vo = v_out.get((bid, j)) or 0.0
                            tot += vo * io / (eta_at(p, io) * vin)
                    new[0] = tot
            elif b.kind == "switch":
                new[0] = i_out[(bid, 0)] + float(b.get("iq")) if v_in(bid, 0) is not None else 0.0
            for k, val in new.items():
                delta = max(delta, abs(val - i_in[(bid, k)]))
                i_in[(bid, k)] = val
        return delta

    it, converged = 0, False
    for it in range(1, MAX_ITER + 1):
        forward()
        if backward() < TOL:
            converged = True
            break
    forward()  # final consistent voltages

    # ---------------------------------------------------------- results
    issues: list[Issue] = []
    results: dict[str, BlockResult] = {}
    summary = Summary()

    def add(sev: str, bid: str, msg: str) -> None:
        issues.append(Issue(sev, bid, msg))
        r = results[bid]
        if sev == "error" or (sev == "warn" and r.severity == "ok"):
            r.severity = sev

    for bid in order:
        b = blocks[bid]
        r = BlockResult(bid, b.name, b.kind)
        results[bid] = r

        if b.kind == "source":
            for j, p in enumerate(b.ports):
                io = i_out[(bid, j)]
                v = float(p["v"])
                r.outputs.append(PortResult(p["name"], v, io, v * io))
            r.pout = sum(o.p for o in r.outputs)
            r.pin = r.pout
            summary.p_source += r.pout
            for j, p in enumerate(b.ports):
                im = float(p.get("imax", 0))
                if im > 0 and r.outputs[j].i > im:
                    add("error", bid, f"{b.name}/{p['name']}: {r.outputs[j].i:.3g} A exceeds source limit {im:g} A")
            continue

        # ---- sink side
        if b.kind == "load":
            qty = int(b.get("quantity", 1))
            for k, p in enumerate(b.ports):
                v = v_in(bid, k)
                connected = inc.get((bid, k)) is not None
                i = i_in[(bid, k)]
                r.inputs.append(PortResult(p["name"], v, i, (v or 0.0) * i))
                if not connected:
                    add("warn", bid, f"{b.name}/{p['name']}: input not connected (load ignored)")
                elif v is None:
                    add("warn", bid, f"{b.name}/{p['name']}: rail is not powered")
                else:
                    tol = float(p["tol"]) / 100.0
                    lo, hi = float(p["vnom"]) * (1 - tol), float(p["vnom"]) * (1 + tol)
                    if not (lo - 1e-9 <= v <= hi + 1e-9):
                        add("error", bid, f"{b.name}/{p['name']}: {v:.3f} V outside {lo:.3f}-{hi:.3f} V")
            r.powered = any(x.v is not None for x in r.inputs)
            r.pin = sum(x.p for x in r.inputs)
            r.iin = sum(x.i for x in r.inputs)
            r.pdiss = r.pin
            r.vin = r.inputs[0].v if len(r.inputs) == 1 else None
        else:
            vin = v_in(bid, 0)
            r.vin = vin
            r.powered = vin is not None
            r.iin = i_in[(bid, 0)]
            r.pin = (vin or 0.0) * r.iin
            r.inputs.append(PortResult("VIN", vin, r.iin, r.pin))
            if inc.get((bid, 0)) is None:
                add("warn", bid, f"{b.name}: input not connected")
            for j in range(b.n_out()):
                v = v_out.get((bid, j))
                io = i_out[(bid, j)]
                r.outputs.append(PortResult(b.out_label(j), v, io, (v or 0.0) * io))
            r.pout = sum(o.p for o in r.outputs)
            r.pdiss = max(r.pin - r.pout, 0.0) if r.powered else 0.0
            if r.pin > 0:
                r.eff = r.pout / r.pin
            r.p_iq = (vin or 0.0) * float(b.get("iq")) if r.powered else 0.0
            summary.p_conv_loss += r.pdiss
            summary.p_iq += r.p_iq

            if b.kind == "regulator" and vin is not None:
                lo, hi = float(b.get("vin_min")), float(b.get("vin_max"))
                if lo > 0 and vin < lo:
                    add("error", bid, f"{b.name}: Vin {vin:.3f} V below minimum {lo:g} V")
                if hi > 0 and vin > hi:
                    add("error", bid, f"{b.name}: Vin {vin:.3f} V above maximum {hi:g} V")
                for j, p in enumerate(b.ports):
                    if p["mode"] == "linear" and vin - float(p["dropout"]) < float(p["vout"]) - 1e-9:
                        add("error", bid, f"{b.name}/{p['name']}: dropout - Vin {vin:.3f} V too low for "
                                          f"{float(p['vout']):g} V (output sags to {v_out[(bid, j)]:.3f} V)")
                    if p["mode"] == "switching" and p.get("eta_curve"):
                        eta_at(p, i_out[(bid, j)], issues, bid)  # reports bad curves
                    im = float(p.get("imax", 0))
                    if im > 0 and i_out[(bid, j)] > im:
                        add("error", bid, f"{b.name}/{p['name']}: {i_out[(bid, j)]:.3g} A exceeds port limit {im:g} A")
            if b.kind in ("regulator", "switch"):
                im = float(b.get("imax"))
                tot = sum(i_out[(bid, j)] for j in range(b.n_out()))
                if im > 0 and tot > im:
                    add("error", bid, f"{b.name}: total output {tot:.3g} A exceeds limit {im:g} A")

        # ---- thermal
        theta = float(b.get("theta_ja"))
        r.tj = ambient + r.pdiss * theta
        tjmax = float(b.get("tj_max"))
        if tjmax > 0:
            if r.tj > tjmax:
                add("error", bid, f"{b.name}: Tj {r.tj:.1f} C exceeds {tjmax:g} C")
            elif r.tj > tjmax - 10:
                add("warn", bid, f"{b.name}: Tj {r.tj:.1f} C within 10 C of limit {tjmax:g} C")
        if b.kind == "load":
            summary.p_load += r.pin

    if summary.p_source > 0:
        summary.eff = summary.p_load / summary.p_source
    edges = []
    for c in project.connections:
        v = v_out.get((c.src, c.src_port))
        i = i_in[(c.dst, c.dst_port)]
        edges.append(EdgeResult(c, v, i, (v or 0.0) * i))
    if not converged:
        issues.append(Issue("warn", None, f"solver did not converge in {MAX_ITER} iterations"))
    return AnalysisResult(results, edges, issues, summary, order, it, converged)
