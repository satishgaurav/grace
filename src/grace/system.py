"""The whole spacecraft: its product tree, discipline by discipline, and the development models it goes
through (BBM, EM, STM, QM, PFM, FM ...).

A project's ``system`` holds

items         the product tree - system > subsystem > assembly > part - one dict per item (see ITEM_FIELDS)
              with ``id``, ``parent`` (None at the top), ``x``/``y`` (where it sits on its parent's diagram)
              and ``board``: its own power tree (BOARD_KEYS), so an electronics unit takes its failure rate and
              power from what is drawn on it
board_item    the item whose board the project shows at its top level (``blocks``, ``connections`` ...: what
              the Board editor and the board analyses work on); its own ``board`` is then empty. None: the
              project's board belongs to no item and the product tree's boards are all in their items
root_board    the project's own board while an item's board is shown instead
interfaces    lines between items: power, data, mechanical, thermal (see INTERFACE_FIELDS), each between two
              items ``a`` and ``b`` anywhere in the tree; a diagram shows it between the children that hold them
models        the development models and their revisions, oldest first. The project shows the active one;
              every other model keeps a frozen copy of what it was (``snapshot``: the product tree with its
              boards and interfaces, and the board shown, see snapshot())
active_model  the id of the model shown, or None before the first one

Roll-ups (``compute``), per item and for the whole spacecraft:

mass          unit mass x quantity, children included; "with margin" adds the maturity margin of each item
              (off-the-shelf 5 %, modified 10 %, new 20 %), and the system margin is added on top at the end
power         orbit-average: power while operating x operating share x the units powered (a cold spare is off);
              an item with a board and no power of its own takes what its board draws from its sources
reliability   R(t) of each item: its own part (failure rate or one-shot success), its children in series and
              its board (loss of mission, as the Board's reliability), then k-of-n over its quantity (hot: binomial; cold: standby, as for
              a constant failure rate, switching assumed perfect)
temperature   each item's predicted range (or its nearest parent's) against its operating limits, with the
              project's thermal margin
interfaces    a power line carries what the item it feeds uses (unless given); its voltage is checked against
              the supply on that item's board, and anything that uses power should have a line into it

The disciplines meet here. Each models its items its own way - electrical on an item's ``board``, thermal in an
item's ``thermal`` network (thermal.py), more to come - and they hand each other what they need, through the
mission (mission.py: orbit, thermal cases, modes):

  electrical -> modes      the power each item draws while on (entered, or what its board draws)
  modes      -> thermal    the heat each item dissipates in the hot case's mode and the cold case's
  thermal    -> system     each item's predicted temperatures (over any entered by hand) and the heater power
  thermal    -> electrical a board's failure rates at its item's hot-case temperature
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from . import reliability as rel
from . import thermal
from .analysis import AnalysisResult, analyze
from .mission import ModeResult, mission_of, modes_of, orbit
from .model import FieldSpec, Project

LEVELS = ("system", "subsystem", "assembly", "part")
DISCIPLINES = ("electronics", "mechanical", "optics", "thermal", "propulsion", "harness", "software", "other")
# mass margin by design maturity (ESA margin philosophy: off-the-shelf 5 %, modified 10 %, new design 20 %)
MATURITY_MARGIN = {"off-the-shelf": 0.05, "modified": 0.10, "new": 0.20}
REL_MODELS = ("none", "failure rate", "one-shot")
ITEM_STATUS = ("planned", "in design", "ordered", "manufactured", "tested", "integrated")
# ECSS-E-HB-10-02 model philosophy
MODEL_LEVELS = ("BBM", "EM", "STM", "EQM", "QM", "PFM", "FM", "FS")
MODEL_NAMES = {"BBM": "Breadboard model", "EM": "Engineering model", "STM": "Structural-thermal model",
               "EQM": "Engineering qualification model", "QM": "Qualification model", "PFM": "Protoflight model",
               "FM": "Flight model", "FS": "Flight spare"}
MODEL_STATUS = ("planned", "in build", "in test", "complete", "retired")
# a board: what the Board editor works on (the project's top level holds the one shown)
BOARD_KEYS = ("system_states", "blocks", "connections", "redundancy_groups", "signal_links")
# what a model keeps besides the boards; settings (mission, ambient ...) belong to the project, not a model
SNAPSHOT_KEYS = BOARD_KEYS
SYSTEM_SNAPSHOT_KEYS = ("items", "board_item", "root_board", "interfaces")
# the disciplines' own models on an item, by the key that holds them (the electrical board may sit at the
# project's top level instead, see board_item)
DISCIPLINE_VIEWS = {"board": "electrical", "thermal": "thermal"}
INTERFACE_TYPES = ("power", "data", "mechanical", "thermal")

KG = (("g", 1e-3), ("kg", 1.0))

ITEM_FIELDS: dict[str, list[FieldSpec]] = {
    "Item": [
        FieldSpec("name", "Name", "str", "New item"),
        FieldSpec("level", "Level", "choice", "assembly", choices=LEVELS),
        FieldSpec("discipline", "Discipline", "choice", "mechanical", choices=DISCIPLINES),
        FieldSpec("qty", "Quantity", "int", 1, "", 1.0, 1, 10000, 0,
                  tip="Identical units installed. Mass, power and failure rate count each one."),
        FieldSpec("part_no", "Part / drawing number", "str", ""),
        FieldSpec("manufacturer", "Manufacturer", "str", ""),
        FieldSpec("material", "Material", "str", "",
                  tip="e.g. Al 6061-T6, Ti-6Al-4V, Invar 36, CFRP, Zerodur, A286 (fasteners)."),
        FieldSpec("status", "Status", "choice", "planned", choices=ITEM_STATUS,
                  tip="Where this item is in the model now shown."),
        FieldSpec("notes", "Notes", "str", ""),
    ],
    "Mass": [
        FieldSpec("mass", "Unit mass", "float", 0.0, "kg", 1.0, 0, 1e6, 3, units=KG,
                  tip="One unit, without its children (they add their own)."),
        FieldSpec("maturity", "Maturity", "choice", "new", choices=tuple(MATURITY_MARGIN),
                  labels=("off-the-shelf (+5 %)", "modified (+10 %)", "new design (+20 %)"),
                  tip="Sets the mass margin: off-the-shelf 5 %, modified 10 %, new 20 % (ESA margin philosophy)."),
        FieldSpec("mass_alloc", "Allocation (0 = none)", "float", 0.0, "kg", 1.0, 0, 1e6, 3, units=KG,
                  tip="The mass this item may have, all units and children with their margins."),
    ],
    "Power": [
        FieldSpec("power", "Power while operating", "float", 0.0, "W", 1.0, 0, 1e6, 3,
                  tip="One unit. Left at 0 on an item linked to power-tree blocks, it takes their input power."),
        FieldSpec("duty", "Operating share of mission", "float", 1.0, "%", 0.01, 0, 1, 1,
                  tip="Averages the power and scales the failure rate (none while off). Once the mission has "
                      "modes, the modes it is on in set this instead."),
    ],
    "Temperature": [
        FieldSpec("t_op_min", "Operating min", "float", 0.0, "degC", 1.0, -273, 2000, 1,
                  tip="Operating (qualification) limits. Min = max: no limits given."),
        FieldSpec("t_op_max", "Operating max", "float", 0.0, "degC", 1.0, -273, 2000, 1),
        FieldSpec("t_pred_min", "Predicted min", "float", 0.0, "degC", 1.0, -273, 2000, 1,
                  tip="Entered by hand, for this item and everything inside it that has none of its own; a "
                      "thermal network node standing for the item overrides it. Min = max: take the parent's."),
        FieldSpec("t_pred_max", "Predicted max", "float", 0.0, "degC", 1.0, -273, 2000, 1),
    ],
    "Reliability": [
        FieldSpec("rel_model", "Reliability data", "choice", "none", choices=REL_MODELS,
                  tip="Failure rate: a constant rate (MTBF or FIT, e.g. a bearing, a heater). One-shot: a chance of "
                      "success for an event (a hold-down release, a deployment). Its children and linked blocks "
                      "count either way."),
        FieldSpec("rel_unit", "Given as", "choice", "FIT", choices=("MTBF (h)", "MTBF (Mh)", "FIT")),
        FieldSpec("rel_value", "MTBF / FIT", "float", 0.0, "", 1.0, 0, 1e13, 3),
        FieldSpec("p_success", "Chance of success", "float", 0.999, "", 1.0, 0, 1, 6,
                  tip="One-shot items: each unit's chance of working when called on."),
        FieldSpec("k_required", "Units required (0 = all)", "int", 0, "", 1.0, 0, 10000, 0,
                  tip="k of the quantity installed must work, e.g. 3 of 4 reaction wheels."),
        FieldSpec("redundancy", "Spares are", "choice", "hot", choices=("hot", "cold"),
                  tip="Hot: all units run. Cold: spares stay off until needed (no power, no wear)."),
        FieldSpec("rel_source", "Data source", "str", "",
                  tip="e.g. NPRD-2016, ECSS-Q-HB-30-08, supplier test data."),
    ],
}

INTERFACE_FIELDS = [
    FieldSpec("type", "Type", "choice", "power", choices=INTERFACE_TYPES),
    FieldSpec("label", "Name", "str", "", tip="e.g. 28 V bus, SpaceWire, bolted interface, radiator strap."),
    FieldSpec("v", "Voltage", "float", 0.0, "V", 1.0, -1000, 1000, 3,
              tip="Power lines: checked against the supply drawn on the board of the item it feeds."),
    FieldSpec("p", "Power (0 = what it feeds uses)", "float", 0.0, "W", 1.0, 0, 1e6, 3),
    FieldSpec("standard", "Standard", "str", "", tip="Data lines: SpaceWire, CAN, LVDS, X-band ..."),
    FieldSpec("rate", "Data rate", "float", 0.0, "Mbit/s", 1e6, 0, 1e13, 3,
              units=(("kbit/s", 1e3), ("Mbit/s", 1e6), ("Gbit/s", 1e9))),
    FieldSpec("fasteners", "Fasteners", "int", 0, "", 1.0, 0, 100000, 0, tip="Mechanical: how many."),
    FieldSpec("fastener", "Fastener", "str", "", tip="e.g. M5 A286, 5.5 Nm."),
    FieldSpec("g", "Conductance", "float", 0.0, "W/K", 1.0, 0, 1e6, 3, tip="Thermal: conductive coupling."),
    FieldSpec("notes", "Notes", "str", ""),
]
# the fields each type of line uses
INTERFACE_TYPE_FIELDS = {"power": ("v", "p"), "data": ("standard", "rate"), "mechanical": ("fasteners", "fastener"),
                         "thermal": ("g",)}

MODEL_FIELDS = [
    FieldSpec("level", "Model", "choice", "EM", choices=MODEL_LEVELS),
    FieldSpec("rev", "Revision", "str", "A"),
    FieldSpec("status", "Status", "choice", "planned", choices=MODEL_STATUS),
    FieldSpec("date", "Date", "str", "", tip="e.g. the build or test date, 2027-03."),
    FieldSpec("notes", "What changed", "str", ""),
]

ITEM_DEFAULTS = {f.key: f.default for fs in ITEM_FIELDS.values() for f in fs}
ITEM_LABELS = {f.key: f.label for fs in ITEM_FIELDS.values() for f in fs}


def _num(item: dict, key: str) -> float:
    try:
        return float(item.get(key, ITEM_DEFAULTS.get(key, 0.0)) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _get(item: dict, key: str):
    return item.get(key, ITEM_DEFAULTS.get(key))


def model_label(m: dict) -> str:
    rev = str(m.get("rev", "")).strip()
    return f"{m.get('level', '?')}{' rev ' + rev if rev else ''}"


# ----------------------------------------------------------------------------------------------------------
# models
# ----------------------------------------------------------------------------------------------------------
def snapshot(d: dict) -> dict:
    """What a model keeps of a project dict: the board shown, the product tree with its boards, the interfaces."""
    sysd = d.get("system") or {}
    return copy.deepcopy({**{k: d.get(k, []) for k in SNAPSHOT_KEYS},
                          **{k: sysd.get(k) for k in SYSTEM_SNAPSHOT_KEYS}, "items": sysd.get("items", [])})


def model_view(d: dict, model_id: str | None) -> dict:
    """The project dict as it was (or is) in one model."""
    sysd = d.get("system") or {}
    if model_id is None or model_id == sysd.get("active_model"):
        return d
    m = next((m for m in sysd.get("models", []) if m.get("id") == model_id), None)
    if m is None:
        raise KeyError(model_id)
    snap = m.get("snapshot") or {}
    out = {**d, **{k: copy.deepcopy(snap.get(k, [])) for k in SNAPSHOT_KEYS}}
    out["system"] = {**sysd, **{k: copy.deepcopy(snap.get(k)) for k in SYSTEM_SNAPSHOT_KEYS},
                     "items": copy.deepcopy(snap.get("items", []))}
    return out


def board_dicts(d: dict) -> dict[str | None, dict]:
    """Every board of a project dict by the item it belongs to (None: the project's own)."""
    sysd = d.get("system") or {}
    shown = sysd.get("board_item")
    top = {k: d.get(k, []) for k in BOARD_KEYS}
    out: dict[str | None, dict] = {shown: top}
    if shown is not None and sysd.get("root_board"):
        out[None] = sysd["root_board"]
    for i in sysd.get("items", []):
        if isinstance(i, dict) and i.get("id") != shown and isinstance(i.get("board"), dict):
            out[i["id"]] = i["board"]
    return out


# ----------------------------------------------------------------------------------------------------------
# roll-ups
# ----------------------------------------------------------------------------------------------------------
@dataclass
class ItemResult:
    id: str
    name: str
    level: str
    discipline: str
    depth: int
    qty: int
    mass: float = 0.0  # kg, all units and children, no margin
    mass_margin: float = 0.0  # kg, with each item's maturity margin
    power: float = 0.0  # W, orbit average, all units and children
    r_mission: float = 1.0
    unrel: float = 0.0  # 1 - R(mission)
    has_rel: bool = False  # some reliability data below or on it
    rel_missing: bool = False  # a leaf with no reliability data
    t_env: list[float] | None = None  # predicted range it sees
    t_margin: float | None = None  # smallest distance to its operating limits
    n_parts: int = 0  # leaf units, quantities multiplied
    n_blocks: int = 0  # blocks on its own board
    power_in: float = 0.0  # W over power lines into it
    power_out: float = 0.0  # W over power lines out of it
    share: float = 1.0  # operating share of the mission (from the modes, or its own)
    t_source: str | None = None  # where t_env comes from: thermal | entered | parent
    t_board: float | None = None  # degC its board's failure rates are taken at (None: the project's ambient)


@dataclass
class SystemIssue:
    item_id: str | None
    severity: str  # error | warn | info
    message: str


@dataclass
class InterfaceResult:
    id: str
    a: str
    b: str
    type: str
    label: str
    power: float = 0.0  # power lines: given, or what the item fed uses
    rate: float = 0.0  # data lines, bit/s


@dataclass
class SystemResult:
    items: list[ItemResult]
    mission_h: float
    mass: float = 0.0
    mass_margin: float = 0.0
    system_margin: float = 0.2
    mass_total: float = 0.0  # with item margins and the system margin
    power: float = 0.0
    r_mission: float = 1.0
    curve: list[list[float]] = field(default_factory=list)
    issues: list[SystemIssue] = field(default_factory=list)
    by_discipline: dict[str, dict] = field(default_factory=dict)
    interfaces: list[InterfaceResult] = field(default_factory=list)
    mission: dict = field(default_factory=dict)  # orbit and cases (mission.MissionResult)
    modes: list[ModeResult] = field(default_factory=list)
    thermal: list[thermal.ThermalResult] = field(default_factory=list)
    heater_power: dict[str, float] = field(default_factory=dict)  # W by case, all networks


def _combine(r_unit: float, qty: int, k: int, cold: bool) -> float:
    """k of qty identical units, each surviving with r_unit."""
    if k >= qty:
        return r_unit ** qty
    if not cold:
        return rel.k_of_n_reliability(r_unit, qty, k)
    # cold standby with a constant rate: k run, failures arrive as a Poisson stream of k*lam*t, and the
    # system lasts while no more than qty-k have arrived (r_unit carries lam*t = -ln r_unit)
    r_k = r_unit ** k
    if r_k <= 0.0:
        return 0.0
    x = -math.log(r_k)
    return min(1.0, r_k * sum(x ** i / math.factorial(i) for i in range(qty - k + 1)))


def compute(project: Project, analysis: AnalysisResult | None = None) -> SystemResult | None:
    """The spacecraft roll-ups; None when the project has no product tree."""
    items = [i for i in project.system.get("items", []) if isinstance(i, dict) and i.get("id")]
    if not items:
        return None
    st = project.settings
    mission = float(st.get("mission_h", 8760.0))
    t_margin_req = float(st.get("thermal_margin_c", 10.0))
    sys_margin = float(st.get("system_mass_margin", 0.20))
    analysis = analysis or analyze(project)

    by_id = {i["id"]: i for i in items}
    kids: dict[str | None, list[dict]] = {}
    for i in items:
        parent = i.get("parent") if i.get("parent") in by_id else None
        kids.setdefault(parent, []).append(i)
    issues: list[SystemIssue] = []

    def qk(i: dict) -> tuple[int, int, bool]:
        qty = max(1, int(_num(i, "qty")))
        k = int(_num(i, "k_required"))
        return qty, (qty if k <= 0 or k > qty else k), _get(i, "redundancy") == "cold"

    def powered(i: dict) -> int:  # units running (a cold spare is off)
        qty, k, cold = qk(i)
        return k if cold else qty

    # -- electrical: each board and the power it draws from its sources (at the project's ambient) -----------
    shown = project.system.get("board_item")
    boards: dict[str, tuple[Project, AnalysisResult]] = {}
    for i in items:
        if i["id"] == shown:
            bp, ba = project, analysis
        elif isinstance(i.get("board"), dict) and i["board"].get("blocks"):
            bp = Project.from_dict({**i["board"], "settings": project.settings})
            ba = analyze(bp)
        else:
            continue
        if bp.blocks:
            boards[i["id"]] = (bp, ba)
    unit_power = {i["id"]: _num(i, "power") or (boards[i["id"]][1].summary.p_source if i["id"] in boards else 0.0)
                  for i in items}

    # -- modes: what is on when, so each item's operating share and each mode's power -------------------------
    msn = mission_of(project.system)
    orb = orbit(msn)
    modes = modes_of(project.system)
    total_share = sum(max(_num(m, "share"), 0.0) for m in modes)
    on = {m["id"]: set(m.get("on") or []) for m in modes}
    users = [i for i in items if unit_power[i["id"]] > 0]
    mult: dict[str, int] = {}  # units of an item in the whole spacecraft (its parents' quantities)

    def units(i: dict) -> int:
        if i["id"] not in mult:
            p = by_id.get(i.get("parent"))
            mult[i["id"]] = (max(1, int(_num(p, "qty"))) * units(p)) if p else 1
        return mult[i["id"]]

    if modes:
        norm = total_share if total_share > 0 else 1.0
        share = {i["id"]: sum(max(_num(m, "share"), 0.0) for m in modes if i["id"] in on[m["id"]]) / norm
                 for i in items}
        if abs(total_share - 1.0) > 0.005:
            issues.append(SystemIssue(None, "warn", f"The modes' shares add up to {total_share * 100:.4g} %, not "
                                      "100 %: averaged over their total"))
        idle = [str(i.get("name", "")) for i in users if not any(i["id"] in on[m["id"]] for m in modes)]
        if idle:
            issues.append(SystemIssue(None, "info", f"{len(idle)} item(s) that use power are on in no mode: "
                                      f"{', '.join(idle[:6])}{' ...' if len(idle) > 6 else ''}"))
    else:
        share = {i["id"]: min(max(_num(i, "duty"), 0.0), 1.0) for i in items}
    mode_res = [ModeResult(str(m["id"]), str(m.get("name", "")), _num(m, "share"),
                           sum(powered(i) * units(i) * unit_power[i["id"]] for i in users if i["id"] in on[m["id"]]))
                for m in modes]

    def case_mode(c: str) -> str | None:
        if not mode_res:
            return None
        want = str(msn.get(f"{c}_mode") or "").strip()
        named = next((m for m in mode_res if want and want in (m.id, m.name)), None)
        if named:
            return named.id
        return (max if c == "hot" else min)(mode_res, key=lambda m: m.power).id

    for c, case in orb.cases.items():
        case.mode = case_mode(c)

    # each item's heat in a case, all its own units: in the case's mode, or orbit-averaged without modes
    def own_heat(i: dict, c: str) -> float:
        mode = orb.cases[c].mode
        running = (i["id"] in on[mode]) if mode else share[i["id"]]
        return powered(i) * unit_power[i["id"]] * float(running)

    # -- thermal: every item's network, shallowest first so a deeper (more detailed) one has the last word ----
    depth: dict[str, int] = {}

    def depth_of(i: dict) -> int:
        if i["id"] not in depth:
            p = by_id.get(i.get("parent"))
            depth[i["id"]] = depth_of(p) + 1 if p else 0
        return depth[i["id"]]

    env_thermal: dict[str, list[float]] = {}
    nets: list[thermal.ThermalResult] = []
    heater = {"hot": 0.0, "cold": 0.0}
    for owner in sorted((i for i in items if isinstance(i.get("thermal"), dict) and i["thermal"].get("nodes")),
                        key=depth_of):
        net = owner["thermal"]
        node_of = {n["item"]: n["id"] for n in net.get("nodes", []) if isinstance(n, dict) and n.get("item") in by_id}
        heat: dict[str, dict[str, float]] = {"hot": {}, "cold": {}}
        lost = 0.0

        def spread(i: dict, node: str | None, m: int) -> None:
            nonlocal lost
            node = node_of.get(i["id"], node)
            for c in ("hot", "cold"):
                q = own_heat(i, c) * m
                if node:
                    heat[c][node] = heat[c].get(node, 0.0) + q
                elif c == "hot":
                    lost += q
            for ch in kids.get(i["id"], []):
                spread(ch, node, m * max(1, int(_num(i, "qty"))))

        for ch in kids.get(owner["id"], []):
            spread(ch, node_of.get(owner["id"]), max(1, int(_num(owner, "qty"))) if owner["id"] in node_of else 1)
        if owner["id"] in node_of:
            for c in ("hot", "cold"):
                heat[c][node_of[owner["id"]]] = heat[c].get(node_of[owner["id"]], 0.0) + own_heat(owner, c)
        tr = thermal.solve(net, orb.cases, orb.earth_view, heat, owner["id"])
        nets.append(tr)
        name = str(owner.get("name", ""))
        for msg in tr.issues:
            issues.append(SystemIssue(owner["id"], "warn", f"{name} thermal: {msg}"))
        if lost > 0.05:
            issues.append(SystemIssue(owner["id"], "info", f"{name} thermal: {lost:.3g} W (hot case) dissipated "
                                      "inside it by items no node stands for"))
        for c in ("hot", "cold"):
            heater[c] += tr.heater.get(c, 0.0)
        for nr in tr.nodes:
            n = next(x for x in net["nodes"] if x.get("id") == nr.id)
            cap = thermal._f(n, "heater", thermal.NODE_DEFAULTS)
            ts = [t for t in nr.t.values() if t is not None]
            if cap > 0 and ts and min(ts) < thermal._f(n, "heater_set", thermal.NODE_DEFAULTS) - 0.05:
                issues.append(SystemIssue(owner["id"], "warn", f"{name} thermal: the {cap:g} W heater on {nr.name} "
                                          f"cannot hold it at its set point (reaches {min(ts):.3g} °C)"))
            if nr.item in by_id and ts:
                prev = env_thermal.get(nr.item) if depth_of(owner) == depth.get(f"src:{nr.item}", -1) else None
                lo, hi = min(ts), max(ts)
                env_thermal[nr.item] = [min(lo, prev[0]), max(hi, prev[1])] if prev else [lo, hi]
                depth[f"src:{nr.item}"] = depth_of(owner)

    # -- each item's predicted temperature range: thermal over entered, else its parent's --------------------
    env_of: dict[str, tuple[list[float] | None, str | None]] = {}

    def envs(i: dict, inherited: list[float] | None) -> None:
        lo, hi = _num(i, "t_pred_min"), _num(i, "t_pred_max")
        if i["id"] in env_thermal:
            env, src = [round(x, 2) for x in env_thermal[i["id"]]], "thermal"
        elif lo < hi:
            env, src = [lo, hi], "entered"
        else:
            env, src = inherited, ("parent" if inherited else None)
        env_of[i["id"]] = (env, src)
        for c in kids.get(i["id"], []):
            envs(c, env)

    for i in kids.get(None, []):
        envs(i, None)

    # -- electrical again: each board's reliability (loss of mission) at its item's hot-case temperature -----
    linked: dict[str, tuple[rel.ReliabilityResult | None, float, Project]] = {}
    t_board: dict[str, float] = {}
    for iid, (bp, ba) in boards.items():
        env = env_of.get(iid, (None, None))[0]
        if env and abs(env[1] - float(st.get("ambient_c", 25.0))) > 0.05:
            d = {k: v for k, v in bp.to_dict().items() if k in BOARD_KEYS}
            bp = Project.from_dict({**d, "settings": {**project.settings, "ambient_c": env[1]}})
            ba = analyze(bp)
            t_board[iid] = env[1]
        r = rel.compute(bp, ba)
        linked[iid] = (r if r.lam_sys > 0 or r._groups or r._redundant else None, unit_power[iid], bp)

    def r_unit(i: dict, t: float) -> float:
        r = 1.0
        model = _get(i, "rel_model")
        if model == "failure rate":
            lam = rel.base_rate(str(_get(i, "rel_unit")), _num(i, "rel_value"))
            r *= math.exp(-lam * share[i["id"]] * t)
        elif model == "one-shot" and t > 0:
            r *= min(max(_num(i, "p_success"), 0.0), 1.0)
        lk = linked.get(i["id"])
        if lk and lk[0] is not None:
            r *= lk[0].reliability(t)
        for c in kids.get(i["id"], []):
            r *= r_item(c, t)
        return r

    def r_item(i: dict, t: float) -> float:
        qty, k, cold = qk(i)
        return _combine(r_unit(i, t), qty, k, cold)

    out: list[ItemResult] = []
    disc: dict[str, dict] = {}
    no_rel: list[str] = []
    no_mass: list[str] = []

    def own_rel(i: dict) -> bool:
        lk = linked.get(i["id"])
        return (_get(i, "rel_model") == "failure rate" and _num(i, "rel_value") > 0) or \
            _get(i, "rel_model") == "one-shot" or bool(lk and lk[0] is not None)

    def walk(i: dict, depth: int) -> ItemResult:
        qty, k, cold = qk(i)
        env, src = env_of.get(i["id"], (None, None))
        res = ItemResult(i["id"], str(i.get("name", "")), str(_get(i, "level")), str(_get(i, "discipline")),
                         depth, qty, t_env=env, share=share[i["id"]], t_source=src, t_board=t_board.get(i["id"]))
        out.append(res)
        children = [walk(c, depth + 1) for c in kids.get(i["id"], [])]

        unit_mass = _num(i, "mass")
        margin = MATURITY_MARGIN.get(str(_get(i, "maturity")), 0.2)
        res.mass = qty * (unit_mass + sum(c.mass for c in children))
        res.mass_margin = qty * (unit_mass * (1 + margin) + sum(c.mass_margin for c in children))
        lk = linked.get(i["id"])
        own_p = unit_power[i["id"]] * share[i["id"]]
        res.power = powered(i) * own_p + qty * sum(c.power for c in children)
        res.r_mission = r_item(i, mission)
        res.unrel = 1.0 - res.r_mission
        res.has_rel = own_rel(i) or any(c.has_rel for c in children)
        res.n_parts = qty * (sum(c.n_parts for c in children) if children else 1)
        res.n_blocks = len(lk[2].blocks) if lk else 0
        if not children:
            res.rel_missing = not own_rel(i)
            if res.rel_missing:
                no_rel.append(res.name)
            if unit_mass <= 0:
                no_mass.append(res.name)
            dd = disc.setdefault(res.discipline, {"mass": 0.0, "mass_margin": 0.0, "power": 0.0, "n_parts": 0})
            dd["n_parts"] += res.n_parts
        # a parent's own mass and power count for its own discipline; children for theirs
        dd = disc.setdefault(res.discipline, {"mass": 0.0, "mass_margin": 0.0, "power": 0.0, "n_parts": 0})
        dd["mass"] += qty * unit_mass
        dd["mass_margin"] += qty * unit_mass * (1 + margin)
        dd["power"] += powered(i) * own_p

        alloc = _num(i, "mass_alloc")
        if alloc > 0 and res.mass_margin > alloc:
            issues.append(SystemIssue(i["id"], "error", f"{res.name}: {res.mass_margin:.3g} kg with margin is "
                                      f"over its {alloc:.3g} kg allocation by {res.mass_margin - alloc:.3g} kg"))
        tmin, tmax = _num(i, "t_op_min"), _num(i, "t_op_max")
        if env and tmin < tmax:
            res.t_margin = round(min(env[0] - tmin, tmax - env[1]), 2)
            how = "predicted by the thermal network" if src == "thermal" else "predicted"
            if res.t_margin < 0:
                issues.append(SystemIssue(i["id"], "error",
                                          f"{res.name}: {how} {env[0]:g} to {env[1]:g} °C is outside its "
                                          f"operating limits {tmin:g} to {tmax:g} °C"))
            elif res.t_margin < t_margin_req:
                issues.append(SystemIssue(i["id"], "warn",
                                          f"{res.name}: only {res.t_margin:g} °C from its operating limits "
                                          f"({t_margin_req:g} °C wanted)"))
        if _get(i, "rel_model") == "failure rate" and _num(i, "rel_value") <= 0:
            issues.append(SystemIssue(i["id"], "warn", f"{res.name}: failure rate chosen but no MTBF/FIT given"))
        if int(_num(i, "k_required")) > qty:
            issues.append(SystemIssue(i["id"], "warn", f"{res.name}: needs {int(_num(i, 'k_required'))} units "
                                      f"but has {qty} - counted as all of them"))
        return res

    roots = [walk(i, 0) for i in kids.get(None, [])]
    result = SystemResult(out, mission, system_margin=sys_margin, by_discipline=disc, modes=mode_res,
                          thermal=nets, heater_power=heater)
    result.mission = {"altitude_km": orb.altitude_km, "period_min": orb.period_min, "earth_view": orb.earth_view,
                      "beta_star": orb.beta_star, "shares_sum": total_share,
                      "cases": {c: {"beta": x.beta, "eclipse": x.eclipse, "eclipse_min": x.eclipse * orb.period_min,
                                    "mode": x.mode} for c, x in orb.cases.items()}}
    result.mass = sum(r.mass for r in roots)
    result.mass_margin = sum(r.mass_margin for r in roots)
    result.mass_total = result.mass_margin * (1 + sys_margin)
    result.power = sum(r.power for r in roots)
    result.r_mission = math.prod(r.r_mission for r in roots)
    t_max = 2.0 * mission
    root_items = kids.get(None, [])
    result.curve = [[t, math.prod(r_item(i, t) for i in root_items)]
                    for t in (t_max * n / 80 for n in range(81))]
    _interfaces(project, result, by_id, linked, issues)
    if no_rel:
        issues.append(SystemIssue(None, "info", f"No reliability data for {len(no_rel)} item(s): "
                                  f"{', '.join(no_rel[:6])}{' ...' if len(no_rel) > 6 else ''}"))
    if no_mass:
        issues.append(SystemIssue(None, "info", f"No mass for {len(no_mass)} item(s): "
                                  f"{', '.join(no_mass[:6])}{' ...' if len(no_mass) > 6 else ''}"))
    sev = {"error": 0, "warn": 1, "info": 2}
    result.issues = sorted(issues, key=lambda x: sev[x.severity])
    return result


def _supply_voltages(bp: Project) -> list[float]:
    """The voltages of the supplies drawn on a board (its source blocks' outputs)."""
    out = []
    for b in bp.blocks.values():
        if b.kind != "source":
            continue
        for port in b.ports:
            uncontrolled = port.get("regulation") == "uncontrolled"
            out.append(float(port.get("v_typ" if uncontrolled else "v", 0.0) or 0.0))
    return out


def _interfaces(project: Project, result: SystemResult, by_id: dict, linked: dict,
                issues: list[SystemIssue]) -> None:
    res = {r.id: r for r in result.items}
    for x in project.system.get("interfaces", []) or []:
        if not isinstance(x, dict) or x.get("a") not in by_id or x.get("b") not in by_id:
            continue
        kind = str(x.get("type", "power"))
        r = InterfaceResult(str(x.get("id", "")), x["a"], x["b"], kind, str(x.get("label", "")))
        a, b = res[x["a"]], res[x["b"]]
        if kind == "power":
            given = float(x.get("p", 0.0) or 0.0)
            r.power = given if given > 0 else b.power
            a.power_out += r.power
            b.power_in += r.power
            v = float(x.get("v", 0.0) or 0.0)
            lk = linked.get(x["b"])
            supplies = _supply_voltages(lk[2]) if lk else []
            if v and supplies and not any(abs(s - v) <= 0.02 * abs(v) for s in supplies):
                issues.append(SystemIssue(x["b"], "warn", f"{b.name}: its power line from {a.name} is {v:g} V but its "
                                          f"board's supply is {', '.join(f'{s:g} V' for s in supplies)}"))
        elif kind == "data":
            r.rate = float(x.get("rate", 0.0) or 0.0)
        result.interfaces.append(r)

    # anything that uses power should have a power line into it, or into something holding it - once any are drawn
    if not any(i.type == "power" for i in result.interfaces):
        return
    fed = {i.b for i in result.interfaces if i.type == "power"}
    feeds = {i.a for i in result.interfaces if i.type == "power"}
    unfed = []
    for iid, item in by_id.items():
        own = _num(item, "power") > 0 or iid in linked
        if not own or iid in feeds:
            continue
        j: str | None = iid
        while j is not None and j not in fed and j not in feeds:
            j = by_id[j].get("parent") if by_id[j].get("parent") in by_id else None
        if j is None:
            unfed.append(res[iid].name)
    if unfed:
        issues.append(SystemIssue(None, "warn", f"No power line into {len(unfed)} item(s) that use power: "
                                  f"{', '.join(unfed[:6])}{' ...' if len(unfed) > 6 else ''}"))


# ----------------------------------------------------------------------------------------------------------
# comparing models
# ----------------------------------------------------------------------------------------------------------
def _summary(d: dict) -> dict:
    p = Project.from_dict(d)
    r = compute(p)
    return {"mass": r.mass if r else 0.0, "mass_total": r.mass_total if r else 0.0,
            "power": r.power if r else 0.0, "r_mission": r.r_mission if r else None,
            "n_items": len(r.items) if r else 0, "n_parts": sum(i.n_parts for i in r.items if i.depth == 0) if r else 0,
            "n_blocks": sum(len(b.get("blocks", [])) for b in board_dicts(d).values()),
            "issues": sum(1 for x in r.issues if x.severity != "info") if r else 0}


def _items_diff(a: list[dict], b: list[dict]) -> tuple[list[dict], int]:
    """Items added, removed or changed in design from a to b, and how many changed only their status (where
    they are in the build, not what they are)."""
    ia = {i["id"]: i for i in a if isinstance(i, dict) and i.get("id")}
    ib = {i["id"]: i for i in b if isinstance(i, dict) and i.get("id")}
    rows = []
    status_only = 0
    for iid, i in ib.items():
        if iid not in ia:
            rows.append({"id": iid, "name": i.get("name", ""), "change": "added", "fields": []})
    for iid, i in ia.items():
        if iid not in ib:
            rows.append({"id": iid, "name": i.get("name", ""), "change": "removed", "fields": []})
            continue
        j = ib[iid]
        fields = []
        for key in sorted(set(i) | set(j)):
            if key in ("id", "status", "x", "y", *DISCIPLINE_VIEWS) or key.endswith("__unit"):
                continue
            va, vb = i.get(key, ITEM_DEFAULTS.get(key)), j.get(key, ITEM_DEFAULTS.get(key))
            if va != vb:
                fields.append({"key": key, "label": ITEM_LABELS.get(key, key), "a": va, "b": vb})
        if fields:
            rows.append({"id": iid, "name": j.get("name", ""), "change": "changed", "fields": fields})
        elif _get(i, "status") != _get(j, "status"):
            status_only += 1
    order = {"changed": 0, "added": 1, "removed": 2}
    return sorted(rows, key=lambda r: (order[r["change"]], str(r["name"]))), status_only


def _blocks_diff(da: dict, db: dict) -> dict:
    """Blocks added, removed or changed on every board, named "<item>: <block>"."""
    names = {i.get("id"): i.get("name", "") for d in (da, db) for i in (d.get("system") or {}).get("items", [])}
    ba: dict[tuple, dict] = {}
    bb: dict[tuple, dict] = {}
    for d, out in ((da, ba), (db, bb)):
        for owner, board in board_dicts(d).items():
            for x in board.get("blocks", []):
                if isinstance(x, dict) and x.get("id"):
                    out[(owner, x["id"])] = x

    def name(key: tuple, x: dict) -> str:
        owner = names.get(key[0]) or "project board"
        return f"{owner}: {x.get('name') or x.get('id')}"

    def same(x: dict, y: dict) -> bool:  # where it sits on the canvas is no change to the design
        skip = {"x", "y"}
        return {k: v for k, v in x.items() if k not in skip} == {k: v for k, v in y.items() if k not in skip}

    return {"added": [name(k, x) for k, x in bb.items() if k not in ba],
            "removed": [name(k, x) for k, x in ba.items() if k not in bb],
            "changed": [name(k, bb[k]) for k in ba if k in bb and not same(ba[k], bb[k])]}


def _interfaces_diff(da: dict, db: dict) -> dict:
    names = {i.get("id"): i.get("name", "") for d in (da, db) for i in (d.get("system") or {}).get("items", [])}

    def lines(d: dict) -> dict:
        return {x["id"]: x for x in (d.get("system") or {}).get("interfaces", []) or [] if isinstance(x, dict)
                and x.get("id")}

    def name(x: dict) -> str:
        label = f" ({x['label']})" if x.get("label") else ""
        return f"{x.get('type', 'power')} {names.get(x.get('a'), '?')} - {names.get(x.get('b'), '?')}{label}"

    la, lb = lines(da), lines(db)
    return {"added": [name(x) for k, x in lb.items() if k not in la],
            "removed": [name(x) for k, x in la.items() if k not in lb],
            "changed": [name(lb[k]) for k in la if k in lb and la[k] != lb[k]]}


def _thermal_diff(da: dict, db: dict) -> list[str]:
    """The items whose thermal network was added, removed or changed (where its nodes sit is no change)."""
    def nets(d: dict) -> dict:
        out = {}
        for i in (d.get("system") or {}).get("items", []):
            t = i.get("thermal") if isinstance(i, dict) else None
            if isinstance(t, dict) and (t.get("nodes") or t.get("links")):
                out[i["id"]] = (str(i.get("name", "")),
                                [{k: v for k, v in n.items() if k not in ("x", "y")} for n in t.get("nodes", [])],
                                t.get("links", []))
        return out

    na, nb = nets(da), nets(db)
    return sorted(nb.get(k, na.get(k))[0] for k in set(na) | set(nb) if na.get(k) != nb.get(k))


def compare(d: dict, a: str, b: str) -> dict:
    """Two models side by side: their roll-ups, the product-tree items added, removed or changed from a to b,
    and the blocks on every board and the interfaces likewise."""
    da, db = model_view(d, a), model_view(d, b)
    models = {m.get("id"): m for m in (d.get("system") or {}).get("models", [])}
    items, status_only = _items_diff(da["system"].get("items", []), db["system"].get("items", []))
    return {
        "a": {"id": a, "label": model_label(models.get(a, {})), **_summary(da)},
        "b": {"id": b, "label": model_label(models.get(b, {})), **_summary(db)},
        "items": items,
        "status_only": status_only,
        "blocks": _blocks_diff(da, db),
        "interfaces": _interfaces_diff(da, db),
        "thermal": _thermal_diff(da, db),
    }
