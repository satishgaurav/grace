"""Data model for a power-tree / reliability project.

Everything is stored in SI units (V, A, W, ohm, degC, hours).  The web UI converts
to friendlier display units using ``FieldSpec.scale``.

Block kinds
-----------
source     - supply / battery / connector.  Output ports only.
regulator  - DC-DC converter, LDO, multi-rail PMIC or op-amp buffer.  One input, N outputs.
             Every output channel is ``switching`` (efficiency based), ``linear``
             (Iin = Iout, dropout based) or ``push-pull`` (an op-amp / VTT buffer: linear
             when sourcing, and it can also sink current, which it returns to ground).
switch     - load switch / ferrite / diode / series element.  1 in, 1 out.
load       - FPGA, NAND, MCU, sensor ...  N input rails, no outputs.
"""
from __future__ import annotations

import copy
import json
import re
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

SCHEMA_VERSION = 1
KINDS = ("source", "regulator", "switch", "load")


# --------------------------------------------------------------------------
# Field specifications (drive both validation and the GUI property editor)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    type: str = "float"  # float | int | str | bool | choice
    default: Any = 0.0
    unit: str = ""
    scale: float = 1.0  # displayed value = stored value / scale
    lo: float = 0.0
    hi: float = 1e12
    decimals: int = 3
    choices: tuple = ()
    tip: str = ""
    # other display units the UI offers: ((label, scale), ...); the value is always stored in base units, and
    # the chosen unit is remembered beside it as "<key>__unit"
    units: tuple = ()
    # choice fields: the text to show for each choice (default: the choice itself)
    labels: tuple = ()


COMPONENT_FIELDS = [
    FieldSpec("function", "Function", "str", "",
              tip="What the item does in the system (FMECA worksheet), e.g. '3.3 V rail for the sensor'."),
    FieldSpec("manufacturer", "Manufacturer", "str", ""),
    FieldSpec("mpn", "Part number", "str", ""),
    FieldSpec("datasheet_url", "Datasheet URL", "str", ""),
    FieldSpec("ref", "Schematic reference", "str", "",
              tip="Reference designator in the schematic (e.g. U23) - set by the KiCad import."),
]

REDUNDANCY_CHOICES = ("single", "hot_shared", "hot_standby", "cold_standby")

STATE_FIELDS = [
    FieldSpec("state", "State", "choice", "on", choices=("on", "idle", "off"),
              tip="Off: zero current/heat, excluded from the power flow (as if disconnected). "
                  "Idle: uses the Idle current/power value(s) below instead of the typ/max scenario."),
]

# FMEA failure-mode effects (see reliability.py): what a mode does beyond losing the block
FAILURE_EFFECTS = ("loss of output", "short on input rail", "short on output rail", "overvoltage on output",
                   "degraded")

SEVERITY_CHOICES = ("auto", "1 Catastrophic - failure propagation", "2 Critical - loss of mission",
                    "3 Major - major mission degradation", "4 Minor - minor degradation / negligible")

RELIABILITY_FIELDS = [
    FieldSpec("in_rel", "Include in reliability", "bool", True,
              tip="Untick for parts outside the system boundary (e.g. the external supply)."),
    FieldSpec("rel_unit", "Data given as", "choice", "MTBF (h)",
              choices=("MTBF (h)", "MTBF (Mh)", "FIT"),
              tip="FIT = failures per 1e9 device-hours. Mh = 1e6 hours (datasheet 'MHr')."),
    FieldSpec("rel_value", "MTBF / FIT value", "float", 0.0, "", 1.0, 0.0, 1e13, 3,
              tip="0 = no data (part is excluded and a warning is raised)."),
    FieldSpec("rel_source", "Data source / conditions", "str", "",
              tip="Free-text note for traceability, e.g. '60% CL life test' or 'MIL-HDBK-217F SF, Tcase'. "
                  "Not used in the calculation."),
    FieldSpec("t_ref", "Reference temperature", "float", 25.0, "degC", 1.0, -100, 300, 1,
              tip="Junction or case temperature the MTBF/FIT figure is quoted at - vendor data is usually "
                  "at 55 degC, not 25. For a figure quoted at Tcase, enter the case-to-ambient thermal "
                  "resistance as θJA so the computed temperature is the case temperature."),
    FieldSpec("ea", "Activation energy Ea", "float", 0.7, "eV", 1.0, 0.0, 3.0, 2,
              tip="Arrhenius acceleration factor. 0 disables thermal derating for this part."),
    FieldSpec("rel_own", "Override shared part data", "bool", False,
              tip="Blocks with the same Part number share the reliability data above: editing it on one "
                  "updates them all. Tick to give this block its own values instead."),
    FieldSpec("severity", "Failure severity (ECSS-Q-ST-30)", "choice", "auto", choices=SEVERITY_CHOICES,
              tip="Worst consequence of losing this block (ECSS-Q-ST-30C Table 5-1), assigned ignoring redundancy. "
                  "1 = its failure propagates beyond it, 2 = loss of mission, 3 = major mission degradation, "
                  "4 = minor degradation or negligible. Only levels 1-2 count in the loss-of-mission figure. "
                  "Auto = the worst level of what it feeds (ECSS 5.4.1f); a block that feeds nothing is level 2."),
    FieldSpec("rel_n", "Redundancy: units installed (n)", "int", 1, "", 1.0, 1, 100, 0),
    FieldSpec("rel_k", "Redundancy: units required (k)", "int", 1, "", 1.0, 1, 100, 0,
              tip="k-of-n identical units; system works while >= k units work."),
]

