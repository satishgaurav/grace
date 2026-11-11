"""System reliability from component MTBF / FIT data.

Model
-----
* Constant failure rate per part: lambda = 1/MTBF (hours or Mh) or FIT * 1e-9 (per hour),
  valid at the part's reference temperature ``t_ref``.
* Optional Arrhenius thermal acceleration using the junction temperature found
  by the power analysis:  AF = exp(Ea/k * (1/Tref - 1/Tj)),  lambda_use = lambda * AF.
* Parts are in series (any failure = system failure) - the usual parts-count
  prediction.  A part may be a k-of-n redundant group, and loads may have a
  ``quantity`` of identical devices (series copies of that group).
* Multiple sources feeding one rail (see ``Project.port_redundancy``) form a
  *source group*: hot-standby/hot-shared sources are both exposed to failure
  for the whole mission (active-parallel, "at least one survives"); a cold
  standby's backup is assumed unstressed until switched in, so it gets the
  distinct standby-redundancy (hypoexponential/Erlang) formula instead.
* System MTBF is 1/sum(lambda) when everything is in series; with redundancy
  (k-of-n or a source group) it is the numerical integral of R(t).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .analysis import AnalysisResult
from .model import Project

K_BOLTZMANN_EV = 8.617333262e-5
FIT_TO_PER_HOUR = 1e-9
MTBF_UNIT_HOURS = {"MTBF (h)": 1.0, "MTBF (Mh)": 1e6}
HOURS_PER_YEAR = 8760.0


def fmt_mission(hours: float, unit: str = "h") -> str:
    """Mission time for display, in the project's chosen unit (hours or years)."""
    return f"{hours / HOURS_PER_YEAR:.4g} y" if unit == "y" else f"{hours:g} h"


def fmt_fit(fit: float) -> str:
    """FIT for display: one decimal normally, 3 significant figures below 1 (life-test data is often < 1 FIT)."""
    return f"{fit:,.1f}" if fit >= 1.0 or fit <= 0.0 else f"{fit:.3g}"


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
    in_group: bool = False  # part of a cross-block source redundancy group (see SourceGroup)

    @property
    def fit(self) -> float:
        return self.lam_eq / FIT_TO_PER_HOUR

    @property
    def mtbf(self) -> float | None:
        return 1.0 / self.lam_eq if self.lam_eq > 0 else None

    @property
    def redundant(self) -> bool:
        return self.n > 1 and self.k < self.n


def _nudge_ties(lams: list[float]) -> list[float]:
    """Perturb repeated rates by a tiny deterministic amount to dodge 0/0 in the hypoexponential formula."""
    seen: dict[float, int] = {}
    out = []
    for lam in lams:
        key = round(lam, 12)
        n = seen.get(key, 0)
        seen[key] = n + 1
        out.append(lam * (1.0 + 1e-6 * n))
    return out


def hypoexp_survival(lams: list[float], t: float) -> float:
    """Survival function of a sum of independent Exp(lam_i) - i.e. cold standby with perfect switching."""
    if not lams:
        return 1.0
    if len(lams) == 1 or all(abs(lam - lams[0]) <= 1e-12 * max(lams[0], 1.0) for lam in lams):
        lam, n = lams[0], len(lams)
        return math.exp(-lam * t) * sum((lam * t) ** i / math.factorial(i) for i in range(n))
    adj = _nudge_ties(lams)
    total = 0.0
    for i, li in enumerate(adj):
        term = math.exp(-li * t)
        for j, lj in enumerate(adj):
            if j != i:
                term *= lj / (lj - li)
        total += term
    return total


@dataclass
class SourceGroup:
    """Multiple sources feeding one rail/VIN (see ``Project.port_redundancy``)."""
    mode: str  # hot_shared | hot_standby | cold_standby
    members: list[BlockReliability]
    rail: str = ""

    def reliability_at(self, t: float) -> float:
        lams = [m.lam_eq for m in self.members]
        if self.mode == "cold_standby":
            return hypoexp_survival(lams, t)
        return 1.0 - math.prod(1.0 - math.exp(-lam * t) for lam in lams)  # hot: active-parallel, >=1 survives

    def tail_rate(self) -> float:
        lams = [m.lam_eq for m in self.members]
        return min(lams) if lams else 0.0

    def lam_eq_at(self, t: float) -> float:
        """Mission-equivalent constant rate, for the FIT/share summary only (R(t) above is exact)."""
        r = self.reliability_at(t)
        if r <= 0.0 or t <= 0.0:
            return float("inf")
        if r >= 1.0:
            return 0.0
        return -math.log(r) / t


