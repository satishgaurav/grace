"""Steady-state power / heat analysis of a power tree.

Method
------
The tree is a DAG (sources -> regulators/switches -> loads).  Voltages flow
downstream, currents flow upstream, and the two depend on each other (series
voltage drops, constant-power loads, efficiency curves), so the solver simply
alternates a forward voltage pass and a backward current pass until the
currents stop changing.

Per-block energy balance (this is what the UI shows)::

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
    state: str = "on"  # on | idle | off


_SEV_LABEL = {"ok": "OK", "warn": "Warning", "error": "ERROR"}


def status_label(r: BlockResult) -> str:
    if r.state == "off":
        return "OFF"
    base = _SEV_LABEL[r.severity]
    if r.state == "idle":
        return "Idle" if r.severity == "ok" else f"Idle – {base}"
    return base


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


@dataclass
class SubsetSummary:
    """Power balance for an arbitrary subset of blocks (e.g. an on-canvas selection)."""
    n_blocks: int = 0
    p_in_external: float = 0.0  # power entering the subset from outside it
    p_in_internal: float = 0.0  # power injected by source blocks inside the subset
    p_out_external: float = 0.0  # power leaving the subset to outside it
    p_heat: float = 0.0  # heat dissipated by blocks inside the subset
    p_load: float = 0.0  # power consumed by load blocks inside the subset
    eff: float | None = None  # useful power (passed on + used by loads inside) over total power in


def subset_summary(analysis: AnalysisResult, project: Project, block_ids: set[str]) -> SubsetSummary:
    s = SubsetSummary(n_blocks=len(block_ids))
    emap = {e.conn: e for e in analysis.edges}
    for c in project.connections:
        src_in, dst_in = c.src in block_ids, c.dst in block_ids
        if src_in == dst_in:
            continue  # both inside (no boundary crossed) or both outside (irrelevant)
        p = emap[c].p if c in emap else 0.0
        if dst_in:
            s.p_in_external += p
        else:
            s.p_out_external += p
    for bid in block_ids:
        r = analysis.blocks.get(bid)
        if r is None:
            continue
        s.p_heat += r.pdiss
        if r.kind == "source":
            s.p_in_internal += r.pout
        if r.kind == "load":
            s.p_load += r.pin
    total_in = s.p_in_external + s.p_in_internal
    useful = s.p_out_external + s.p_load  # what the section delivers: rails handed on and its own loads
    if total_in > 0 and useful > 0:
        s.eff = useful / total_in
    return s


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
    dropout = float(port.get("dropout", 0.0))
    if vout >= 0:
        return max(min(vout, vin - dropout), 0.0)
    return min(max(vout, vin + dropout), 0.0)  # negative rail: dropout reduces magnitude toward 0


def _current_ratings(b: Block, i_out: dict, bid: str) -> list[tuple[str, float, float]]:
    """(label, current, rated current) for each current limit a block has: per output and in total."""
    out = []
    if b.kind in ("regulator", "source"):
        for j, p in enumerate(b.ports):
            out.append((f"{b.name}/{p.get('name')}", i_out[(bid, j)], float(p.get("imax", 0) or 0)))
    if b.kind in ("regulator", "switch"):
        tot = sum(max(i_out[(bid, j)], 0.0) for j in range(b.n_out()))
        out.append((b.name, tot, float(b.get("imax") or 0)))
    return out


# --------------------------------------------------------------------------
def analyze(project: Project) -> AnalysisResult:
    st = project.settings
    scenario = st.get("scenario", "typ")
    corner = st.get("source_corner", "typ")
    ambient = float(st.get("ambient_c", 25.0))
    derate_tj = float(st.get("derate_tj_c", 0.0) or 0.0)  # 0 = no derating check
    derate_i = float(st.get("derate_i", 0.0) or 0.0)
    order = topo_order(project)
    blocks = project.blocks

    def source_voltage(p: dict) -> float:
        """A source port's output: fixed if controlled, else the toolbar's Min/Typ/Max corner."""
        if p.get("regulation") == "uncontrolled":
            return float(p.get(f"v_{corner}", p["v"]))
        return float(p["v"])

    inc: dict[tuple[str, int], list[Connection]] = defaultdict(list)
    outc: dict[tuple[str, int], list[Connection]] = defaultdict(list)
    for c in project.connections:
        inc[(c.dst, c.dst_port)].append(c)
        outc[(c.src, c.src_port)].append(c)

    v_out: dict[tuple[str, int], float | None] = {}
    i_out: dict[tuple[str, int], float] = defaultdict(float)
    i_in: dict[tuple[str, int], float] = defaultdict(float)
    i_in_per_conn: dict[Connection, float] = {}

    def _live(conns: list[Connection]) -> list[Connection]:
        return [c for c in conns if v_out.get((c.src, c.src_port)) is not None]

    def v_in(bid: str, p: int) -> float | None:
        """Rail voltage at input/VIN port ``p``, resolving multiple drivers per its redundancy mode."""
        conns = inc.get((bid, p))
        if not conns:
            return None
        if len(conns) == 1:
            return v_out.get((conns[0].src, conns[0].src_port))
        live = _live(conns)
        if not live:
            return None
        if project.port_redundancy(bid, p) != "hot_shared":
            live = sorted(live, key=lambda c: c.priority)
        return v_out.get((live[0].src, live[0].src_port))

    def split_current(bid: str, p: int, total: float) -> dict[Connection, float]:
        """How much of a port's total demanded current flows on each of its incoming connections."""
        conns = inc.get((bid, p), [])
        if len(conns) <= 1:
            return {c: total for c in conns}
        live = _live(conns)
        if not live:
            return {c: 0.0 for c in conns}
        if project.port_redundancy(bid, p) != "hot_shared":
            chosen = min(live, key=lambda c: c.priority)
            return {c: (total if c is chosen else 0.0) for c in conns}
        weights = {c: max(c.share, 0.0) for c in live}
        wsum = sum(weights.values()) or float(len(live))
        out = {c: 0.0 for c in conns}
        for c in live:
            out[c] = total * (weights[c] or 1.0) / wsum
        return out

    def load_current(port: dict, qty: int, v: float | None, state: str) -> float:
        if state == "idle":
            val = float(port.get("idle", 0.0)) * qty
        else:
            val = float(port["max"] if scenario == "max" else port["typ"]) * qty
        if port.get("model") == "power":
            return val / max(v if v is not None else float(port["vnom"]), V_FLOOR)
        return val

    def forward() -> None:
        for bid in order:
            b = blocks[bid]
            state = project.block_state(bid)
            if b.kind == "source":
                off = state == "off"
                for j, p in enumerate(b.ports):
                    v_out[(bid, j)] = None if off else source_voltage(p)
            elif b.kind == "regulator":
                vin = v_in(bid, 0)
                off = state == "off"
                for j, p in enumerate(b.ports):
                    if off or vin is None:
                        v_out[(bid, j)] = None
                    elif p["mode"] in ("linear", "push-pull"):
                        v_out[(bid, j)] = _linear_vout(p, vin)
                    else:
                        v_out[(bid, j)] = float(p["vout"])
            elif b.kind == "switch":
                vin = v_in(bid, 0)
                if state == "off" or vin is None:
                    v_out[(bid, 0)] = None
                else:
                    drop = float(b.get("vdrop")) + i_out[(bid, 0)] * float(b.get("ron"))
                    v_out[(bid, 0)] = max(vin - drop, 0.0) if vin >= 0 else min(vin + drop, 0.0)

    def backward() -> float:
        delta = 0.0
        i_in_per_conn.clear()
        for bid in reversed(order):
            b = blocks[bid]
            state = project.block_state(bid)
            for j in range(b.n_out()):
                i_out[(bid, j)] = sum(i_in_per_conn.get(c, 0.0) for c in outc[(bid, j)])
            new: dict[int, float] = {}
            if b.kind == "load":
                qty = int(b.get("quantity", 1))
                for k, p in enumerate(b.ports):
                    v = v_in(bid, k)
                    new[k] = 0.0 if state == "off" or v is None else load_current(p, qty, v, state)
            elif b.kind == "regulator":
                vin = v_in(bid, 0)
                if state == "off" or vin is None or vin == 0:
                    new[0] = 0.0
                else:
                    tot = float(b.get("iq_idle") if state == "idle" else b.get("iq"))
                    for j, p in enumerate(b.ports):
                        io = max(i_out[(bid, j)], 0.0)  # a sunk (negative) current goes to ground, not to VIN
                        if p["mode"] in ("linear", "push-pull"):
                            tot += io
                        else:
                            vo = v_out.get((bid, j)) or 0.0
                            tot += abs(vo) * io / (eta_at(p, io) * abs(vin))
                    new[0] = tot
            elif b.kind == "switch":
                if state == "off" or v_in(bid, 0) is None:
                    new[0] = 0.0
                else:
                    iq = float(b.get("iq_idle") if state == "idle" else b.get("iq"))
                    new[0] = i_out[(bid, 0)] + iq
            for k, val in new.items():
                delta = max(delta, abs(val - i_in[(bid, k)]))
                i_in[(bid, k)] = val
                for c, frac in split_current(bid, k, val).items():
                    i_in_per_conn[c] = frac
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
        state = project.block_state(bid)
        r = BlockResult(bid, b.name, b.kind, state=state)
        results[bid] = r

        if b.kind == "source":
            for j, p in enumerate(b.ports):
                io = i_out[(bid, j)]
                v = v_out.get((bid, j)) or 0.0
                r.outputs.append(PortResult(p["name"], v, io, abs(v) * io))
                if io < -1e-12:
                    add("warn", bid, f"{b.name}/{p['name']}: {-io:.3g} A flows back into the source - it must be "
                                     f"able to sink it")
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
                connected = bool(inc.get((bid, k)))
                i = i_in[(bid, k)]
                r.inputs.append(PortResult(p["name"], v, i, (abs(v) if v is not None else 0.0) * i))
                if state == "off":
                    pass  # intentionally gated off - no wiring/power warnings
                elif not connected:
                    add("warn", bid, f"{b.name}/{p['name']}: input not connected (load ignored)")
                elif v is None:
                    add("warn", bid, f"{b.name}/{p['name']}: rail is not powered")
                else:
                    tol = float(p["tol"]) / 100.0
                    a, b_ = float(p["vnom"]) * (1 - tol), float(p["vnom"]) * (1 + tol)
                    lo, hi = min(a, b_), max(a, b_)
                    if not (lo - 1e-9 <= v <= hi + 1e-9):
                        add("error", bid, f"{b.name}/{p['name']}: {v:.3f} V outside {lo:.3f}-{hi:.3f} V")
            r.powered = any(x.v is not None for x in r.inputs)
            r.pin = sum(x.p for x in r.inputs)
            r.iin = sum(x.i for x in r.inputs)
            r.pdiss = r.pin
            if r.pin < -1e-12:
                add("warn", bid, f"{b.name}: returns more power ({-r.pin:.3g} W) than it draws - "
                                 f"check the negative rail currents")
            r.vin = r.inputs[0].v if len(r.inputs) == 1 else None
        else:
            vin = v_in(bid, 0)
            r.vin = vin
            r.powered = vin is not None and state != "off"
            r.iin = i_in[(bid, 0)]
            r.pin = abs(vin) * r.iin if vin is not None else 0.0
            r.inputs.append(PortResult("VIN", vin, r.iin, r.pin))
            if state != "off" and not inc.get((bid, 0)):
                add("warn", bid, f"{b.name}: input not connected")
            for j in range(b.n_out()):
                v = v_out.get((bid, j))
                io = i_out[(bid, j)]
                r.outputs.append(PortResult(b.out_label(j), v, io, (abs(v) if v is not None else 0.0) * io))
            r.pout = sum(o.p for o in r.outputs)
            r.pdiss = max(r.pin - r.pout, 0.0) if r.powered else 0.0  # a sunk output's power adds to the heat
            if r.pin > 0 and all(o.i >= 0 for o in r.outputs):
                r.eff = r.pout / r.pin
            eff_iq = float(b.get("iq_idle") if state == "idle" else b.get("iq"))
            r.p_iq = abs(vin) * eff_iq if r.powered and vin is not None else 0.0
            summary.p_conv_loss += r.pdiss
            summary.p_iq += r.p_iq

            if b.kind == "regulator" and vin is not None and state != "off":
                lo, hi = float(b.get("vin_min")), float(b.get("vin_max"))
                if lo != 0 and vin < lo:
                    add("error", bid, f"{b.name}: Vin {vin:.3f} V below minimum {lo:g} V")
                if hi != 0 and vin > hi:
                    add("error", bid, f"{b.name}: Vin {vin:.3f} V above maximum {hi:g} V")
                for j, p in enumerate(b.ports):
                    if p["mode"] == "linear":
                        vout_target, dropout = float(p["vout"]), float(p["dropout"])
                        sagging = (vin - dropout < vout_target - 1e-9 if vout_target >= 0
                                  else vin + dropout > vout_target + 1e-9)
                        if sagging:
                            add("error", bid, f"{b.name}/{p['name']}: dropout - Vin {vin:.3f} V too low for "
                                              f"{vout_target:g} V (output sags to {v_out[(bid, j)]:.3f} V)")
                    if p["mode"] == "switching" and p.get("eta_curve"):
                        eta_at(p, i_out[(bid, j)], issues, bid)  # reports bad curves
                    im = float(p.get("imax", 0))
                    if im > 0 and i_out[(bid, j)] > im:
                        add("error", bid, f"{b.name}/{p['name']}: {i_out[(bid, j)]:.3g} A exceeds port limit {im:g} A")
                    sink = -i_out[(bid, j)]
                    if sink > 1e-12 and p["mode"] != "push-pull":
                        add("error", bid, f"{b.name}/{p['name']}: {sink:.3g} A pushed into a {p['mode']} output, "
                                          f"which can only source - use a push-pull output (op-amp / VTT buffer)")
                    elif sink > 0 and float(p.get("isink_max", 0)) > 0 and sink > float(p["isink_max"]):
                        add("error", bid, f"{b.name}/{p['name']}: sinks {sink:.3g} A, above its sink limit "
                                          f"{float(p['isink_max']):g} A")
            if b.kind in ("regulator", "switch") and state != "off":
                im = float(b.get("imax"))
                tot = sum(max(i_out[(bid, j)], 0.0) for j in range(b.n_out()))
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
        # ---- derating (design rule, e.g. ECSS-Q-ST-30-11): stress kept below a fraction of the rating
        if state != "off" and b.kind != "source" and derate_tj > 0 and r.tj > derate_tj and r.pdiss > 0 \
                and not (tjmax > 0 and r.tj > tjmax):
            add("warn", bid, f"{b.name}: derating - Tj {r.tj:.1f} C above the {derate_tj:g} C derating limit")
        if state != "off" and derate_i > 0:
            for name, i, rating in _current_ratings(b, i_out, bid):
                if rating > 0 and derate_i * rating < i <= rating:
                    add("warn", bid, f"{name}: derating - {i:.3g} A is {i / rating:.0%} of its {rating:g} A rating "
                                     f"(limit {derate_i:.0%})")
        if b.kind == "load":
            summary.p_load += r.pin

    if summary.p_source > 0:
        summary.eff = summary.p_load / summary.p_source
    edges = []
    for c in project.connections:
        v = v_out.get((c.src, c.src_port))
        i = i_in_per_conn.get(c, 0.0)
        edges.append(EdgeResult(c, v, i, (abs(v) if v is not None else 0.0) * i))

    for (bid, p), conns in inc.items():
        if len(conns) < 2 or project.port_redundancy(bid, p) != "hot_shared":
            continue
        vs = {round(v_out.get((c.src, c.src_port)) or 0.0, 6) for c in conns
              if v_out.get((c.src, c.src_port)) is not None}
        if len(vs) > 1:
            issues.append(Issue("warn", bid,
                                 f"{blocks[bid].name}: sources sharing this rail disagree in voltage "
                                 f"({', '.join(f'{v:g} V' for v in sorted(vs))})"))

    if not converged:
        issues.append(Issue("warn", None, f"solver did not converge in {MAX_ITER} iterations"))
    return AnalysisResult(results, edges, issues, summary, order, it, converged)
