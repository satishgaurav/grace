"""The thermal discipline: a lumped-parameter network, solved for the orbit-average temperatures of the hot and
cold cases (see mission.py).

An item's ``thermal`` holds its network: ``nodes`` (NODE_FIELDS: a lump of the spacecraft - a unit, a panel, a
mirror - optionally standing for a product-tree item, with the outside surface it radiates from) and ``links``
(LINK_FIELDS: conductive W/K, or radiative exchange in m^2 between two nodes). Boundary nodes are held at a
fixed temperature (e.g. a launcher interface, a cryocooler cold tip).

Each case balances, at every node,

    dissipation (the items it stands for, in the case's mode) + heater
  + solar  alpha A f_sun S (1 - eclipse)          orbit average
  + albedo alpha A f_earth F S rho cos(beta) / pi  F: a nadir face's view factor to the Earth
  + Earth IR  eps A f_earth F q_IR
  = sum over links of the heat it passes on  +  eps sigma A T^4 radiated to space

solved by Newton's method. A heater holds its node at its set point as long as its power allows (a thermostat,
orbit-averaged); heater power in the cold case is what the heaters need from the power system.

Orbit-averaged steady state: a first-order sizing model of the kind used in early phases, not a replacement for a
detailed transient model (ESATAN-TMS, Thermal Desktop) of the design.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .mission import SIGMA, Case
from .model import FieldSpec

K0 = 273.15

NODE_KINDS = ("node", "boundary")
LINK_KINDS = ("conductive", "radiative")

NODE_FIELDS = [
    FieldSpec("name", "Name", "str", "Node"),
    FieldSpec("kind", "Kind", "choice", "node", choices=NODE_KINDS,
              tip="Node: its temperature is solved. Boundary: held at a fixed temperature."),
    FieldSpec("t_fixed", "Fixed temperature", "float", 20.0, "degC", 1.0, -273, 2000, 1,
              tip="Boundary nodes only."),
    FieldSpec("q", "Extra dissipation", "float", 0.0, "W", 1.0, 0, 1e6, 3,
              tip="Besides what the items it stands for dissipate (their electrical power, in the case's mode)."),
    FieldSpec("area", "Outside area", "float", 0.0, "m²", 1.0, 0, 1e4, 4,
              tip="Surface that sees space (a radiator, an outer panel). 0: an internal node."),
    FieldSpec("alpha", "Solar absorptance", "float", 0.2, "", 1.0, 0, 1, 2,
              tip="e.g. white paint 0.2 (end of life 0.4), OSR 0.08 (0.15 end of life), black paint 0.95. Under "
                  "MLI: the blanket's effective value, about eps* x alpha_outer / eps_outer (0.01-0.02)."),
    FieldSpec("eps", "IR emittance", "float", 0.85, "", 1.0, 0, 1, 2,
              tip="e.g. white paint 0.88, OSR 0.8, black paint 0.88. Under MLI: its effective emittance eps*, "
                  "0.01-0.05."),
    FieldSpec("f_sun", "Sun view", "float", 0.0, "", 1.0, 0, 1, 2,
              tip="Orbit-average share of the area facing the sun: 1 sun-pointing, about 0.32 a face turning "
                  "with the orbit, 0 a radiator kept out of the sun."),
    FieldSpec("f_earth", "Earth view", "float", 0.0, "", 1.0, 0, 1, 2,
              tip="1: faces nadir; 0.5 about for a side face; 0 faces away (zenith)."),
    FieldSpec("heater", "Heater power", "float", 0.0, "W", 1.0, 0, 1e5, 2,
              tip="Largest power its heater can give. 0: no heater."),
    FieldSpec("heater_set", "Heater set point", "float", 0.0, "degC", 1.0, -273, 500, 1,
              tip="The heater holds the node at least this warm (orbit average) while its power allows."),
]
LINK_FIELDS = [
    FieldSpec("kind", "Kind", "choice", "conductive", choices=LINK_KINDS),
    FieldSpec("label", "Name", "str", "", tip="e.g. bolted joint, heat pipe, strap, MLI-wrapped cavity."),
    FieldSpec("g", "Conductance", "float", 0.0, "W/K", 1.0, 0, 1e6, 4,
              tip="Conductive links: a bolted joint is about 0.5-1 W/K, a heat pipe 1-20 W/K, a titanium "
                  "isolating standoff 0.01-0.05 W/K."),
    FieldSpec("gr", "Radiative exchange", "float", 0.0, "m²", 1.0, 0, 1e4, 4,
              tip="Radiative links: emittances, area and view factor in one (GR = eps_eff A F)."),
]
NODE_DEFAULTS = {f.key: f.default for f in NODE_FIELDS}
LINK_DEFAULTS = {f.key: f.default for f in LINK_FIELDS}


def _f(d: dict, key: str, defaults: dict) -> float:
    try:
        return float(d.get(key, defaults.get(key, 0.0)) or 0.0)
    except (TypeError, ValueError):
        return 0.0


@dataclass
class NodeResult:
    id: str
    name: str
    item: str | None
    t: dict[str, float | None] = field(default_factory=dict)  # degC by case
    heater: dict[str, float] = field(default_factory=dict)  # W by case
    dissipation: dict[str, float] = field(default_factory=dict)  # W by case (items + extra)
    absorbed: dict[str, float] = field(default_factory=dict)  # W from the environment by case
    radiated: dict[str, float] = field(default_factory=dict)  # W to space by case


@dataclass
class LinkResult:
    id: str
    flow: dict[str, float] = field(default_factory=dict)  # W from a to b by case


@dataclass
class ThermalResult:
    owner: str  # the item whose network this is
    nodes: list[NodeResult] = field(default_factory=list)
    links: list[LinkResult] = field(default_factory=list)
    heater: dict[str, float] = field(default_factory=dict)  # W, all heaters, by case
    converged: bool = True
    floating: list[str] = field(default_factory=list)  # nodes with no path to space or a boundary
    issues: list[str] = field(default_factory=list)


def _solve(a: list[list[float]], b: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting (the networks are small)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            if f:
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def solve(net: dict, cases: dict[str, Case], earth_view: float, heat: dict[str, dict[str, float]],
          owner: str = "") -> ThermalResult:
    """Solve one network. ``heat[case][node id]`` is the dissipation the items each node stands for give."""
    nodes = [n for n in net.get("nodes", []) or [] if isinstance(n, dict) and n.get("id")]
    ids = {n["id"] for n in nodes}
    links = [x for x in net.get("links", []) or [] if isinstance(x, dict) and x.get("a") in ids
             and x.get("b") in ids and x.get("a") != x.get("b")]
    out = ThermalResult(owner)
    by_id = {n["id"]: n for n in nodes}
    res = {n["id"]: NodeResult(n["id"], str(n.get("name", "")), n.get("item") or None) for n in nodes}
    out.nodes = list(res.values())
    out.links = [LinkResult(str(x.get("id", ""))) for x in links]

    # nodes with no way to lose heat (no outside area, no boundary reachable) have no steady state
    adj: dict[str, set[str]] = {i: set() for i in ids}
    for x in links:
        adj[x["a"]].add(x["b"])
        adj[x["b"]].add(x["a"])

    def sink(n: dict) -> bool:
        return n.get("kind") == "boundary" or (_f(n, "area", NODE_DEFAULTS) > 0 and _f(n, "eps", NODE_DEFAULTS) > 0)

    seen: set[str] = set()
    for i in ids:
        if i in seen:
            continue
        comp, stack = {i}, [i]
        while stack:
            for j in adj[stack.pop()]:
                if j not in comp:
                    comp.add(j)
                    stack.append(j)
        seen |= comp
        if not any(sink(by_id[j]) for j in comp):
            out.floating += sorted(comp, key=lambda j: str(by_id[j].get("name", "")))
    free = [n["id"] for n in nodes if n.get("kind") != "boundary" and n["id"] not in out.floating]
    if out.floating:
        out.issues.append(f"{len(out.floating)} node(s) cannot lose heat (no outside area and no link to one): "
                          + ", ".join(str(by_id[j].get("name", "")) for j in out.floating[:6]))

    for cname, case in cases.items():
        q_case = heat.get(cname, {})
        absorbed = {}
        for n in nodes:
            area = _f(n, "area", NODE_DEFAULTS)
            al, ep = _f(n, "alpha", NODE_DEFAULTS), _f(n, "eps", NODE_DEFAULTS)
            fs, fe = _f(n, "f_sun", NODE_DEFAULTS), _f(n, "f_earth", NODE_DEFAULTS) * earth_view
            absorbed[n["id"]] = area * (al * case.solar * fs * (1 - case.eclipse)
                                        + al * case.solar * case.albedo * fe * math.cos(math.radians(case.beta)) / math.pi
                                        + ep * case.ir * fe)
        diss = {n["id"]: _f(n, "q", NODE_DEFAULTS) + q_case.get(n["id"], 0.0) for n in nodes}
        temps = {n["id"]: _f(n, "t_fixed", NODE_DEFAULTS) + K0 for n in nodes if n.get("kind") == "boundary"}
        heaters = {n["id"]: 0.0 for n in nodes}
        held: set[str] = set()  # heater nodes held at their set point

        def residual(t: dict[str, float]) -> dict[str, float]:
            r = {i: diss[i] + absorbed[i] + heaters[i] - _f(by_id[i], "eps", NODE_DEFAULTS)
                 * SIGMA * _f(by_id[i], "area", NODE_DEFAULTS) * t[i] ** 4 for i in ids if i in t}
            for x in links:
                a, b = x["a"], x["b"]
                if a not in t or b not in t:
                    continue
                if x.get("kind") == "radiative":
                    q = SIGMA * _f(x, "gr", LINK_DEFAULTS) * (t[a] ** 4 - t[b] ** 4)
                else:
                    q = _f(x, "g", LINK_DEFAULTS) * (t[a] - t[b])
                r[a] -= q
                r[b] += q
            return r

        t = {**{i: 293.15 for i in free}, **temps}
        converged = True
        for _ in range(8):  # thermostats: hold, release, repeat
            unknown = [i for i in free if i not in held]
            for i in held:
                t[i] = _f(by_id[i], "heater_set", NODE_DEFAULTS) + K0
                heaters[i] = 0.0
            idx = {i: k for k, i in enumerate(unknown)}
            ok = False
            for _ in range(60):  # Newton
                r = residual(t)
                if all(abs(r[i]) < 1e-6 for i in unknown):
                    ok = True
                    break
                jac = [[0.0] * len(unknown) for _ in unknown]
                for i in unknown:
                    k = idx[i]
                    jac[k][k] -= 4 * _f(by_id[i], "eps", NODE_DEFAULTS) * SIGMA * _f(by_id[i], "area", NODE_DEFAULTS) * t[i] ** 3
                for x in links:
                    a, b = x["a"], x["b"]
                    if a not in t or b not in t:
                        continue
                    if x.get("kind") == "radiative":
                        ga = 4 * SIGMA * _f(x, "gr", LINK_DEFAULTS) * t[a] ** 3
                        gb = 4 * SIGMA * _f(x, "gr", LINK_DEFAULTS) * t[b] ** 3
                    else:
                        ga = gb = _f(x, "g", LINK_DEFAULTS)
                    if a in idx:
                        jac[idx[a]][idx[a]] -= ga
                        if b in idx:
                            jac[idx[a]][idx[b]] += gb
                    if b in idx:
                        jac[idx[b]][idx[b]] -= gb
                        if a in idx:
                            jac[idx[b]][idx[a]] += ga
                dx = _solve(jac, [-r[i] for i in unknown]) if unknown else []
                if dx is None:
                    break
                for i, d in zip(unknown, dx):
                    t[i] = max(3.0, t[i] + max(-60.0, min(60.0, d)))
            else:
                ok = False
            converged = converged and ok
            # what each held node needs to stay at its set point, and which heaters run
            r = residual(t)
            changed = False
            for i in list(held):
                need = -r[i]  # heat missing to balance at the set point
                if need <= 0:
                    held.discard(i)
                    changed = True
                elif need > _f(by_id[i], "heater", NODE_DEFAULTS):
                    held.discard(i)
                    heaters[i] = _f(by_id[i], "heater", NODE_DEFAULTS)
                    changed = True
                else:
                    heaters[i] = need
            for i in unknown:
                cap = _f(by_id[i], "heater", NODE_DEFAULTS)
                if cap > 0 and t[i] < _f(by_id[i], "heater_set", NODE_DEFAULTS) + K0 - 1e-6 and heaters[i] < cap:
                    held.add(i)
                    changed = True
            if not changed:
                break
        out.converged = out.converged and converged

        for n in nodes:
            i = n["id"]
            nr = res[i]
            nr.t[cname] = (t[i] - K0) if i in t else None
            nr.heater[cname] = heaters[i]
            nr.dissipation[cname] = diss[i]
            nr.absorbed[cname] = absorbed[i]
            nr.radiated[cname] = (_f(n, "eps", NODE_DEFAULTS) * SIGMA * _f(n, "area", NODE_DEFAULTS) * t[i] ** 4) if i in t else 0.0
        for x, lr in zip(links, out.links):
            a, b = x["a"], x["b"]
            if a in t and b in t:
                lr.flow[cname] = (SIGMA * _f(x, "gr", LINK_DEFAULTS) * (t[a] ** 4 - t[b] ** 4)
                                  if x.get("kind") == "radiative" else _f(x, "g", LINK_DEFAULTS) * (t[a] - t[b]))
            else:
                lr.flow[cname] = 0.0
        out.heater[cname] = sum(heaters.values())
    if not out.converged:
        out.issues.append("The thermal network did not converge: check for very large or very small couplings")
    return out