@dataclass
class ReliabilityResult:
    blocks: list[BlockReliability]
    lam_sys: float  # per hour (series-equivalent)
    mtbf: float | None
    mission_h: float
    r_mission: float | None
    notes: list[str] = field(default_factory=list)
    mission_unit: str = "h"  # display unit only; mission_h is always hours
    _redundant: list[BlockReliability] = field(default_factory=list, repr=False)
    _groups: list[SourceGroup] = field(default_factory=list, repr=False)
    _lam_series: float = 0.0

    @property
    def fit(self) -> float:
        return self.lam_sys / FIT_TO_PER_HOUR

    @property
    def mission_label(self) -> str:
        return fmt_mission(self.mission_h, self.mission_unit)

    def reliability(self, t: float) -> float:
        r = math.exp(-self._lam_series * t)
        for b in self._redundant:
            r *= block_reliability_at(b, t)
        for g in self._groups:
            r *= g.reliability_at(t)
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
    """Failure rate per hour from an MTBF (hours or Mh) or FIT figure."""
    if value <= 0:
        return 0.0
    if rel_unit.startswith("MTBF"):
        return 1.0 / (value * MTBF_UNIT_HOURS.get(rel_unit, 1.0))
    return value * FIT_TO_PER_HOUR


def k_of_n_reliability(r: float, n: int, k: int) -> float:
    return sum(math.comb(n, i) * r ** i * (1.0 - r) ** (n - i) for i in range(k, n + 1))


def block_reliability_at(b: BlockReliability, t: float) -> float:
    r_unit = math.exp(-b.lam_unit * t)
    return k_of_n_reliability(r_unit, b.n, b.k) ** b.quantity


def _group_mtbf_factor(n: int, k: int) -> float:
    """MTBF of an identical k-of-n group in units of the single-unit MTBF."""
    return sum(1.0 / i for i in range(k, n + 1))


def compute(project: Project, analysis: AnalysisResult | None = None,
            block_ids: set[str] | None = None) -> ReliabilityResult:
    """Reliability for the whole project, or (with ``block_ids``) just a selected subset of blocks -
    e.g. for an on-canvas selection. A source group only forms when ALL of its member blocks are in
    scope; a partly-selected group's included members fall back to plain series treatment."""
    st = project.settings
    mission = float(st.get("mission_h", 8760.0))
    derate = bool(st.get("thermal_derating", True))
    ambient = float(st.get("ambient_c", 25.0))

    rows: list[BlockReliability] = []
    notes: list[str] = []
    order = analysis.order if analysis else list(project.blocks)
    if block_ids is not None:
        order = [bid for bid in order if bid in block_ids]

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

    # -- source redundancy groups: 2+ connections into one rail/VIN with a non-"single" mode
    by_id = {r.block_id: r for r in rows}
    groups: list[SourceGroup] = []
    seen_ports: set[tuple[str, int]] = set()
    for c in project.connections:
        key = (c.dst, c.dst_port)
        if key in seen_ports or c.dst not in by_id:
            continue
        seen_ports.add(key)
        conns = [cc for cc in project.connections if cc.dst == c.dst and cc.dst_port == c.dst_port]
        if len(conns) < 2:
            continue
        mode = project.port_redundancy(c.dst, c.dst_port)
        if mode == "single":
            continue
        if any(cc.src not in by_id for cc in conns):
            continue  # not all redundant branches are in scope - the ones present fall back to series
        members = [by_id[cc.src] for cc in conns if by_id[cc.src].included]
        if len(members) < 2:
            continue  # not enough parts with reliability data to form a real group
        rail = project.blocks[c.dst].name
        groups.append(SourceGroup(mode, members, rail))
        for m in members:
            m.in_group = True
            m.note = f"{mode.replace('_', ' ')} source for {rail}"

    series_rows = [r for r in rows if r.included and not r.redundant and not r.in_group]
    red_rows = [r for r in rows if r.included and r.redundant and not r.in_group]
    lam_series = sum(r.lam_eq for r in series_rows)
    lam_redundant = sum(r.lam_eq for r in red_rows)
    group_lam = {id(g): g.lam_eq_at(mission) for g in groups}
    lam_groups = sum(group_lam.values())
    lam_total = lam_series + lam_redundant + lam_groups

    for r in series_rows + red_rows:
        if lam_total > 0:
            r.share = r.lam_eq / lam_total
    for g in groups:
        gl = group_lam[id(g)]
        wsum = sum(m.lam_eq for m in g.members) or 1.0
        for m in g.members:
            m.share = (gl * (m.lam_eq / wsum)) / lam_total if lam_total > 0 else 0.0

    res = ReliabilityResult(rows, lam_total, None, mission, None, notes, str(st.get("mission_unit", "h")),
                            red_rows, groups, lam_series)
    if not (series_rows or red_rows or groups):
        notes.append("no components with reliability data")
        return res

    if not red_rows and not groups:
        res.mtbf = 1.0 / lam_series
    else:
        # tail decay rate of a k-of-n group is k*lambda, of a source group its slowest member; integrate
        # far enough out to capture effectively all of the remaining probability mass
        tail = (lam_series + sum(r.quantity * r.k * r.lam_unit for r in red_rows)
                + sum(g.tail_rate() for g in groups))
        t_max, steps = 60.0 / tail, 20000
        h, acc, prev = t_max / steps, 0.0, 1.0
        for i in range(1, steps + 1):
            cur = res.reliability(i * h)
            acc += 0.5 * (prev + cur) * h
            prev = cur
        res.mtbf = acc
    res.r_mission = res.reliability(mission)
    return res
