"""System reliability from component MTBF / FIT data.

Model
-----
* Constant failure rate per part: lambda = 1/MTBF or FIT * 1e-9 (per hour), valid
  at the part's reference temperature ``t_ref``.
* Optional Arrhenius thermal acceleration using the junction temperature found
  by the power analysis:  AF = exp(Ea/k * (1/Tref - 1/Tj)),  lambda_use = lambda * AF.
* Parts are in series (any failure = system failure) - the usual parts-count
  prediction.  A part may be a k-of-n redundant group, and loads may have a
  ``quantity`` of identical devices (series copies of that group).
* System MTBF is 1/sum(lambda) when everything is in series; with redundancy it
  is the numerical integral of R(t).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .analysis import AnalysisResult
from .model import Project

K_BOLTZMANN_EV = 8.617333262e-5
FIT_TO_PER_HOUR = 1e-9


@dataclass
class BlockReliability:
    block_id: str
    name: str
    kind: str
    included: bool
    note: str = ""
    tj: float | None = None
    lam_ref: float = 0.0  # per hour, per unit, at reference temperature
    af: float = 1.0
    lam_unit: float = 0.0  # per hour, per unit, at use temperature
    quantity: int = 1  # series copies of the group
    n: int = 1
    k: int = 1
    lam_eq: float = 0.0  # equivalent constant rate of the whole block (per hour)
    share: float = 0.0  # fraction of system failure rate

    @property
    def fit(self) -> float:
        return self.lam_eq / FIT_TO_PER_HOUR

    @property
    def mtbf(self) -> float | None:
        return 1.0 / self.lam_eq if self.lam_eq > 0 else None

    @property
    def redundant(self) -> bool:
        return self.n > 1 and self.k < self.n


@dataclass
class ReliabilityResult:
    blocks: list[BlockReliability]
    lam_sys: float  # per hour (series-equivalent)
    mtbf: float | None
    mission_h: float
    r_mission: float | None
    notes: list[str] = field(default_factory=list)
    _redundant: list[BlockReliability] = field(default_factory=list, repr=False)
    _lam_series: float = 0.0

    @property
    def fit(self) -> float:
        return self.lam_sys / FIT_TO_PER_HOUR

    def reliability(self, t: float) -> float:
        r = math.exp(-self._lam_series * t)
        for b in self._redundant:
            r *= block_reliability_at(b, t)
        return r

    def curve(self, n: int = 200, t_max: float | None = None) -> list[tuple[float, float]]:
        if t_max is None:
            t_max = 2.0 * self.mtbf if self.mtbf else max(self.mission_h, 1.0)
        return [(t_max * i / n, self.reliability(t_max * i / n)) for i in range(n + 1)]


def arrhenius_af(ea: float, t_ref_c: float, tj_c: float) -> float:
    if ea <= 0:
        return 1.0
    return math.exp(ea / K_BOLTZMANN_EV * (1.0 / (t_ref_c + 273.15) - 1.0 / (tj_c + 273.15)))


def base_rate(rel_unit: str, value: float) -> float:
    """Failure rate per hour from an MTBF (hours) or FIT figure."""
    if value <= 0:
        return 0.0
    return 1.0 / value if rel_unit.startswith("MTBF") else value * FIT_TO_PER_HOUR


def k_of_n_reliability(r: float, n: int, k: int) -> float:
    return sum(math.comb(n, i) * r ** i * (1.0 - r) ** (n - i) for i in range(k, n + 1))


def block_reliability_at(b: BlockReliability, t: float) -> float:
    r_unit = math.exp(-b.lam_unit * t)
    return k_of_n_reliability(r_unit, b.n, b.k) ** b.quantity


def _group_mtbf_factor(n: int, k: int) -> float:
    """MTBF of an identical k-of-n group in units of the single-unit MTBF."""
    return sum(1.0 / i for i in range(k, n + 1))


def compute(project: Project, analysis: AnalysisResult | None = None) -> ReliabilityResult:
    st = project.settings
    mission = float(st.get("mission_h", 8760.0))
    derate = bool(st.get("thermal_derating", True))
    ambient = float(st.get("ambient_c", 25.0))

    rows: list[BlockReliability] = []
    notes: list[str] = []
    order = analysis.order if analysis else list(project.blocks)

    for bid in order:
        b = project.blocks[bid]
        row = BlockReliability(bid, b.name, b.kind, included=False)
        rows.append(row)
        if not b.get("in_rel", True):
            row.note = "excluded (outside system boundary)"
            continue
        lam_ref = base_rate(str(b.get("rel_unit")), float(b.get("rel_value")))
        if lam_ref <= 0:
            row.note = "no MTBF/FIT data - excluded"
            notes.append(f"{b.name}: no MTBF/FIT data, excluded from system figure")
            continue

        n, k = int(b.get("rel_n", 1)), int(b.get("rel_k", 1))
        if k > n:
            notes.append(f"{b.name}: required units k={k} > installed n={n}; using k=n")
            k = n
        tj = None
        if analysis and bid in analysis.blocks:
            tj = analysis.blocks[bid].tj
        if tj is None:
            tj = ambient
        af = arrhenius_af(float(b.get("ea")), float(b.get("t_ref")), tj) if derate else 1.0

        row.included = True
        row.tj, row.lam_ref, row.af = tj, lam_ref, af
        row.lam_unit = lam_ref * af
        row.n, row.k = n, k
        row.quantity = int(b.get("quantity", 1))
        row.lam_eq = row.quantity * row.lam_unit / _group_mtbf_factor(n, k)
        if row.redundant:
            row.note = f"{k}-of-{n} redundant"

    series_rows = [r for r in rows if r.included and not r.redundant]
    red_rows = [r for r in rows if r.included and r.redundant]
    lam_series = sum(r.lam_eq for r in series_rows)
    lam_total = lam_series + sum(r.lam_eq for r in red_rows)
    for r in rows:
        if r.included and lam_total > 0:
            r.share = r.lam_eq / lam_total

    res = ReliabilityResult(rows, lam_total, None, mission, None, notes, red_rows, lam_series)
    if not (series_rows or red_rows):
        notes.append("no components with reliability data")
        return res

    if not red_rows:
        res.mtbf = 1.0 / lam_series
    else:
        # tail decay rate of k-of-n group is k*lambda; integrate far enough out
        tail = lam_series + sum(r.quantity * r.k * r.lam_unit for r in red_rows)
        t_max, steps = 60.0 / tail, 20000
        h, acc, prev = t_max / steps, 0.0, 1.0
        for i in range(1, steps + 1):
            cur = res.reliability(i * h)
            acc += 0.5 * (prev + cur) * h
            prev = cur
        res.mtbf = acc
    res.r_mission = res.reliability(mission)
    return res