# datasheet figures that belong to the part (not the block), so blocks with the same Part number share them;
# failure_modes is a list of {mode, share, effect, severity, detection} (FMEA), edited in the properties panel
PART_REL_KEYS = ("rel_unit", "rel_value", "rel_source", "t_ref", "ea", "failure_modes")

THERMAL_FIELDS = [
    FieldSpec("theta_ja", "Thermal resistance θJA", "float", 30.0, "degC/W", 1.0, 0, 1000, 2,
              tip="Junction-to-ambient. Tj = Tambient + Pdiss * θJA."),
    FieldSpec("tj_max", "Max junction temp", "float", 125.0, "degC", 1.0, 0, 400, 1),
]

BLOCK_FIELDS: dict[str, list[FieldSpec]] = {
    "source": [],
    "regulator": [
        FieldSpec("iq", "Quiescent current Iq", "float", 50e-6, "uA", 1e-6, 0, 1e6, 3,
                  tip="Current drawn from the input rail even at zero load (always dissipated as heat)."),
        FieldSpec("iq_idle", "Idle quiescent current Iq", "float", 0.0, "uA", 1e-6, 0, 1e6, 3,
                  tip="Used instead of Iq when this block's State = Idle."),
        FieldSpec("vin_min", "Vin min (0 = no check)", "float", 0.0, "V", 1.0, -1000, 1000, 3,
                  tip="Lowest allowed input voltage. For a negative regulator enter signed values: "
                      "the most negative limit here, e.g. -20 V for a -20 V to -2 V input range."),
        FieldSpec("vin_max", "Vin max (0 = no check)", "float", 0.0, "V", 1.0, -1000, 1000, 3,
                  tip="Highest allowed input voltage. For a negative regulator this is the limit "
                      "closest to 0, e.g. -2 V for a -20 V to -2 V input range."),
        FieldSpec("imax", "Max total output current (0 = no check)", "float", 0.0, "A", 1.0, 0, 1e4, 3),
        FieldSpec("vin_redundancy", "Input redundancy", "choice", "single", choices=REDUNDANCY_CHOICES,
                  tip="How multiple sources feeding this block's VIN combine. 'single' keeps the old "
                      "one-driver-only rule."),
        FieldSpec("contains_faults", "Contains downstream shorts", "bool", True,
                  tip="Current limit / foldback / OCP: a short on its output collapses that rail but "
                      "doesn't pull its own input down. Untick if a short passes through to its input."),
    ] + THERMAL_FIELDS,
    "switch": [
        FieldSpec("vdrop", "Fixed voltage drop", "float", 0.0, "V", 1.0, 0, 100, 3,
                  tip="Diode forward drop etc."),
        FieldSpec("ron", "On resistance", "float", 0.05, "mOhm", 1e-3, 0, 1e7, 3),
        FieldSpec("iq", "Quiescent / leakage current", "float", 0.0, "uA", 1e-6, 0, 1e6, 3),
        FieldSpec("iq_idle", "Idle quiescent / leakage current", "float", 0.0, "uA", 1e-6, 0, 1e6, 3,
                  tip="Used instead of Iq when this block's State = Idle."),
        FieldSpec("imax", "Max current (0 = no check)", "float", 0.0, "A", 1.0, 0, 1e4, 3),
        FieldSpec("vin_redundancy", "Input redundancy", "choice", "single", choices=REDUNDANCY_CHOICES,
                  tip="How multiple sources feeding this block's VIN combine. 'single' keeps the old "
                      "one-driver-only rule."),
        FieldSpec("contains_faults", "Contains downstream shorts", "bool", False,
                  tip="Tick for a switch with current limit / OCP / eFuse. A plain load switch or ORing "
                      "diode passes a downstream short straight to its input."),
    ] + THERMAL_FIELDS,
    "load": [
        FieldSpec("quantity", "Quantity (identical devices)", "int", 1, "", 1.0, 1, 1000, 0,
                  tip="Multiplies this block's current and its series failure rate."),
    ] + THERMAL_FIELDS,
}

