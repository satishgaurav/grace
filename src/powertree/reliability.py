"""System reliability and FMECA from component MTBF / FIT data.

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
* Failure severity (block field ``severity``, ECSS-Q-ST-30C Table 5-1): 1 catastrophic (failure
  propagation), 2 critical (loss of mission), 3 major and 4 minor mission degradation - the
  consequence of *losing* the block. "auto" (default) takes the worst level of what the block feeds
  (ECSS 5.4.1f: hardware criticality = highest of the functions it implements), a block feeding
  nothing is level 2, and a level inherited from a level-1 block is capped at 2 (losing its supply
  doesn't propagate). An explicit level is still raised to that of a regulator/switch/single-rail
  load it is the input of, since its loss takes that block out. Severity ignores redundancy
  (ECSS 5.3.2b); the SP/R suffix and critical-item flag (ECSS 6.5a) report it.
* Failure modes (FMEA/FMECA, ECSS-Q-ST-30C 6.4.2.2; block param ``failure_modes``): a part's rate is
  apportioned over its modes, each with an effect (FAILURE_EFFECTS). Shares that don't sum to 100 %
  leave the remainder as "loss of output"; no modes = one "loss of output" mode at 100 %.
  - loss of output: the block's own severity; redundancy (k-of-n, source groups) can mask it.
  - short on input / output rail: collapses that whole net (every supplier output and consumer input
    wired together) and climbs upstream through any supplier that doesn't contain shorts
    (``contains_faults``; sources always do). Everything on the nets is lost.
  - overvoltage on output: damages every consumer on the output net (passed on through switches).
  - degraded: the severity given on the mode.
  A mode's level is the worst of the block's own loss and what it takes out. Modes other than loss of
  output defeat redundancy, so each is a single series term ``quantity * n * lambda_unit * share``.
* Success levels (ECSS 5.3.1b): the headline figure is loss of mission - every mode of level 1-2;
  ``no_major`` (1-3) and ``full`` (all modes) are given when they differ.
* FMECA criticality number (ECSS-Q-ST-30-02, cited by ECSS-Q-ST-30C 6.5a.2): CN = SN * PN, with
  SN = 5 - severity level and PN from the mode's probability over the mission (PROBABILITY_LEVELS).
  CN >= 6, a single-point mode of level 1-3, or a mode propagating beyond the block marks a
  dependability critical item (ECSS 6.5a).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import copy

from .analysis import AnalysisResult, analyze
from .model import FAILURE_EFFECTS, Project

K_BOLTZMANN_EV = 8.617333262e-5
FIT_TO_PER_HOUR = 1e-9
MTBF_UNIT_HOURS = {"MTBF (h)": 1.0, "MTBF (Mh)": 1e6}
HOURS_PER_YEAR = 8760.0

LOSS, SHORT_IN, SHORT_OUT, OVERVOLTAGE, DEGRADED = FAILURE_EFFECTS
PROPAGATING = (SHORT_IN, SHORT_OUT, OVERVOLTAGE)
# ECSS-Q-ST-30-02 probability numbers: (PN, lower bound of mission probability, name)
PROBABILITY_LEVELS = ((4, 1e-1, "probable"), (3, 1e-3, "occasional"), (2, 1e-5, "remote"),
                      (1, 0.0, "extremely remote"))
CRITICAL_CN = 6  # ECSS-Q-ST-30C 6.5a.2


def fmt_mission(hours: float, unit: str = "h") -> str:
    """Mission time for display, in the project's chosen unit (hours or years)."""
    return f"{hours / HOURS_PER_YEAR:.4g} y" if unit == "y" else f"{hours:g} h"


def fmt_fit(fit: float) -> str:
    """FIT for display: one decimal normally, 3 significant figures below 1 (life-test data is often < 1 FIT)."""
    return f"{fit:,.1f}" if fit >= 1.0 or fit <= 0.0 else f"{fit:.3g}"


def probability_number(p: float) -> tuple[int, str]:
    for pn, lo, name in PROBABILITY_LEVELS:
        if p > lo:
            return pn, name
    return 1, "extremely remote"