PORT_FIELDS: dict[str, list[FieldSpec]] = {
    "source": [
        FieldSpec("name", "Name", "str", "VOUT"),
        FieldSpec("group", "Group", "str", "",
                  tip="Optional - tag related rails with the same name; a summary below the table "
                      "shows each group's rail count."),
        FieldSpec("regulation", "Regulation", "choice", "controlled", choices=("controlled", "uncontrolled"),
                  tip="Controlled: always outputs Voltage. Uncontrolled: an unregulated bus - outputs Min/Typ/Max "
                      "depending on the toolbar's Source voltage corner (e.g. a 28 V bus specified 22-38 V)."),
        FieldSpec("v", "Voltage", "float", 12.0, "V", 1.0, -1000, 1000, 3,
                  tip="Controlled only. Negative for an inverting/negative rail."),
        FieldSpec("v_min", "Voltage min", "float", 12.0, "V", 1.0, -1000, 1000, 3, tip="Uncontrolled only."),
        FieldSpec("v_typ", "Voltage typ", "float", 12.0, "V", 1.0, -1000, 1000, 3, tip="Uncontrolled only."),
        FieldSpec("v_max", "Voltage max", "float", 12.0, "V", 1.0, -1000, 1000, 3, tip="Uncontrolled only."),
        FieldSpec("imax", "Imax (0=none)", "float", 0.0, "A", 1.0, 0, 1e4, 3),
    ],
    "regulator": [
        FieldSpec("name", "Output", "str", "VOUT"),
        FieldSpec("group", "Group", "str", "",
                  tip="Optional - tag related rails with the same name; a summary below the table "
                      "shows each group's rail count."),
        FieldSpec("vout", "Vout", "float", 3.3, "V", 1.0, -1000, 1000, 3,
                  tip="Negative for an inverting charge pump or a negative LDO/regulator."),
        FieldSpec("mode", "Type", "choice", "switching", choices=("switching", "linear", "push-pull"),
                  tip="push-pull: an op-amp or VTT termination buffer - linear when sourcing, and it can also "
                      "sink current pushed into its output (it goes to ground, all of it as heat). "
                      "Switching and linear outputs can only source."),
        FieldSpec("eta", "Efficiency", "float", 0.90, "", 1.0, 0.01, 1.0, 3,
                  tip="Switching only. Fraction (0.9 = 90 %), excluding Iq (modelled separately)."),
        FieldSpec("dropout", "Dropout", "float", 0.0, "V", 1.0, 0, 100, 3, tip="Linear and push-pull: the headroom below Vin (an op-amp's output swing)."),
        FieldSpec("imax", "Imax (0=none)", "float", 0.0, "A", 1.0, 0, 1e4, 3),
        FieldSpec("isink_max", "Sink limit (0=none)", "float", 0.0, "A", 1.0, 0, 1e4, 3,
                  tip="Push-pull only: the most current the output can sink."),
        FieldSpec("eta_curve", "Eff. curve  Iout:eta,...", "str", "",
                  tip="Optional, e.g. 0.01:0.6, 0.1:0.85, 1:0.92 (A:fraction). Overrides the flat value."),
    ],
    "load": [
        FieldSpec("name", "Rail", "str", "VDD"),
        FieldSpec("group", "Group", "str", "",
                  tip="Optional - tag related rails with the same name; a summary below the table "
                      "shows each group's rail count."),
        FieldSpec("vnom", "Vnom", "float", 3.3, "V", 1.0, -1000, 1000, 3, tip="Negative for a negative-voltage rail."),
        FieldSpec("tol", "Tol ±%", "float", 5.0, "%", 1.0, 0, 100, 1),
        FieldSpec("model", "Model", "choice", "current", choices=("current", "power"),
                  tip="current: values are amps.  power: constant-power load, values are watts."),
        FieldSpec("typ", "Typical (A or W)", "float", 0.1, "", 1.0, -1e6, 1e6, 4,
                  tip="Negative: the device returns current into this rail, e.g. termination resistors from "
                      "VDDQ to VTT. The rail's supply must be able to sink it (a push-pull output)."),
        FieldSpec("max", "Maximum (A or W)", "float", 0.15, "", 1.0, -1e6, 1e6, 4,
                  tip="Negative: the device returns current into this rail, e.g. termination resistors from "
                      "VDDQ to VTT. The rail's supply must be able to sink it (a push-pull output)."),
        FieldSpec("idle", "Idle (A or W)", "float", 0.0, "", 1.0, -1e6, 1e6, 4,
                  tip="Used instead of Typical/Maximum when this block's State = Idle. Negative returns current."),
        FieldSpec("redundancy", "Multi-source mode", "choice", "single", choices=REDUNDANCY_CHOICES,
                  tip="How multiple sources feeding this rail combine. 'single' keeps the old "
                      "one-driver-only rule."),
    ],
    "switch": [],
}