@dataclass
class ModeResult:
    """One FMECA line: a failure mode of one block."""
    block_id: str
    block_name: str
    mode: str
    share: float  # fraction of the block's failure rate
    effect: str  # one of FAILURE_EFFECTS
    level: int  # ECSS severity level of the end effect
    lam: float  # per hour, for the whole block (quantity * n units)
    hits: list = field(default_factory=list)  # names of other blocks lost
    detection: str = ""  # detection / compensating provisions (from the user)
    single_point: bool = True  # False only for loss of output of a redundant block
    probability: float = 0.0  # over the mission
    pn: int = 1
    pn_name: str = ""
    stages: list = field(default_factory=list)  # loss of output: the blocks lost in turn (names per step)
    # FMECA worksheet (ECSS-Q-ST-30-02): free text from the user, carried to the table and the exports
    cause: str = ""
    local_effect: str = ""
    provisions: str = ""  # compensating provisions (design or operational)
    remarks: str = ""  # remarks / recommendations
    function: str = ""  # the item's function

    @property
    def propagates(self) -> bool:
        return self.effect in PROPAGATING and bool(self.hits)

    @property
    def sn(self) -> int:
        return 5 - self.level

    @property
    def cn(self) -> int:
        return self.sn * self.pn

    @property
    def fit(self) -> float:
        return self.lam / FIT_TO_PER_HOUR

    @property
    def severity_label(self) -> str:
        return f"{self.level}{'SP' if self.single_point else 'R'}"

    @property
    def critical_item(self) -> bool:
        return (self.level == 1 or self.cn >= CRITICAL_CN or self.propagates
                or (self.single_point and self.level <= 3))

    @property
    def end_effect(self) -> str:
        if self.effect == DEGRADED:
            return "degraded performance"
        if not self.hits:
            return f"loss of {self.block_name}"
        if self.stages:  # a chain: what it powers or signals, then what those power or signal, ...
            return f"loss of {self.block_name}; takes out {_chain_text(self.stages)}"
        shown = ", ".join(self.hits[:4]) + (f" + {len(self.hits) - 4} more" if len(self.hits) > 4 else "")
        verb = "damages" if self.effect == OVERVOLTAGE else "takes out"
        return f"loss of {self.block_name}; {verb} {shown}"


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
    lam_unit: float = 0.0  # per hour, per unit, at use temperature (all failure modes)
    quantity: int = 1  # series copies of the group
    n: int = 1
    k: int = 1
    lam_eq: float = 0.0  # equivalent constant rate of the whole block, all modes (per hour)
    share: float = 0.0  # fraction of the headline (loss of mission) failure rate
    in_group: bool = False  # part of a cross-block source redundancy group (see SourceGroup)
    in_branch: str = ""  # name of the redundancy group (parallel branches, see BranchGroup) it belongs to
    severity: int = 2  # ECSS-Q-ST-30 severity category of losing this block (see criticality())
    alpha_loss: float = 1.0  # share of failures that are "loss of output" (what redundancy can mask)
    modes: list[ModeResult] = field(default_factory=list)
    takes_out: list = field(default_factory=list)  # names of the blocks lost with it, step by step
    duty: float = 1.0  # share of the mission it operates (on or idle) under the mission profile
    dormant_ratio: float = 0.0  # failure rate while unpowered, as a share of the reference rate

    @property
    def critical(self) -> bool:
        """Losing it is loss of mission (severity 1-2)."""
        return self.severity <= 2

    @property
    def single_point(self) -> bool:
        return not self.redundant and not self.in_group and not self.in_branch

    @property
    def severity_label(self) -> str:
        """ECSS 5.3.2d style: level + SP (single point) or R (redundant), e.g. '2SP'."""
        return f"{self.severity}{'SP' if self.single_point else 'R'}"

    @property
    def propagates(self) -> bool:
        return any(m.propagates for m in self.modes)

    @property
    def worst_level(self) -> int:
        """Worst severity over all its failure modes (e.g. a level-3 block whose short is level 2)."""
        return min([self.severity] + [m.level for m in self.modes])

    @property
    def critical_item(self) -> bool:
        """Dependability critical item per ECSS-Q-ST-30C 6.5a - any of its failure modes qualifies."""
        if not self.included:
            return False
        if self.modes:
            return any(m.critical_item for m in self.modes)
        return self.severity == 1 or (self.single_point and self.severity <= 3)

    @property
    def lam_unit_loss(self) -> float:
        return self.lam_unit * self.alpha_loss

    @property
    def lam_dormant_loss(self) -> float:
        """Loss-of-output rate while waiting unpowered as a cold spare (no thermal acceleration)."""
        return self.quantity * self.lam_ref * self.dormant_ratio * self.alpha_loss / _group_mtbf_factor(self.n,
                                                                                                         self.k)

    @property
    def lam_eq_loss(self) -> float:
        return self.quantity * self.lam_unit_loss / _group_mtbf_factor(self.n, self.k)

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


def mission_profile(project: Project) -> list[tuple[str | None, float]]:
    """(system state, None for Base; share of the mission) from the project's ``state_shares``, normalised to
    sum to 1. Empty when no profile is set: then the whole mission is spent in the active state."""
    shares = project.settings.get("state_shares") or {}
    items = [(s, _share(shares.get(s))) for s in ["", *project.system_states]]
    total = sum(w for _s, w in items)
    return [(s or None, w / total) for s, w in items if w > 0] if total > 0 else []


def _share(value) -> float:
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def _probability(value, default: float) -> float:
    try:
        return min(max(float(value), 0.0), 1.0)
    except (TypeError, ValueError):
        return default


def standby_survival(lams: list[float], t: float, p: float = 1.0) -> float:
    """Cold standby in the order given, each switch-over to the next unit succeeding with probability ``p``:
    the system works at ``t`` if unit 1 is still running, or the first j units have failed, all j switch-overs
    worked and unit j+1 is still running. Sum over j of p^j * (S_{j+1}(t) - S_j(t)), S_j = P(T1+...+Tj > t)."""
    if p >= 1.0:
        return hypoexp_survival(lams, t)
    total, prev = 0.0, 0.0
    for j in range(len(lams)):
        s_next = hypoexp_survival(lams[: j + 1], t)
        total += p**j * (s_next - prev)
        prev = s_next
    return total