DEFAULT_SETTINGS = {
    "ambient_c": 25.0,
    "scenario": "typ",  # typ | max
    "source_corner": "typ",  # min | typ | max - which voltage uncontrolled sources output
    "mission_h": 8760.0,  # always stored in hours
    "mission_unit": "h",  # h | y - how the mission time is entered/shown (1 y = 8760 h)
    "thermal_derating": True,
    "show_mpn": True,  # canvas: show a block's Part number in its header (instead of the kind label)
    "active_system_state": None,  # name of the active entry in Project.system_states, or None
    # reliability requirement and design rules (see the Reliability tab)
    "target_r": 0.0,  # required loss-of-mission R(mission), 0..1; 0 = no requirement
    "switch_p": 1.0,  # probability a switch-over to a standby supply / branch works (1 = perfect)
    "derate_tj_c": 110.0,  # derating: highest allowed junction temperature, degC (0 = no check)
    "derate_i": 0.75,  # derating: highest allowed current as a fraction of the rating (0 = no check)
    # mission profile: share of the mission spent in each system state ("" = Base); empty = all of it in the
    # active state, as before. A block that is off in a state fails at dormant_ratio x its reference rate there.
    "state_shares": {},
    "dormant_ratio": 0.1,
    # data-rate budget (see datarate.py): warn above this share of a link's / memory's / storage's capacity, and
    # the longest continuous run the storage must hold (s, 0 = no check)
    "data_max_util": 0.8,
    "data_run_s": 0.0,
    "rate_unit": "auto",  # how rates read: auto (links bit/s, memory / storage B/s) | bit | byte
    # single-event upset rates for the FPGA candidates, upsets per bit per day (configuration, UltraRAM);
    # defaults: GEO solar minimum behind 100 mil Al, 16 nm UltraScale+ (the CIS125 workbook)
    "seu_config": 9.18e-12,
    "seu_uram": 5.29e-9,
}


def default_params(kind: str) -> dict:
    p = {f.key: f.default for f in STATE_FIELDS + COMPONENT_FIELDS + BLOCK_FIELDS[kind] + RELIABILITY_FIELDS}
    if kind == "source":
        p["in_rel"] = False
    return p


def default_ports(kind: str) -> list[dict]:
    specs = PORT_FIELDS[kind]
    if not specs:
        return []
    return [{f.key: f.default for f in specs}]


def parse_curve(text: str) -> list[tuple[float, float]]:
    """Parse '0.01:0.6, 0.1:0.85' -> sorted [(0.01,0.6),(0.1,0.85)]. Raises ValueError."""
    pts = []
    for tok in re.split(r"[;,\n]+", (text or "").strip()):
        tok = tok.strip()
        if not tok:
            continue
        a, b = tok.split(":")
        i, e = float(a), float(b)
        if e > 1.0 and e <= 100.0:
            e /= 100.0
        if i < 0 or not (0.0 < e <= 1.0):
            raise ValueError(f"bad efficiency point '{tok}'")
        pts.append((i, e))
    pts.sort()
    return pts


# --------------------------------------------------------------------------
# Blocks, connections, project
# --------------------------------------------------------------------------
@dataclass
class Block:
    id: str
    kind: str
    name: str
    x: float = 0.0
    y: float = 0.0
    scale: float = 1.0  # canvas display size, 1.0 = normal
    state_overrides: dict = field(default_factory=dict)  # system state name -> "on"/"idle"/"off"
    params: dict = field(default_factory=dict)
    ports: list = field(default_factory=list)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self.params:
            return self.params[key]
        for f in STATE_FIELDS + COMPONENT_FIELDS + BLOCK_FIELDS[self.kind] + RELIABILITY_FIELDS:
            if f.key == key:
                return f.default
        return default

    # port counts / labels -------------------------------------------------
    def n_in(self) -> int:
        return {"source": 0, "regulator": 1, "switch": 1}.get(self.kind, len(self.ports))

    def n_out(self) -> int:
        return {"load": 0, "switch": 1}.get(self.kind, len(self.ports))

    def in_label(self, i: int) -> str:
        if self.kind == "load":
            return str(self.ports[i].get("name", f"IN{i}"))
        return "VIN"

    def out_label(self, i: int) -> str:
        if self.kind == "switch":
            return "VOUT"
        return str(self.ports[i].get("name", f"OUT{i}"))

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "name": self.name, "x": self.x, "y": self.y,
                "scale": self.scale, "state_overrides": self.state_overrides,
                "params": self.params, "ports": self.ports}

    @staticmethod
    def from_dict(d: dict) -> "Block":
        kind = d["kind"]
        if kind not in KINDS:
            raise ValueError(f"unknown block kind '{kind}'")
        params = default_params(kind)
        params.update(d.get("params", {}))
        ports = d.get("ports")
        if ports is None:
            ports = default_ports(kind)
        full_ports = []
        for p in ports:
            q = {f.key: f.default for f in PORT_FIELDS[kind]}
            q.update(p)
            full_ports.append(q)
        return Block(d["id"], kind, d.get("name", kind), float(d.get("x", 0)), float(d.get("y", 0)),
                     float(d.get("scale", 1.0)), dict(d.get("state_overrides", {})), params, full_ports)


@dataclass(frozen=True)
class Connection:
    src: str
    src_port: int
    dst: str
    dst_port: int
    priority: int = 0  # redundancy: lower wins (standby modes); ties broken by connection order
    share: float = 1.0  # redundancy: relative weight for proportional current split (shared mode)

    def to_dict(self) -> dict:
        return {"src": self.src, "src_port": self.src_port, "dst": self.dst, "dst_port": self.dst_port,
                "priority": self.priority, "share": self.share}