class ColdStandby:
    """R(t) of cold standby where a waiting spare can fail too: unit 1 runs (rate ``lams[0]``), spares wait at
    their dormant rates ``dorms``; when the running unit fails the first spare still alive is switched in, which
    works with probability ``p``. The states (running unit, spares still alive) only move one way, so every
    state's probability is a sum of exponentials, worked out once here (state by state, in that order); R(t) is
    then cheap to evaluate for the curve and the MTBF integral."""

    def __init__(self, lams: list[float], dorms: list[float], p: float = 1.0) -> None:
        n = len(lams)
        start = (0, frozenset(range(1, n)))
        coeffs: dict[tuple, list[tuple[float, float]]] = {}
        incoming: dict[tuple, list[tuple[tuple, float]]] = {}
        order = [start]  # states by how many spares are left: transitions only ever lose one
        seen = {start}
        for st in order:
            a, spares = st
            moves = [((a, spares - {j}), dorms[j]) for j in spares]  # a waiting spare fails
            if spares:  # the running unit fails: switch to the next spare still alive
                nxt = min(spares)
                moves.append(((nxt, spares - {nxt}), lams[a] * p))
            for to, w in moves:
                if w <= 0:
                    continue
                incoming.setdefault(to, []).append((st, w))
                if to not in seen:
                    seen.add(to)
                    order.append(to)
        order.sort(key=lambda st: -len(st[1]))
        exit_rate = {st: lams[st[0]] + sum(dorms[j] for j in st[1]) for st in order}
        for st in order:
            q = exit_rate[st]
            if st == start:
                coeffs[st] = [(q, 1.0)]
                continue
            terms: dict[float, float] = {}
            for prev, w in incoming.get(st, []):
                for r, c in coeffs[prev]:
                    if abs(q - r) <= 1e-12 * max(q, r, 1e-30):
                        r = r * (1 + 1e-7)  # equal rates: a tiny nudge keeps the closed form (as _nudge_ties)
                    k = w * c / (q - r)
                    terms[r] = terms.get(r, 0.0) + k
                    terms[q] = terms.get(q, 0.0) - k
            coeffs[st] = list(terms.items())
        self.terms = [t for st in order for t in coeffs.get(st, [])]

    def survival(self, t: float) -> float:
        return min(max(sum(c * math.exp(-r * t) for r, c in self.terms), 0.0), 1.0)


_COLD_CACHE: dict[tuple, ColdStandby] = {}


def _cold_standby(lams: list[float], dorms: list[float], p: float) -> ColdStandby:
    key = (tuple(lams), tuple(dorms), p)
    if key not in _COLD_CACHE:
        if len(_COLD_CACHE) > 256:
            _COLD_CACHE.clear()
        _COLD_CACHE[key] = ColdStandby(lams, dorms, p)
    return _COLD_CACHE[key]


def hot_standby_survival(rs: list[float], p: float = 1.0) -> float:
    """Hot (powered, ageing) spares switched in, in the order given, each switch-over working with probability
    ``p``: unit 1 survives, or it fails and the switch to unit 2 works and unit 2 survives, and so on. With p = 1
    this is active parallel (at least one survives)."""
    total, lost, gain = 0.0, 1.0, 1.0
    for r in rs:
        total += gain * lost * r
        lost *= 1.0 - r
        gain *= p
    return total


@dataclass
class SourceGroup:
    """Multiple sources feeding one rail/VIN (see ``Project.port_redundancy``). Only the members' loss-of-output
    failures are masked by the group; their propagating modes are series terms (see _assemble)."""
    mode: str  # hot_shared | hot_standby | cold_standby
    members: list[BlockReliability]  # standby: in the order they are switched in
    rail: str = ""
    switch_p: float = 1.0  # standby: probability that a switch-over to the next supply works

    def reliability_at(self, t: float) -> float:
        lams = [m.lam_eq_loss for m in self.members]
        if self.mode == "cold_standby":
            dorms = [m.lam_dormant_loss for m in self.members]
            if any(d > 0 for d in dorms[1:]):  # spares can fail while they wait
                return _cold_standby(lams, dorms, self.switch_p).survival(t)
            return standby_survival(lams, t, self.switch_p)
        rs = [math.exp(-lam * t) for lam in lams]
        if self.mode == "hot_standby":
            return hot_standby_survival(rs, self.switch_p)
        return 1.0 - math.prod(1.0 - r for r in rs)  # hot shared: active parallel, >= 1 survives

    def tail_rate(self) -> float:
        lams = [m.lam_eq_loss for m in self.members]
        return min(lams) if lams else 0.0

    def lam_eq_at(self, t: float) -> float:
        """Mission-equivalent constant rate, for the FIT/share summary only (R(t) above is exact)."""
        r = self.reliability_at(t)
        if r <= 0.0 or t <= 0.0:
            return float("inf")
        if r >= 1.0:
            return 0.0
        return -math.log(r) / t


def at_least_k(rs: list[float], k: int) -> float:
    """P(at least k of the independent items survive), item i surviving with probability rs[i]."""
    dist = [1.0]  # dist[j] = P(exactly j survive) among the items so far
    for r in rs:
        nxt = [0.0] * (len(dist) + 1)
        for j, p in enumerate(dist):
            nxt[j] += p * (1.0 - r)
            nxt[j + 1] += p * r
        dist = nxt
    return sum(dist[k:])


@dataclass
class BranchGroup:
    """Redundant parallel paths (``Project.redundancy_groups``): the group works while ``k`` of its branches
    work; a branch works while all its members do. Only loss-of-output failures are masked - propagating modes
    stay series terms (see _assemble). ``active``: every branch runs (and ages) the whole time; ``standby``:
    a spare branch is switched in when the running one fails (1 of n only; a larger k is treated as active)."""
    name: str
    mode: str  # active | standby
    k: int
    branches: list[list[BlockReliability]]
    switch_p: float = 1.0  # standby: probability that switching in the next branch works

    @property
    def members(self) -> list[BlockReliability]:
        return [m for br in self.branches for m in br]

    @staticmethod
    def _member_r(m: BlockReliability, t: float) -> float:
        return block_reliability_at(m, t) if m.redundant else math.exp(-m.lam_eq_loss * t)

    def branch_rate(self, br: list[BlockReliability]) -> float:
        return sum(m.lam_eq_loss for m in br)

    def reliability_at(self, t: float) -> float:
        if self.mode == "standby" and self.k == 1:
            lams = [self.branch_rate(br) for br in self.branches]
            if any(lam <= 0 for lam in lams):
                return 1.0  # a branch that never fails
            dorms = [sum(m.lam_dormant_loss for m in br) for br in self.branches]
            if any(d > 0 for d in dorms[1:]):  # a waiting branch can fail before it is switched in
                return _cold_standby(lams, dorms, self.switch_p).survival(t)
            return standby_survival(lams, t, self.switch_p)
        return at_least_k([math.prod(self._member_r(m, t) for m in br) for br in self.branches], self.k)

    def tail_rate(self) -> float:
        lams = [self.branch_rate(br) for br in self.branches if self.branch_rate(br) > 0]
        return min(lams) if lams else 0.0

    def lam_eq_at(self, t: float) -> float:
        """Mission-equivalent constant rate, for the FIT/share summary only (R(t) above is exact)."""
        r = self.reliability_at(t)
        if r <= 0.0 or t <= 0.0:
            return float("inf")
        if r >= 1.0:
            return 0.0
        return -math.log(r) / t

    def restricted(self, keep) -> "BranchGroup | None":
        """The group at one success level: only members ``keep`` accepts (a branch with none left never fails
        at that level). None if no member counts at all."""
        branches = [[m for m in br if keep(m)] for br in self.branches]
        if not any(branches):
            return None
        return BranchGroup(self.name, self.mode, self.k, branches, self.switch_p)


@dataclass
class ReliabilityResult:
    blocks: list[BlockReliability]
    lam_sys: float  # per hour (series-equivalent)
    mtbf: float | None
    mission_h: float
    r_mission: float | None
    notes: list[str] = field(default_factory=list)
    mission_unit: str = "h"  # display unit only; mission_h is always hours
    no_major: "ReliabilityResult | None" = None  # severity 1-3 (no major degradation); None if same as another
    full: "ReliabilityResult | None" = None  # every failure mode (nothing fails at all); None if same as headline
    _redundant: list[BlockReliability] = field(default_factory=list, repr=False)
    _groups: list = field(default_factory=list, repr=False)  # SourceGroup | BranchGroup
    _lam_series: float = 0.0

    @property
    def branch_groups(self) -> list[BranchGroup]:
        return [g for g in self._groups if isinstance(g, BranchGroup)]

    @property
    def fit(self) -> float:
        return self.lam_sys / FIT_TO_PER_HOUR

    @property
    def mission_label(self) -> str:
        return fmt_mission(self.mission_h, self.mission_unit)

    @property
    def fmeca(self) -> list[ModeResult]:
        """Every failure mode of every included block, worst first (severity, then criticality number)."""
        rows = [m for b in self.blocks if b.included for m in b.modes]
        return sorted(rows, key=lambda m: (m.level, -m.cn, -m.lam))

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
    r_unit = math.exp(-b.lam_unit_loss * t)  # redundancy masks loss-of-output failures only
    return k_of_n_reliability(r_unit, b.n, b.k) ** b.quantity


def _group_mtbf_factor(n: int, k: int) -> float:
    """MTBF of an identical k-of-n group in units of the single-unit MTBF."""
    return sum(1.0 / i for i in range(k, n + 1))


def _chain_text(stages: list[list[str]], limit: int = 6) -> str:
    """'LOAD_SW → NAND → FPGA', blocks lost at the same step joined by commas, at most ``limit`` names."""
    shown, parts = 0, []
    for st in stages:
        names = st[: max(limit - shown, 0)]
        if not names:
            break
        shown += len(names)
        parts.append(", ".join(names))
    more = sum(len(st) for st in stages) - shown
    return " → ".join(parts) + (f" + {more} more" if more else "")