class Project:
    def __init__(self) -> None:
        self.blocks: dict[str, Block] = {}
        self.connections: list[Connection] = []
        self.settings: dict = dict(DEFAULT_SETTINGS)
        self.system_states: list[str] = []  # user-created operating modes, e.g. STANDBY, IMAGING
        # redundant parallel paths (see reliability.BranchGroup): {id, name, mode: active|standby, k,
        # branches: [[block id, ...], ...]} - the group works while k of its branches work
        self.redundancy_groups: list[dict] = []
        # non-power dependencies (clock, reference, enable, control/data link): {id, provider, dependent,
        # label} - the dependent block loses its function when the provider fails (see reliability). A data
        # link also has data: true and its interface (standard, lane_rate, lanes, ...; see datarate.py)
        self.signal_links: list[dict] = []
        # signal links a KiCad import found, waiting for the user to accept or dismiss them: {provider,
        # dependent, label, why} - not used by any analysis
        self.link_suggestions: list[dict] = []
        # the whole spacecraft: product tree, development models (see system.py)
        self.system: dict = {}
        self.id: str = uuid.uuid4().hex  # stable identity - names this project's local part library file
        self.id_unsaved = True  # id not yet written to the project file

    # -- blocks ------------------------------------------------------------
    def add_block(self, kind: str, name: str | None = None, params: dict | None = None,
                  ports: list | None = None, x: float = 0.0, y: float = 0.0, scale: float = 1.0,
                  state_overrides: dict | None = None) -> Block:
        if kind not in KINDS:
            raise ValueError(f"unknown block kind '{kind}'")
        p = default_params(kind)
        p.update(params or {})
        pts = []
        for src in (ports if ports is not None else default_ports(kind)):
            q = {f.key: f.default for f in PORT_FIELDS[kind]}
            q.update(src)
            pts.append(q)
        b = Block(uuid.uuid4().hex[:8], kind, name or kind.title(), x, y, scale,
                  dict(state_overrides or {}), p, pts)
        self.blocks[b.id] = b
        return b

    def remove_block(self, bid: str) -> None:
        self.blocks.pop(bid)
        self.connections = [c for c in self.connections if c.src != bid and c.dst != bid]
        self.clean_redundancy_groups()
        self.clean_signal_links()
        self.link_suggestions = [x for x in self.link_suggestions if bid not in (x["provider"], x["dependent"])]

    # -- signal links (non-power dependencies) -------------------------------
    def add_signal_link(self, provider: str, dependent: str, label: str = "", data: bool = False) -> dict:
        """``dependent`` needs ``provider`` to work (e.g. a sensor and its oscillator); no current flows. Two
        blocks have one plain link, but any number of data links (main and redundant SpaceWire, two Ethernet
        ports)."""
        if provider not in self.blocks or dependent not in self.blocks:
            raise ValueError("unknown block")
        if provider == dependent:
            raise ValueError("a block can't depend on itself")
        same = [l for l in self.signal_links if l["provider"] == provider and l["dependent"] == dependent]
        if same and not (data and all(l.get("data") for l in same)):
            raise ValueError("these blocks are already linked")
        link = {"id": uuid.uuid4().hex[:8], "provider": provider, "dependent": dependent, "label": label.strip(),
                **({"data": True} if data else {})}
        self.signal_links.append(link)
        return link

    def clean_signal_links(self) -> None:
        """Known, distinct blocks only; one plain link per provider/dependent pair (data links may be several:
        main and redundant). Other keys (a data link's interface) are kept."""
        seen: set[tuple] = set()
        out = []
        for l in self.signal_links:
            key = (l.get("provider"), l.get("dependent"))
            uniq = (*key, l.get("id")) if l.get("data") else key
            if key[0] in self.blocks and key[1] in self.blocks and key[0] != key[1] and uniq not in seen:
                seen.add(uniq)
                out.append({**l, "id": l.get("id") or uuid.uuid4().hex[:8], "provider": key[0],
                            "dependent": key[1], "label": str(l.get("label", "")).strip()})
        self.signal_links = out

    # -- redundancy groups (parallel branches) -------------------------------
    def add_redundancy_group(self, branches: list[list[str]], name: str = "", k: int = 1,
                             mode: str = "active") -> dict:
        """Group parallel branches (lists of block ids) so the group works while ``k`` of them work."""
        g = {"id": uuid.uuid4().hex[:8], "name": name.strip() or f"Redundant group {len(self.redundancy_groups) + 1}",
             "mode": mode, "k": int(k), "branches": [list(b) for b in branches]}
        taken = {bid for grp in self.redundancy_groups for br in grp["branches"] for bid in br}
        if any(bid in taken for br in g["branches"] for bid in br):
            raise ValueError("a block can be in only one redundancy group")
        self.redundancy_groups.append(g)
        self.clean_redundancy_groups()
        if g not in self.redundancy_groups:
            raise ValueError("a redundancy group needs at least two non-empty branches")
        return g

    def clean_redundancy_groups(self) -> None:
        """Keep groups consistent: known blocks only, each block in one branch of one group, at least two
        non-empty branches, 1 <= k <= number of branches, mode active|standby."""
        seen: set[str] = set()
        out = []
        for g in self.redundancy_groups:
            branches = []
            for br in g.get("branches", []):
                ids = [b for b in br if b in self.blocks and b not in seen]
                seen.update(ids)
                if ids:
                    branches.append(ids)
            if len(branches) < 2:
                continue
            g["branches"] = branches
            g["k"] = min(max(int(g.get("k", 1)), 1), len(branches))
            g["mode"] = g.get("mode") if g.get("mode") in ("active", "standby") else "active"
            g.setdefault("id", uuid.uuid4().hex[:8])
            g.setdefault("name", "Redundant group")
            out.append(g)
        self.redundancy_groups = out

    # -- reliability data shared by blocks with the same part number ----------
    def part_peers(self, bid: str) -> list[Block]:
        """Other blocks with the same (non-empty) Part number that haven't opted out via ``rel_own``."""
        mpn = str(self.blocks[bid].get("mpn", "")).strip().casefold()
        if not mpn:
            return []
        return [b for b in self.blocks.values()
                if b.id != bid and not b.get("rel_own", False)
                and str(b.get("mpn", "")).strip().casefold() == mpn]

    def push_part_reliability(self, bid: str) -> int:
        """Copy this block's part-level reliability data onto its peers; returns how many were updated."""
        b = self.blocks[bid]
        if b.get("rel_own", False):
            return 0
        peers = self.part_peers(bid)
        for p in peers:
            for key in PART_REL_KEYS:
                p.params[key] = copy.deepcopy(b.get(key))
        return len(peers)

    def link_part_reliability(self, bid: str) -> int:
        """Bring a block into line with its peers after its Part number changed (or its override was
        cleared): adopt the peers' data if they have any, otherwise share this block's with them.
        Returns the number of blocks changed."""
        b = self.blocks[bid]
        if b.get("rel_own", False):
            return 0
        donor = next((p for p in self.part_peers(bid) if float(p.get("rel_value", 0.0)) > 0), None)
        if donor is None:
            return self.push_part_reliability(bid) if float(b.get("rel_value", 0.0)) > 0 else 0
        for key in PART_REL_KEYS:
            b.params[key] = copy.deepcopy(donor.get(key))
        return 1

    def set_ports(self, bid: str, ports: list[dict]) -> None:
        """Replace a block's port list, dropping connections to ports that vanished."""
        b = self.blocks[bid]
        b.ports = ports
        self.connections = [
            c for c in self.connections
            if not ((c.src == bid and c.src_port >= b.n_out()) or (c.dst == bid and c.dst_port >= b.n_in()))
        ]

    def remove_port(self, bid: str, idx: int) -> None:
        """Delete port ``idx`` and re-index the connections that used higher ports."""
        b = self.blocks[bid]
        if len(b.ports) <= 1 or not (0 <= idx < len(b.ports)):
            raise ValueError("a block needs at least one port")
        b.ports.pop(idx)
        out_side = b.kind in ("source", "regulator")
        new = []
        for c in self.connections:
            if out_side and c.src == bid:
                if c.src_port == idx:
                    continue
                if c.src_port > idx:
                    c = replace(c, src_port=c.src_port - 1)
            elif b.kind == "load" and c.dst == bid:
                if c.dst_port == idx:
                    continue
                if c.dst_port > idx:
                    c = replace(c, dst_port=c.dst_port - 1)
            new.append(c)
        self.connections = new

    def move_port(self, bid: str, idx: int, delta: int) -> None:
        """Swap port ``idx`` with its neighbor (delta=-1 up, +1 down); wires follow the same
        named port (re-indexed), so this only reorders how the block displays/lists its rails."""
        b = self.blocks[bid]
        j = idx + delta
        if not (0 <= idx < len(b.ports)) or not (0 <= j < len(b.ports)):
            return
        b.ports[idx], b.ports[j] = b.ports[j], b.ports[idx]
        out_side = b.kind in ("source", "regulator")
        new = []
        for c in self.connections:
            if out_side and c.src == bid:
                if c.src_port == idx:
                    c = replace(c, src_port=j)
                elif c.src_port == j:
                    c = replace(c, src_port=idx)
            elif b.kind == "load" and c.dst == bid:
                if c.dst_port == idx:
                    c = replace(c, dst_port=j)
                elif c.dst_port == j:
                    c = replace(c, dst_port=idx)
            new.append(c)
        self.connections = new

    # -- connections ---------------------------------------------------------
    def _reaches(self, start: str, target: str) -> bool:
        seen, stack = set(), [start]
        while stack:
            n = stack.pop()
            if n == target:
                return True
            if n in seen:
                continue
            seen.add(n)
            stack.extend(c.dst for c in self.connections if c.src == n)
        return False

    def port_redundancy(self, bid: str, port_idx: int) -> str:
        """How multiple drivers into this input/VIN port should combine (see REDUNDANCY_CHOICES)."""
        b = self.blocks[bid]
        if b.kind == "load":
            return str(b.ports[port_idx].get("redundancy", "single"))
        return str(b.get("vin_redundancy", "single"))

    def connect(self, src: str, src_port: int, dst: str, dst_port: int,
                priority: int = 0, share: float = 1.0) -> Connection:
        if src not in self.blocks or dst not in self.blocks:
            raise ValueError("unknown block")
        if src == dst:
            raise ValueError("cannot connect a block to itself")
        if not (0 <= src_port < self.blocks[src].n_out()):
            raise ValueError("source has no such output port")
        if not (0 <= dst_port < self.blocks[dst].n_in()):
            raise ValueError("destination has no such input port")
        existing = [c for c in self.connections if c.dst == dst and c.dst_port == dst_port]
        if any(c.src == src and c.src_port == src_port for c in existing):
            raise ValueError("that output is already connected to this input")
        if existing and self.port_redundancy(dst, dst_port) == "single":
            raise ValueError("that input is already driven by another output "
                              "(set a redundancy mode on it to allow more than one)")
        if self._reaches(dst, src):
            raise ValueError("connection would create a loop")
        c = Connection(src, src_port, dst, dst_port, priority, share)
        self.connections.append(c)
        return c

    def disconnect(self, conn: Connection) -> None:
        self.connections.remove(conn)

    def set_connection_meta(self, conn: Connection, **kw) -> Connection:
        """Replace ``conn`` in place with an updated copy (priority/share edits from the UI)."""
        i = self.connections.index(conn)
        new = replace(conn, **kw)
        self.connections[i] = new
        return new

    # -- system states (operating modes) --------------------------------------
    def block_state(self, bid: str) -> str:
        """A block's effective On/Idle/Off for the currently active system state, falling back
        to its base State field when that state has no override for this block (or none is
        active)."""
        b = self.blocks[bid]
        active = self.settings.get("active_system_state")
        if active and active in b.state_overrides:
            return str(b.state_overrides[active])
        return str(b.get("state", "on"))

    def set_block_states(self, block_ids, value: str, system_state: str | None = None) -> int:
        """Set several blocks' State at once: the base State field (``system_state`` None), or their
        override for one system state ("base" there clears the override). Returns blocks changed."""
        changed = 0
        for bid in block_ids:
            b = self.blocks[bid]
            if system_state is None:
                if b.params.get("state") != value:
                    b.params["state"] = value
                    changed += 1
            elif value == "base":
                if b.state_overrides.pop(system_state, None) is not None:
                    changed += 1
            elif b.state_overrides.get(system_state) != value:
                b.state_overrides[system_state] = value
                changed += 1
        return changed

    def add_system_state(self, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("system state name cannot be empty")
        if name in self.system_states:
            raise ValueError(f"system state '{name}' already exists")
        self.system_states.append(name)
        return name

    def rename_system_state(self, old: str, new: str) -> str:
        new = new.strip()
        if not new:
            raise ValueError("system state name cannot be empty")
        if old not in self.system_states:
            raise ValueError(f"unknown system state '{old}'")
        if new != old and new in self.system_states:
            raise ValueError(f"system state '{new}' already exists")
        self.system_states[self.system_states.index(old)] = new
        for b in self.blocks.values():
            if old in b.state_overrides:
                b.state_overrides[new] = b.state_overrides.pop(old)
        if self.settings.get("active_system_state") == old:
            self.settings["active_system_state"] = new
        return new

    def remove_system_state(self, name: str) -> None:
        if name in self.system_states:
            self.system_states.remove(name)
        for b in self.blocks.values():
            b.state_overrides.pop(name, None)
        if self.settings.get("active_system_state") == name:
            self.settings["active_system_state"] = None

    # -- persistence ---------------------------------------------------------
    def to_dict(self) -> dict:
        return {"version": SCHEMA_VERSION, "settings": self.settings, "system_states": self.system_states,
                "blocks": [b.to_dict() for b in self.blocks.values()],
                "connections": [c.to_dict() for c in self.connections], "id": self.id,
                "redundancy_groups": self.redundancy_groups, "signal_links": self.signal_links,
                **({"link_suggestions": self.link_suggestions} if self.link_suggestions else {}),
                **({"system": self.system} if self.system else {})}

    @staticmethod
    def from_dict(d: dict) -> "Project":
        p = Project()
        p.settings.update(d.get("settings", {}))
        p.system_states = list(d.get("system_states", []))
        if isinstance(d.get("id"), str) and re.fullmatch(r"[0-9a-f]{32}", d["id"]):
            p.id, p.id_unsaved = d["id"], False  # older files have none: keep the fresh one, saved on next save
        for bd in d.get("blocks", []):
            b = Block.from_dict(bd)
            p.blocks[b.id] = b
        for cd in d.get("connections", []):
            p.connect(cd["src"], cd["src_port"], cd["dst"], cd["dst_port"],
                      int(cd.get("priority", 0)), float(cd.get("share", 1.0)))
        p.redundancy_groups = [dict(g) for g in d.get("redundancy_groups", []) if isinstance(g, dict)]
        p.clean_redundancy_groups()
        p.signal_links = [dict(l) for l in d.get("signal_links", []) if isinstance(l, dict)]
        p.clean_signal_links()
        p.link_suggestions = [dict(x) for x in d.get("link_suggestions", []) if isinstance(x, dict)
                              and x.get("provider") in p.blocks and x.get("dependent") in p.blocks]
        if isinstance(d.get("system"), dict):
            p.system = copy.deepcopy(d["system"])
        return p

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
        self.id_unsaved = False

    @staticmethod
    def load(path: str) -> "Project":
        with open(path, "r", encoding="utf-8") as fh:
            return Project.from_dict(json.load(fh))