class Dependencies:
    """What stops working when a block is lost: the blocks it powers or signals, then what those power or
    signal, and so on. A block is lost when a signal provider of it is, or when every supply of one of its
    inputs is (a rail with a redundant supply still running keeps it working)."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.drivers: dict[tuple[str, int], set[str]] = {}
        self.fed: dict[str, set[str]] = {}  # supplier -> blocks it feeds (power or signal)
        for c in project.connections:
            self.drivers.setdefault((c.dst, c.dst_port), set()).add(c.src)
            self.fed.setdefault(c.src, set()).add(c.dst)
        self.providers: dict[str, set[str]] = {}
        for l in getattr(project, "signal_links", []):
            self.providers.setdefault(l["dependent"], set()).add(l["provider"])
            self.fed.setdefault(l["provider"], set()).add(l["dependent"])
        self._cache: dict[str, list[list[str]]] = {}

    def chain(self, bid: str) -> list[list[str]]:
        """Ids of the blocks lost with ``bid``, step by step (each step sorted by name). A multi-rail load that
        loses only some of its rails is in it too (see ``rails``)."""
        if bid in self._cache:
            return self._cache[bid]
        lost, stages, frontier = {bid}, [], [bid]
        name = lambda x: self.project.blocks[x].name
        while frontier:
            step = []
            for d in sorted({d for x in frontier for d in self.fed.get(x, ())} - lost, key=name):
                ports = [srcs for (dst, _p), srcs in self.drivers.items() if dst == d]
                if self.providers.get(d, set()) & lost or any(srcs <= lost for srcs in ports):
                    step.append(d)
            lost.update(step)
            if step:
                stages.append(step)
            frontier = step
        self._cache[bid] = stages
        return stages

    def label(self, bid: str, d: str) -> str:
        """``d``'s name in ``bid``'s chain: with the rails it loses when it doesn't lose all of them."""
        b = self.project.blocks[d]
        lost = {bid} | {x for st in self.chain(bid) for x in st}
        if b.kind != "load" or len(b.ports) < 2 or self.providers.get(d, set()) & lost:
            return b.name
        gone = [str(b.ports[p].get("name", f"IN{p}")) for (dst, p), srcs in sorted(self.drivers.items())
                if dst == d and srcs <= lost]
        return b.name if len(gone) == len(b.ports) else f"{b.name} ({', '.join(gone)})"


def _single_input(b) -> bool:
    """Losing its (only) input means the block itself is lost: regulators, switches, single-rail loads."""
    return b.kind in ("regulator", "switch") or (b.kind == "load" and len(b.ports) == 1)


def parse_severity(value) -> int | None:
    """'2 Critical - loss of mission' -> 2; 'auto' (or anything unrecognised) -> None."""
    m = re.match(r"\s*([1-4])\b", str(value))
    return int(m.group(1)) if m else None


def criticality(project: Project) -> dict[str, tuple[int, str]]:
    """Block id -> (ECSS severity level 1-4 of losing it, reason). Always over the whole project: the
    consequence of a failure depends on what the block feeds, even when only a subset is being evaluated."""
    consumers: dict[str, list[str]] = {bid: [] for bid in project.blocks}
    for c in project.connections:
        if c.src in consumers and c.dst in project.blocks and c.dst not in consumers[c.src]:
            consumers[c.src].append(c.dst)
    # a signal link (clock, reference, enable...): the dependent loses its function with the provider
    needs = {(l["provider"], l["dependent"]) for l in getattr(project, "signal_links", [])}
    for prov, dep in needs:
        if prov in consumers and dep in project.blocks and dep not in consumers[prov]:
            consumers[prov].append(dep)
    out: dict[str, tuple[int, str]] = {}
    visiting: set[str] = set()

    def inherited(d: str) -> int:
        return max(level(d), 2)  # losing a level-1 block's supply is loss of it, not propagation

    def level(bid: str) -> int:
        if bid in out:
            return out[bid][0]
        if bid in visiting:  # wiring loop - be conservative
            return 2
        visiting.add(bid)
        b = project.blocks[bid]
        explicit = parse_severity(b.get("severity", "auto"))
        kids = consumers[bid]
        if explicit is None:  # auto: worst of what it feeds
            if not kids:
                res = (2, "")
            else:
                worst = min(kids, key=inherited)
                lv = inherited(worst)
                res = (lv, "" if lv == 2 else f"level {lv} from {project.blocks[worst].name}")
        else:
            takes_out = [d for d in kids if ((bid, d) in needs or _single_input(project.blocks[d]))
                         and inherited(d) < explicit]
            # one rail of a multi-rail load: the level set is kept (losing that rail may only degrade the load,
            # like an instrument channel), but say so - it may be an oversight
            partial = [d for d in kids if d not in takes_out and (bid, d) not in needs
                       and inherited(d) < explicit]
            if takes_out:
                worst = min(takes_out, key=inherited)
                lv = inherited(worst)
                res = (lv, f"set level {explicit}, but losing it takes out {project.blocks[worst].name} (level {lv})")
            elif partial:
                worst = min(partial, key=inherited)
                res = (explicit, f"level {explicit} kept: it powers one rail of {project.blocks[worst].name} "
                                 f"(level {inherited(worst)}) - check that losing that rail only degrades it")
            else:
                res = (explicit, "")
        visiting.discard(bid)
        out[bid] = res
        return res[0]

    for bid in project.blocks:
        level(bid)
    return out


def _nets(project: Project) -> dict[tuple, int]:
    """Port -> net id. A net is every supplier output and consumer input wired together (one electrical rail),
    keyed ('o', block, port) / ('i', block, port)."""
    parent: dict[tuple, tuple] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for c in project.connections:
        a, b = find(("o", c.src, c.src_port)), find(("i", c.dst, c.dst_port))
        if a != b:
            parent[a] = b
    roots: dict[tuple, int] = {}
    return {k: roots.setdefault(find(k), len(roots)) for k in list(parent)}


def mode_effect(project: Project, bid: str, effect: str, crit: dict[str, tuple[int, str]],
                nets: dict[tuple, int] | None = None) -> tuple[int | None, list[str]]:
    """What a failure mode of block ``bid`` takes out beyond the block itself: (worst severity level of the
    blocks lost, their names), or (None, []) when nothing else is affected."""
    if effect not in PROPAGATING:
        return None, []
    nets = _nets(project) if nets is None else nets
    members: dict[int, list[tuple]] = {}
    for key, n in nets.items():
        members.setdefault(n, []).append(key)
    level = lambda x: crit.get(x, (2, ""))[0]
    hit: dict[str, int] = {}

    def lose(blk: str) -> None:
        hit[blk] = min(hit.get(blk, 4), max(level(blk), 2))  # losing a level-1 block isn't propagation by us

    if effect == OVERVOLTAGE:  # damages every consumer downstream, passed on through switches
        todo = [n for (d, blk, _p), n in nets.items() if d == "o" and blk == bid]
        seen = set(todo)
        while todo:
            for d, blk, _p in members[todo.pop()]:
                if d != "i" or blk == bid:
                    continue
                lose(blk)
                if project.blocks[blk].kind == "switch":
                    for (d2, blk2, _p2), n2 in nets.items():
                        if d2 == "o" and blk2 == blk and n2 not in seen:
                            seen.add(n2)
                            todo.append(n2)
    else:  # a short: collapses the net, and climbs through suppliers that don't contain it
        side = "i" if effect == SHORT_IN else "o"
        todo = [n for (d, blk, _p), n in nets.items() if d == side and blk == bid]
        seen = set(todo)
        while todo:
            for d, blk, _p in members[todo.pop()]:
                if blk == bid:
                    continue
                other = project.blocks[blk]
                if d == "o":  # a supplier whose output is pulled down: losing that output
                    lose(blk)
                    if other.kind != "source" and not bool(other.get("contains_faults")):
                        for (d2, blk2, _p2), n2 in nets.items():  # the short passes through to its input
                            if d2 == "i" and blk2 == blk and n2 not in seen:
                                seen.add(n2)
                                todo.append(n2)
                elif _single_input(other):  # a consumer that loses its only input is lost
                    lose(blk)
                # a multi-rail load losing one rail: that rail's consequence is its supplier's level, counted above
    if not hit:
        return None, []
    return min(hit.values()), sorted(project.blocks[x].name for x in hit)


WORKSHEET_KEYS = ("cause", "local_effect", "provisions", "remarks")


def block_modes(b) -> list[dict]:
    """The block's failure modes as entered, made consistent: unknown effects become loss of output, shares
    are clamped to 0..1, and any share left below 100 % is an implied "loss of output" mode."""
    out = []
    for m in b.get("failure_modes") or []:
        if not isinstance(m, dict):
            continue
        share = min(max(float(m.get("share", 0.0) or 0.0), 0.0), 1.0)
        if share <= 0:
            continue
        effect = m.get("effect") if m.get("effect") in FAILURE_EFFECTS else LOSS
        out.append({"mode": str(m.get("mode", "")).strip() or effect, "share": share, "effect": effect,
                    "severity": m.get("severity", "4"), "detection": str(m.get("detection", "")),
                    **{k: str(m.get(k, "") or "") for k in WORKSHEET_KEYS}})
    total = sum(m["share"] for m in out)
    if total > 1.0 + 1e-9:
        for m in out:
            m["share"] /= total
    elif total < 1.0 - 1e-9:
        out.append({"mode": "Loss of function" if not out else "Other / unspecified (loss of output)",
                    "share": 1.0 - total, "effect": LOSS, "severity": "", "detection": "",
                    **{k: "" for k in WORKSHEET_KEYS}})
    return out


def _assemble(rows: list[BlockReliability], groups: list, mission: float, unit: str,
              notes: list[str], max_level: int) -> ReliabilityResult:
    """System figure for one success level: every failure mode with severity <= ``max_level``. Loss-of-output
    modes of redundant blocks / source-group members go through the redundancy math; every other counted mode
    is a series term."""
    counts_loss = lambda r: r.severity <= max_level and r.lam_unit_loss > 0
    groups = [g.restricted(counts_loss) if isinstance(g, BranchGroup) else g for g in groups]
    groups = [g for g in groups if g is not None and any(counts_loss(m) for m in g.members)]
    grouped = {id(m) for g in groups for m in g.members}
    red_rows = [r for r in rows if r.included and r.redundant and id(r) not in grouped and counts_loss(r)]
    # (a k-of-n block inside a branch is part of that branch's R(t), so it is in ``grouped`` above)
    masked = {id(r) for r in red_rows} | grouped  # their loss-of-output modes are handled by redundancy

    series: dict[int, float] = {}
    for r in rows:
        if not r.included:
            continue
        lam = sum(m.lam for m in r.modes if m.level <= max_level and not (m.effect == LOSS and id(r) in masked))
        if lam > 0:
            series[id(r)] = lam
    lam_series = sum(series.values())
    group_lam = {id(g): g.lam_eq_at(mission) for g in groups}
    lam_total = lam_series + sum(r.lam_eq_loss for r in red_rows) + sum(group_lam.values())

    res = ReliabilityResult(rows, lam_total, None, mission, None, notes, unit, None, None, red_rows, groups,
                            lam_series)
    for r in rows:
        r.share = 0.0
    if not (series or red_rows or groups):
        return res
    if lam_total > 0:
        for r in rows:
            r.share = series.get(id(r), 0.0) / lam_total
        for r in red_rows:
            r.share += r.lam_eq_loss / lam_total
        for g in groups:
            wsum = sum(m.lam_eq_loss for m in g.members) or 1.0
            for m in g.members:
                m.share += (group_lam[id(g)] * (m.lam_eq_loss / wsum)) / lam_total

    if not red_rows and not groups:
        res.mtbf = 1.0 / lam_series
    else:
        # tail decay rate of a k-of-n group is k*lambda, of a source group its slowest member; integrate
        # far enough out to capture effectively all of the remaining probability mass
        tail = (lam_series + sum(r.quantity * r.k * r.lam_unit_loss for r in red_rows)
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


def compute(project: Project, analysis: AnalysisResult | None = None,
            block_ids: set[str] | None = None) -> ReliabilityResult:
    """Reliability for the whole project, or (with ``block_ids``) just a selected subset of blocks -
    e.g. for an on-canvas selection. A source group only forms when ALL of its member blocks are in
    scope; a partly-selected group's included members fall back to plain series treatment."""
    st = project.settings
    mission = float(st.get("mission_h", 8760.0))
    derate = bool(st.get("thermal_derating", True))
    # standby switch-over success: the project's figure, or a redundancy group's own
    switch_p = _probability(st.get("switch_p"), 1.0)
    ambient = float(st.get("ambient_c", 25.0))

    rows: list[BlockReliability] = []
    notes: list[str] = []
    # mission profile: the design analysed in each system state it spends time in (temperatures, what is off)
    profile = mission_profile(project)
    phases = []  # (share, analysis, the project seen in that state)
    for state, share in profile:
        view = copy.copy(project)
        view.settings = {**project.settings, "active_system_state": state}
        phases.append((share, analyze(view), view))
    dormant = _probability(st.get("dormant_ratio"), 0.1)
    if profile:
        notes.append("Mission profile: " + ", ".join(f"{s or 'Base'} {w:.0%}" for s, w in profile)
                     + f"; off = dormant at {dormant:.0%} of the reference rate")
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
        on_share = 1.0
        if phases:  # time-weighted over the profile: operating at each state's Tj, or dormant while off
            af, on_share = 0.0, 0.0
            for share, a_s, view in phases:
                if view.block_state(bid) == "off":
                    af += share * dormant
                    continue
                t_s = a_s.blocks[bid].tj if bid in a_s.blocks and a_s.blocks[bid].tj is not None else ambient
                af += share * (arrhenius_af(float(b.get("ea")), float(b.get("t_ref")), t_s) if derate else 1.0)
                on_share += share

        row.included = True
        row.tj, row.lam_ref, row.af = tj, lam_ref, af
        row.lam_unit = lam_ref * af
        row.n, row.k = n, k
        row.quantity = int(b.get("quantity", 1))
        row.lam_eq = row.quantity * row.lam_unit / _group_mtbf_factor(n, k)
        row.duty = on_share
        row.dormant_ratio = dormant
        if row.redundant:
            row.note = f"{k}-of-{n} redundant"
        if on_share < 1.0:
            tag = f"on {on_share:.0%} of the mission, dormant otherwise"
            row.note = f"{row.note}; {tag}" if row.note else tag

    # -- source redundancy groups: 2+ connections into one rail/VIN with a non-"single" mode. Supplies that back
    # each other up are one redundant set however many inputs they feed (two bucks feeding a PMIC and an LDO
    # fail the system only when both are lost), so inputs fed by the same supplies share one group.
    by_id = {r.block_id: r for r in rows}
    groups: list = []  # SourceGroup, then BranchGroup
    branch_of = {b: (g["id"], i) for g in getattr(project, "redundancy_groups", [])
                 for i, br in enumerate(g["branches"]) for b in br}
    sets: dict[frozenset, dict] = {}  # driver block ids -> {modes, inputs}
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
        drivers = frozenset(cc.src for cc in conns)
        placed = [branch_of.get(d) for d in drivers]
        if all(placed) and len({g for g, _ in placed}) == 1 and len({i for _, i in placed}) == len(placed):
            continue  # each supply is in its own branch of one redundancy group: that group covers them
        entry = sets.setdefault(drivers, {"modes": [], "inputs": [], "rank": {}})
        for cc in conns:  # standby: switched in by priority (lowest first), as the power analysis does
            entry["rank"][cc.src] = min(entry["rank"].get(cc.src, cc.priority), cc.priority)
        entry["modes"].append(mode)
        entry["inputs"].append(project.blocks[c.dst].name)
    for drivers, entry in sets.items():
        members = [by_id[d] for d in sorted(drivers, key=lambda d: (entry["rank"][d], by_id[d].name))
                   if by_id[d].included]
        if len(members) < 2:
            continue  # not enough parts with reliability data to form a real group
        modes = set(entry["modes"])
        # one set of supplies runs one way: if its inputs disagree, take hot (both running) - the cautious case
        mode = next(iter(modes)) if len(modes) == 1 else "hot_shared" if "hot_shared" in modes else "hot_standby"
        rail = ", ".join(entry["inputs"])
        if len(modes) > 1:
            notes.append(f"{' / '.join(m.name for m in members)}: the inputs they feed ({rail}) set different "
                         f"redundancy modes - computed as {mode.replace('_', ' ')}")
        groups.append(SourceGroup(mode, members, rail, switch_p))
        for m in members:
            m.in_group = True
            m.note = f"{mode.replace('_', ' ')} source for {rail}"
    shared = [m.name for m in {id(m): m for g in groups for m in g.members}.values()
              if sum(any(x is m for x in g.members) for g in groups) > 1]
    if shared:
        notes.append(f"{', '.join(sorted(shared))}: in more than one supply redundancy set (different partners on "
                     "different inputs) - each set is counted on its own, an approximation")

    # -- redundancy groups of parallel branches: only when every member block is in scope
    for g in getattr(project, "redundancy_groups", []):
        ids = [b for br in g["branches"] for b in br]
        inside = set(ids)
        feeds = [any(c.src in br and c.dst not in inside for c in project.connections) for br in g["branches"]]
        if any(feeds):
            for i, br in enumerate(g["branches"], 1):
                # a branch ending in a supply that powers nothing can't take over (a branch ending in its own
                # load, like a second motor drive, needs no wire out)
                if not feeds[i - 1] and all(project.blocks[b].kind != "load" for b in br if b in project.blocks):
                    names = ", ".join(project.blocks[b].name for b in br if b in project.blocks)
                    notes.append(f"{g['name']}: branch {i} ({names}) powers nothing outside the group while the "
                                 "others do, so it can't take over - wire it in parallel (Wire in parallel)")
        if any(b not in by_id for b in ids):
            if any(b in by_id for b in ids):
                notes.append(f"{g['name']}: only part of the redundancy group is in scope - its blocks count in series")
            continue
        branches = []
        for br in g["branches"]:
            members = [by_id[b] for b in br if by_id[b].included and not by_id[b].in_group]
            skipped = [by_id[b].name for b in br if by_id[b].in_group]
            if skipped:
                notes.append(f"{g['name']}: {', '.join(skipped)} already in a supply redundancy group - left out")
            branches.append(members)
        if sum(1 for br in branches if br) < 1:
            continue
        mode, k = g["mode"], int(g["k"])
        if mode == "standby" and k > 1:
            notes.append(f"{g['name']}: standby with {k} of {len(branches)} required is computed as active")
            mode = "active"
        bg = BranchGroup(g["name"], mode, k, branches, _probability(g.get("switch_p"), switch_p))
        groups.append(bg)
        for i, br in enumerate(branches, 1):
            for m in br:
                m.in_branch = g["name"]
                tag = f"branch {i} of {g['name']} ({k}-of-{len(branches)} {mode})"
                m.note = f"{m.note}; {tag}" if m.note else tag

    # -- severity of losing each block, then its failure modes (FMEA) and their end effects
    crit = criticality(project)
    nets = _nets(project)
    deps = Dependencies(project)  # what is lost, step by step, when a block's output is
    for r in rows:
        r.takes_out = [[deps.label(r.block_id, x) for x in st] for st in deps.chain(r.block_id)]
        r.severity, why = crit.get(r.block_id, (2, ""))
        if r.included and why:
            r.note = f"{r.note}; {why}" if r.note else why
        if not r.included:
            continue
        b = project.blocks[r.block_id]
        whole = r.quantity * r.n * r.lam_unit  # every installed unit can fail in any mode
        r.alpha_loss = 0.0
        for m in block_modes(b):
            stages: list[list[str]] = []
            if m["effect"] == LOSS:  # everything it powers or signals goes too, as far as no redundancy steps in
                stages = r.takes_out
                level, hits = r.severity, [x for st in stages for x in st]
                r.alpha_loss += m["share"]
            elif m["effect"] == DEGRADED:
                level, hits = parse_severity(m["severity"]) or 4, []
            else:
                hit_level, hits = mode_effect(project, r.block_id, m["effect"], crit, nets)
                level = min(r.severity, hit_level) if hit_level is not None else r.severity
            single = not (m["effect"] == LOSS and not r.single_point)
            mr = ModeResult(r.block_id, r.name, m["mode"], m["share"], m["effect"], level, whole * m["share"],
                            hits, m["detection"], single, stages=stages,
                            function=str(b.get("function", "") or ""), **{k: m[k] for k in WORKSHEET_KEYS})
            mr.probability = 1.0 - math.exp(-mr.lam * mission)
            mr.pn, mr.pn_name = probability_number(mr.probability)
            r.modes.append(mr)
            if mr.propagates:
                shown = ", ".join(hits[:3]) + (" ..." if len(hits) > 3 else "")
                why = f"{m['mode']} ({m['share'] * 100:g}%): takes out {shown} (level {level})"
                r.note = f"{r.note}; {why}" if r.note else why
    unit = str(st.get("mission_unit", "h"))

    # the wider success levels first, so the headline (loss of mission) pass leaves its shares on the rows
    wider = any(m.level >= 3 for r in rows for m in r.modes)
    full = _assemble(rows, groups, mission, unit, notes, 4) if wider else None
    no_major = _assemble(rows, groups, mission, unit, notes, 3) if wider else None
    res = _assemble(rows, groups, mission, unit, notes, 2)
    same = lambda x, y: (x is not None and y is not None and math.isclose(x.lam_sys, y.lam_sys, rel_tol=1e-12)
                         and x._redundant == y._redundant and len(x._groups) == len(y._groups))
    if same(no_major, res) or same(no_major, full):
        no_major = None  # identical to a level that's already reported
    if same(full, res):
        full = None
    res.no_major, res.full = no_major, full
    if not (res._lam_series or res._redundant or res._groups):
        notes.append("no loss-of-mission (severity 1-2) failure modes with reliability data" if full is not None
                     else "no components with reliability data")
    return res
