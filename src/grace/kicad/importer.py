"""Build a power-tree Project from a KiCad schematic.

Recognises, from the netlist (see schematic.py):
* power-path elements that just pass a rail on - inductors, ferrite beads, fuses, jumpers / net ties and
  resistors below 1 ohm (0R links, current shunts) - and merges the nets on either side;
* regulators: a part with a power_out pin, or a switch-node pin (SW/PH/LX) that reaches a rail through
  an inductor, or a regulator description with input and output pins; load switches / eFuses / ideal
  diodes by their description; Schottky ORing diodes between two rails;
* rails: every regulator output, every power-symbol net (except grounds) and every named net with a
  voltage in its name that a part draws power from; a rail nobody drives becomes a source (a connector
  feeding it, or flagged as undriven);
* loads: any other part drawing power from a rail - one input port per rail;
* signal-link suggestions: a clock, reference, enable or reset net from one block's output to another block's
  input (directly or through a small series resistor) - put in ``Project.link_suggestions`` for the user to
  confirm, not added as links.
Voltages come from the rail name (3V3, 1V8, -2V7, 5V, 2.15V...) or, for SET-pin LDOs (LT3042/45/93/94),
from the SET resistor. Currents, efficiencies and reliability data are not in a schematic: they are left
at the defaults (or taken from a library part with the same part number) and listed in the report.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from ..model import Project
from .schematic import Component, Netlist, load

GND_RE = re.compile(r"^(/.*/)?([ADPSCEM]?GND\w*|\w*_GND|GND_\w*|VSS\w*|AVSS|DVSS|0V|EARTH|CHASSIS|PE|SGND)$", re.I)
SW_PIN = re.compile(r"^(SW|PH|LX|SWN|SWP)(_?\d+)?$", re.I)
VIN_PIN = re.compile(r"^(P?VIN|V?IN|VI|PVDD|VCCIN|VIN[A-Z0-9_]*|IN_?\d+|PVIN_?\d+|VIN_?\d+)$", re.I)
VOUT_PIN = re.compile(r"^(V?OUT\d*|VO|OUT_?\d+|VOUT_?\d+|OUTS?)$", re.I)
SUPPLY_PIN = re.compile(r"^(A|D|P|IO)?(VCC|VDD|VIN|VBAT|VSUP|V\+|VS|VCCIO|VDDIO)\w*$", re.I)
SWITCH_WORDS = ("load switch", "efuse", "e-fuse", "power switch", "ideal diode", "hot swap", "hot-swap", "power mux",
                "high-side switch", "high side switch")
REGULATOR_WORDS = ("regulator", "ldo", "dc-dc", "dc/dc", "buck", "boost", "converter", "charge pump", "pmic",
                   "power module", "point-of-load")
LINEAR_WORDS = ("ldo", "linear", "low dropout", "low-dropout")
SET_PIN_LDOS = {"LT3041": 50e-6, "LT3042": 100e-6, "LT3045": 100e-6, "LT3093": -100e-6, "LT3094": -100e-6}
CONNECTOR_REF = re.compile(r"^(J|P|CN|X|CON)\d", re.I)
# signal links: which nets make a block depend on another one, by pin or net name
LINK_CLASSES = (  # (label, name pattern) - first match wins
    ("CLK", re.compile(r"(CLK|CLOCK|XIN|XI|XTAL\w*|OSC\w*|MCLK|SYSCLK|REFCLK\w*|EXTCLK|CLKIN\w*)", re.I)),
    ("REF", re.compile(r"(V?REF\w*|REFIN|REFOUT|VREF[PN+-]?)", re.I)),
    ("EN", re.compile(r"(N?EN|ENABLE|N?SHDN|SHUTDOWN|RUN|ON|N?CE|PWR_?EN|EN_?\w+|\w+_EN|PG|PGOOD|POWER_?GOOD)", re.I)),
    ("RST", re.compile(r"(N?RST|N?RESET|RESET_?N|RST_?N|POR|N?MR)", re.I)),
)
DRIVER_TYPES = ("output", "power_out", "tri_state", "open_collector", "open_emitter")
OSC_WORDS = ("oscillator", "xo", "tcxo", "ocxo", "vcxo", "mems osc", "clock generator", "clock buffer")


def net_voltage(name: str) -> float | None:
    """Voltage in a rail name: 3V3 -> 3.3, -2V7_SEN -> -2.7, VDD_1V8 -> 1.8, +5V -> 5, 2.15V -> 2.15, P0V85 -> 0.85."""
    base = name.rsplit("/", 1)[-1].upper()
    for tok in re.split(r"[_\s]", base):
        m = re.fullmatch(r"([+-]|N|P|M)?(\d+)V(\d+)", tok) or re.fullmatch(r"([+-]|N|M)?(\d+(?:\.\d+)?)V", tok)
        if not m:
            m = re.search(r"([+-])?(\d+)V(\d+)$", tok) or re.search(r"([+-])?(\d+(?:\.\d+)?)V$", tok)
        if m:
            sign = -1.0 if m.group(1) in ("-", "N", "M") else 1.0
            if m.lastindex and m.lastindex >= 3 and m.group(3) is not None:
                return sign * float(f"{m.group(2)}.{m.group(3)}")
            return sign * float(m.group(2))
    return None


def parse_resistance(value: str) -> float | None:
    """'24.9k', '4k99', '10kR', '20mR', '39R', '2R2', '0R', '1M', '100', '0 Ohm' -> ohms."""
    v = value.strip().replace("Ω", "R").replace("ohm", "R").replace("Ohm", "R").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mRkKM]?)(\d*)R?", v)
    if not m:
        return None
    num, mult, frac = m.groups()
    scale = {"m": 1e-3, "R": 1.0, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6}[mult]
    if frac:
        num = f"{num}.{frac}" if "." not in num else num
    return float(num) * scale


@dataclass
class ImportReport:
    source: str
    regulators: list[str] = field(default_factory=list)
    switches: list[str] = field(default_factory=list)
    loads: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)  # power-path parts treated as straight-through
    warnings: list[str] = field(default_factory=list)
    from_library: list[str] = field(default_factory=list)
    lookup_candidates: list[str] = field(default_factory=list)  # part numbers without library data
    link_suggestions: list[str] = field(default_factory=list)  # suggested signal links, as text

    def summary(self) -> str:
        return (f"{len(self.regulators)} regulators, {len(self.switches)} switches, {len(self.loads)} loads, "
                f"{len(self.sources)} sources; {len(self.merged)} inductors/ferrites/shunts/0R links passed through")


class _UF(dict):
    def find(self, a):
        self.setdefault(a, a)
        while self[a] != a:
            self[a] = self[self[a]]
            a = self[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self[ra] = rb


def _text(c: Component) -> str:
    return f"{c.lib_id} {c.value} {c.description}".lower()


def _is_bridge(c: Component) -> bool:
    if len({p.number for p in c.pins}) != 2:
        return False
    ref, t = c.ref.upper(), _text(c)
    if re.match(r"^(JP|SJ)\d", ref) or "jumper" in t:  # a jumper only connects when it's fitted / bridged
        return "open" not in t or any(w in t for w in ("bridged", "closed"))
    if re.match(r"^(L|FB|FL|F|NT)\d", ref) or any(w in t for w in ("inductor", "ferrite", "fuse", "net tie", "polyfuse")):
        return not re.match(r"^(LED|LD)\d", ref)
    if re.match(r"^R\d", ref):
        r = parse_resistance(c.value)
        return r is not None and r < 1.0
    return False


def _is_passive(c: Component) -> bool:
    return bool(re.match(r"^(R|C|L|FB|D|LED|TP|MH|H|Y|X|FID|G|SW|BT|Q|K|RV|NT|JP)\d", c.ref.upper()))


def _mpn(c: Component) -> str:
    v = c.field("MPN", "Manufacturer_Part_Number", "Manufacturer Part Number", "Mfr. No", "Mfr Part Number",
                "Part Number", "PN", "MFR_PN", "Manf#")
    if v:
        return v
    val = c.value.strip()
    return "" if val in ("", "~") or " " in val else val


def build_project(nl: Netlist, library=None) -> tuple[Project, ImportReport]:
    """Power tree from a netlist. ``library``: templates (from library.load_library) to take part data from."""
    rep = ImportReport(nl.root)
    comps = {r: c for r, c in nl.components.items() if not c.dnp}
    is_gnd = lambda n: not n or bool(GND_RE.match(n.rsplit("/", 1)[-1] if n.count("/") > 1 else n.lstrip("/")))

    # 1. pass-through power-path parts merge nets
    uf = _UF()
    for c in comps.values():
        nets = {p.net for p in c.pins if p.net}
        if _is_bridge(c) and len(nets) == 2 and not any(is_gnd(n) for n in nets):
            a, b = sorted(nets)
            uf.union(a, b)
            rep.merged.append(f"{c.ref} {c.value}")
    rail = lambda n: uf.find(n) if n else ""

    def rail_name(r: str) -> str:
        """Best display name for a merged rail: a named net over Net-(...), voltage-bearing over not; without
        KiCad's sheet-path prefix on local labels (/Sheet/VOUT -> VOUT)."""
        group = [n for n in nl.nets if rail(n) == r] or [r]
        best = min(group, key=lambda n: (n.startswith("Net-("), net_voltage(n) is None, n.startswith("/"), len(n)))
        return best if best.startswith("Net-(") else best.rsplit("/", 1)[-1]

    # 2. regulators, switches, ORing diodes
    reg_out: dict[str, list[str]] = {}  # ref -> output rails
    reg_in: dict[str, str] = {}
    kind: dict[str, str] = {}
    mode: dict[str, str] = {}
    for c in comps.values():
        if _is_bridge(c):
            continue
        t = _text(c)
        nonpass = [p for p in c.pins if p.net and not is_gnd(p.net)]
        outs = sorted({rail(p.net) for p in nonpass if p.etype == "power_out"})
        sw_rails = sorted({rail(p.net) for p in nonpass if SW_PIN.match(p.name)})
        named_out = sorted({rail(p.net) for p in nonpass if VOUT_PIN.match(p.name)})
        vin_nets = [rail(p.net) for p in nonpass if VIN_PIN.match(p.name)]
        is_reg_text = any(w in t for w in REGULATOR_WORDS)
        is_sw_text = any(w in t for w in SWITCH_WORDS)
        if not outs:
            if sw_rails and any(not r.startswith("Net-(") or any(not n.startswith("Net-(") for n in nl.nets
                                                                 if rail(n) == r) for r in sw_rails):
                outs = [r for r in sw_rails if any(not n.startswith("Net-(") for n in nl.nets if rail(n) == r)]
            elif (is_reg_text or is_sw_text) and named_out and vin_nets:
                outs = named_out
        if not outs or c.ref.upper().startswith(("J", "P", "CN")) and not (is_reg_text or is_sw_text):
            continue
        if not vin_nets:
            vin_nets = [rail(p.net) for p in nonpass if p.etype == "power_in" and rail(p.net) not in outs]
        vin_nets = [v for v in vin_nets if v not in outs]
        if not vin_nets:
            rep.warnings.append(f"{c.ref} {c.value}: drives {', '.join(rail_name(o) for o in outs)} but no input rail "
                                "found - left out")
            continue
        reg_in[c.ref] = max(set(vin_nets), key=vin_nets.count)
        reg_out[c.ref] = outs
        kind[c.ref] = "switch" if is_sw_text and not is_reg_text else "regulator"
        if kind[c.ref] == "switch" and len(outs) > 1:
            kind[c.ref] = "regulator"
        mode[c.ref] = "switching" if (sw_rails or "switching" in t or "buck" in t or "boost" in t) and \
            not any(w in t for w in LINEAR_WORDS) else "linear"
    def feeds_power(net: str) -> bool:
        """Some regulator or IC takes its supply from this net."""
        return any(ref in comps and not _is_passive(comps[ref]) and any(
            p.net == net and (p.etype == "power_in" or VIN_PIN.match(p.name) or SUPPLY_PIN.match(p.name))
            for p in comps[ref].pins) for ref, _n in nl.nets.get(net, []))

    for c in comps.values():  # series / ORing diodes on a power path: anode on a rail, cathode feeding power
        if not re.match(r"^D\d", c.ref.upper()) or len(c.pins) != 2:
            continue
        a = next((p for p in c.pins if p.name.upper() in ("A", "ANODE")), None)
        k = next((p for p in c.pins if p.name.upper() in ("K", "CATHODE")), None)
        if not (a and k and a.net and k.net) or is_gnd(a.net) or is_gnd(k.net) or rail(a.net) == rail(k.net):
            continue
        anode_is_rail = not a.net.startswith("Net-(") or any(CONNECTOR_REF.match(r) for r, _n in nl.nets.get(a.net, []))
        if anode_is_rail and (feeds_power(k.net) or not k.net.startswith("Net-(")):
            reg_in[c.ref], reg_out[c.ref], kind[c.ref] = rail(a.net), [rail(k.net)], "switch"
            rep.warnings.append(f"{c.ref} {c.value}: diode in the power path ({rail_name(rail(a.net))} -> "
                                f"{rail_name(rail(k.net))}) - set its forward drop")

    # 2b. a rail driven by an IC output through a small series resistor (op-amp buffered reference): that IC
    # supplies it, powered from the rail its own supply pin reaches (directly or through a small resistor)
    def via_small_r(net: str, limit: float = 100.0) -> list[tuple[str, str]]:
        out = []
        for ref, _num in nl.nets.get(net, []):
            rc = comps.get(ref)
            if rc is None or not re.match(r"^R\d", ref.upper()) or len({p.net for p in rc.pins}) != 2:
                continue
            val = parse_resistance(rc.value)
            if val is not None and val <= limit:
                out.append((ref, next(p.net for p in rc.pins if p.net != net)))
        return out
    named_power_rails = {rail(p.net) for c in comps.values() for p in c.pins
                         if p.etype == "power_in" and p.net and not is_gnd(p.net) and not p.net.startswith("Net-(")}
    for r in sorted(named_power_rails - {o for outs in reg_out.values() for o in outs}):
        for rref, mid in via_small_r(r):
            drv = [(ref, pin) for ref, pin in nl.nets.get(mid, []) if ref in comps and ref not in reg_out
                   and any(p.number == pin and p.etype in ("output", "power_out") for p in comps[ref].pins)]
            if len(drv) != 1:
                continue
            dref = drv[0][0]
            sup = [p.net for p in comps[dref].pins if p.etype == "power_in" and p.net and not is_gnd(p.net)]
            sup_rail = ""
            for n in sup:
                if rail(n) in named_power_rails or not n.startswith("Net-("):
                    sup_rail = rail(n)
                else:
                    sup_rail = next((rail(o) for _ref, o in via_small_r(n) if not o.startswith("Net-(")), "")
                if sup_rail:
                    break
            if sup_rail and sup_rail != r:
                reg_in[dref], reg_out[dref], kind[dref], mode[dref] = sup_rail, [r], "regulator", "linear"
                rep.warnings.append(f"{rail_name(r)}: driven by {dref} {comps[dref].value} output through {rref} "
                                    f"{comps[rref].value} (buffered supply) - check")
                break

    # 3. rails
    driven = {r: [] for outs in reg_out.values() for r in outs}
    for ref, outs in reg_out.items():
        for r in outs:
            driven[r].append(ref)
    rails = set(driven) | set(reg_in.values())
    power_symbol_nets = {n for n in nl.nets if not n.startswith(("Net-(", "/")) and not is_gnd(n)}
    for c in comps.values():
        for p in c.pins:
            if p.net and not is_gnd(p.net) and p.etype == "power_in" and not p.net.startswith("Net-(") \
                    and (net_voltage(p.net) is not None or p.net in power_symbol_nets or rail(p.net) in rails):
                rails.add(rail(p.net))

    # 4. loads: anything else drawing from a rail
    load_rails: dict[str, list[str]] = {}
    for c in comps.values():
        if c.ref in reg_out or _is_bridge(c) or (_is_passive(c) and len(c.pins) <= 3) or CONNECTOR_REF.match(c.ref):
            continue
        rs = []
        for p in c.pins:
            r = rail(p.net)
            if r in rails and (p.etype == "power_in" or SUPPLY_PIN.match(p.name)) and r not in rs:
                rs.append(r)
        if rs:
            load_rails[c.ref] = rs

    # 5. sources for rails nobody drives
    source_of: dict[str, str] = {}
    for r in sorted(rails):
        if driven.get(r):
            continue
        conns = sorted({ref for n in nl.nets if rail(n) == r for ref, _ in nl.nets[n] if CONNECTOR_REF.match(ref)})
        source_of[r] = conns[0] if conns else ""

    # -- build the project
    p = Project()
    p.settings["imported_from"] = nl.root
    voltage: dict[str, float | None] = {r: _rail_voltage(r, nl, rail) for r in rails}
    for ref in reg_out:
        _set_pin_vout(comps[ref], comps, nl, rail, reg_out[ref], voltage, rep)
    used: set[str] = set()

    def unique(base: str) -> str:
        name, i = base, 1
        while name in used:
            i += 1
            name = f"{base}_{i}"
        used.add(name)
        return name

    block_of: dict[str, str] = {}  # ref / "src:rail" -> block id
    port_of: dict[tuple[str, str], int] = {}  # (block id, rail) -> output port / load input port
    for r, conn in source_of.items():
        v = voltage.get(r)
        name = unique(f"{rail_name(r)} ({conn})" if conn else rail_name(r))
        b = p.add_block("source", name, {"in_rel": False}, [{"name": rail_name(r), "v": v if v is not None else 0.0}])
        block_of[f"src:{r}"] = b.id
        port_of[(b.id, r)] = 0
        rep.sources.append(name)
        if not conn:
            similar = sorted(rail_name(o) for o in driven if v is not None and voltage.get(o) is not None
                             and abs(voltage[o] - v) < 1e-6)
            hint = f" - same voltage as {', '.join(similar[:3])}: a label mismatch?" if similar else ""
            rep.warnings.append(f"{rail_name(r)}: no regulator or connector drives it (charge pump, discrete or off-sheet "
                                f"supply?) - added as a source; wire up its real supply{hint}")
        if v is None:
            rep.warnings.append(f"{rail_name(r)}: voltage unknown - set the source voltage")
    lib = library_index(library)

    for ref in sorted(reg_out, key=_natural):
        c = comps[ref]
        k = kind[ref]
        outs = reg_out[ref]
        name = unique(rail_name(outs[0]) if len(outs) == 1 and k == "regulator" else f"{ref} {c.value}".strip())
        params = _component_params(c)
        ports = []
        if k == "regulator":
            for r in outs:
                v = voltage.get(r)
                ports.append({"name": rail_name(r), "vout": v if v is not None else 0.0, "mode": mode.get(ref, "linear")})
                if v is None:
                    rep.warnings.append(f"{name}: output {rail_name(r)} voltage unknown - set Vout")
        b = p.add_block(k, name, params, ports or None)
        _apply_library(b, lib, rep)
        block_of[ref] = b.id
        for i, r in enumerate(outs):
            port_of[(b.id, r)] = i if k == "regulator" else 0
        (rep.regulators if k == "regulator" else rep.switches).append(f"{name} ({ref} {c.value})")

    for ref in sorted(load_rails, key=_natural):
        c = comps[ref]
        short = c.value if c.value not in ("", "~") else c.lib_id.split(":")[-1]
        name = unique(f"{ref} {short}".strip())
        ports = []
        for r in load_rails[ref]:
            v = voltage.get(r)
            ports.append({"name": rail_name(r), "vnom": v if v is not None else 0.0, "tol": 5, "model": "current",
                          "typ": 0.0, "max": 0.0})
        b = p.add_block("load", name, _component_params(c), ports)
        _apply_library(b, lib, rep)
        block_of[ref] = b.id
        for i, r in enumerate(load_rails[ref]):
            port_of[(b.id, r)] = i
        rep.loads.append(name)

    # -- wiring: every driver of a rail to every consumer on it
    drivers: dict[str, list[str]] = defaultdict(list)
    for ref, outs in reg_out.items():
        for r in outs:
            drivers[r].append(block_of[ref])
    for r in source_of:
        drivers[r].append(block_of[f"src:{r}"])
    consumers: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for ref, r in reg_in.items():
        if ref in block_of:
            consumers[r].append((block_of[ref], 0))
    for ref, rs in load_rails.items():
        for i, r in enumerate(rs):
            consumers[r].append((block_of[ref], i))
    for r, cons in consumers.items():
        srcs = drivers.get(r, [])
        if len(srcs) > 1:
            rep.warnings.append(f"{rail_name(r)}: driven by {len(srcs)} blocks - set the input redundancy mode")
        for dst, dport in cons:
            for src in srcs:
                if src != dst:
                    try:
                        p.connect(src, port_of[(src, r)], dst, dport)
                    except ValueError as exc:
                        rep.warnings.append(f"{rail_name(r)}: could not wire {p.blocks[src].name} -> "
                                            f"{p.blocks[dst].name} ({exc})")
    n_loads_no_current = sum(1 for ref in load_rails if not p.blocks[block_of[ref]].ports[0].get("typ"))
    if n_loads_no_current:
        rep.warnings.append(f"{n_loads_no_current} loads have no current yet - enter typ/max per rail (or look the "
                            "parts up online)")
    p.link_suggestions = _suggest_links(nl, comps, block_of, rails, rail, is_gnd, p)
    rep.link_suggestions = [f"{x['label']}: {p.blocks[x['dependent']].name} needs {p.blocks[x['provider']].name} "
                            f"({x['why']})" for x in p.link_suggestions]
    _layout(p)
    rep.lookup_candidates = sorted({str(b.get("mpn")) for b in p.blocks.values()
                                    if b.kind != "source" and b.get("mpn") and not float(b.get("rel_value") or 0)})
    rep.warnings = list(dict.fromkeys(nl.warnings + rep.warnings))
    return p, rep


def import_schematic(path: str, library=None) -> tuple[Project, ImportReport]:
    """From a .kicad_pro / root .kicad_sch, or a KiCad netlist export (.xml from Generate BOM, or .net)."""
    from .netlist_file import load_net, load_xml
    low = path.lower()
    nl = load_xml(path) if low.endswith(".xml") else load_net(path) if low.endswith(".net") else load(path)
    return build_project(nl, library)


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def _component_params(c: Component) -> dict:
    ds = c.field("Datasheet")
    return {"mpn": _mpn(c), "manufacturer": c.field("Manufacturer", "Manufacturer_Name", "MFR", "Mfr", "Manufacturer Name"),
            "datasheet_url": ds if ds.startswith("http") else "", "ref": c.ref}


def library_index(templates) -> dict:
    """(part number, kind) -> saved (global/project) library part."""
    lib = {}
    for t in templates or []:
        mpn = str(t.params.get("mpn", "")).strip().casefold()
        if mpn and t.scope != "builtin":
            lib.setdefault((mpn, t.kind), t)
    return lib


def apply_library(project: Project, templates) -> list[str]:
    """Fill every block that has a saved library part with the same part number (e.g. after an online lookup)."""
    rep = ImportReport("")
    lib = library_index(templates)
    for b in project.blocks.values():
        if b.kind != "source":
            _apply_library(b, lib, rep)
    return rep.from_library


def _apply_library(b, lib: dict, rep: ImportReport) -> None:
    """Take electrical/thermal/reliability data from a saved library part with the same part number; the
    schematic's own reference, part number and ports (rails) stay."""
    t = lib.get((str(b.get("mpn", "")).strip().casefold(), b.kind))
    if t is None:
        return
    for k, v in t.params.items():
        if k in ("ref", "state", "mpn"):
            continue
        if k in ("manufacturer", "datasheet_url") and b.params.get(k):
            continue
        b.params[k] = v
    if b.kind == "regulator" and t.ports:  # per-output efficiency/dropout/limit come from the part; Vout stays
        for port, tp in zip(b.ports, t.ports):
            for k in ("mode", "eta", "eta_curve", "dropout", "imax", "isink_max"):
                if k in tp:
                    port[k] = tp[k]
    rep.from_library.append(f"{b.name} <- {t.label}")


def _link_class(*names: str) -> str:
    for label, pat in LINK_CLASSES:
        for n in names:
            for tok in re.split(r"[/\s.]", n.rsplit("/", 1)[-1]):
                if tok and pat.fullmatch(tok.lstrip("~{}").rstrip("}")):
                    return label
    return ""


def _suggest_links(nl: Netlist, comps, block_of: dict, rails: set, rail, is_gnd, p: Project) -> list[dict]:
    """Signal-link suggestions: a non-power net that runs from one block's output (or an oscillator's) to
    another block's input and is a clock, reference, enable or reset by its pin / net name. A series resistor
    up to 100 ohm (clock damping, 0R option, LVDS termination) or a capacitor between two signal nets (AC
    coupling) joins the nets on either side."""
    sig = _UF()
    for c in comps.values():
        nets = {q.net for q in c.pins if q.net}
        if len(nets) != 2 or any(is_gnd(n) or rail(n) in rails for n in nets):
            continue
        val = parse_resistance(c.value) if re.match(r"^R\d", c.ref.upper()) else None
        if (val is not None and val <= 100) or re.match(r"^C\d", c.ref.upper()):
            sig.union(*sorted(nets))
    groups: dict[str, list[str]] = defaultdict(list)
    for n in nl.nets:
        if n and not is_gnd(n) and rail(n) not in rails:
            groups[sig.find(n)].append(n)
    found: dict[tuple[str, str], dict] = {}
    for nets in groups.values():
        pins = [(ref, q) for n in nets for ref, num in nl.nets[n] if ref in block_of and ref in comps
                for q in comps[ref].pins if q.number == num]
        is_osc = lambda ref: any(w in _text(comps[ref]) for w in OSC_WORDS) or re.match(r"^(OSC|XO|Y|X)\d", ref, re.I)
        drivers = {ref for ref, q in pins if q.etype in DRIVER_TYPES}
        if not drivers:  # untyped (passive) pins: an oscillator's output still drives the net
            drivers = {ref for ref, q in pins if is_osc(ref) and re.search(r"OUT|CLK", q.name, re.I)}
        if len(drivers) != 1:
            continue  # nothing drives it, or a shared bus / several drivers: no single provider
        prov = next(iter(drivers))
        for ref, q in pins:
            if ref == prov or q.etype in DRIVER_TYPES or q.etype == "power_in":
                continue
            pin_name = lambda pn: pn.name if pn.name not in ("", "~") else f"pin {pn.number}"
            drv_pin = pin_name(next((d for r2, d in pins if r2 == prov and d.etype in DRIVER_TYPES),
                                    next(d for r2, d in pins if r2 == prov)))
            label = "CLK" if is_osc(prov) else _link_class(q.name, *nets)
            if not label:
                continue
            dep, pv = block_of[ref], block_of[prov]
            name = min(nets, key=lambda n: (n.startswith("Net-("), len(n))).rsplit("/", 1)[-1]
            found.setdefault((pv, dep), {"provider": pv, "dependent": dep, "label": label,
                                         "why": f"{prov} {drv_pin} -> {ref} {pin_name(q)} on {name}"})
    return [x for x in found.values() if x["provider"] != x["dependent"]]


def _rail_voltage(r: str, nl: Netlist, rail) -> float | None:
    for n in sorted((n for n in nl.nets if rail(n) == r), key=lambda n: n.startswith("Net-(")):
        v = net_voltage(n)
        if v is not None:
            return v
    return None


def _set_pin_vout(c: Component, comps, nl: Netlist, rail, outs, voltage, rep: ImportReport) -> None:
    """Vout = I_SET x R_SET for SET-pin LDOs whose output rail name doesn't give the voltage."""
    fam = next((f for f in SET_PIN_LDOS if (c.value + c.lib_id).upper().find(f) >= 0), None)
    if len(outs) != 1 or voltage.get(outs[0]) is not None:
        return
    if fam is None:
        _divider_hint(c, comps, nl, rail, outs[0], rep)
        return
    set_net = next((p.net for p in c.pins if p.name.upper() == "SET" and p.net), "")
    if not set_net:
        return
    rs = []
    for ref, _num in nl.nets.get(set_net, []):
        rc = comps.get(ref)
        if rc is None or not re.match(r"^R\d", ref.upper()) or len(rc.pins) != 2:
            continue
        other = next((p.net for p in rc.pins if p.net != set_net), "")
        val = parse_resistance(rc.value)
        if val and (GND_RE.match(other or "") or rail(other) == outs[0]):
            rs.append(val)
    if not rs:
        return
    r_set = 1.0 / sum(1.0 / r for r in rs)
    v = round(SET_PIN_LDOS[fam] * r_set, 3)
    voltage[outs[0]] = v
    rep.warnings.append(f"{c.ref} {c.value}: Vout {v:g} V from R_SET {r_set:g} ohm x {SET_PIN_LDOS[fam] * 1e6:g} uA - verify")


def _divider_hint(c: Component, comps, nl: Netlist, rail, out: str, rep: ImportReport) -> None:
    """For an ADJ/FB-pin regulator: report 1 + Rtop/Rbot so Vout = Vref x ratio needs only Vref from the datasheet."""
    fb = next((p.net for p in c.pins if re.match(r"^(ADJ|FB|VFB|VSENSE|SENSE)$", p.name, re.I) and p.net), "")
    if not fb:
        return
    top = bot = None
    for ref, _num in nl.nets.get(fb, []):
        rc = comps.get(ref)
        if rc is None or not re.match(r"^R\d", ref.upper()) or len(rc.pins) != 2:
            continue
        other = next((p.net for p in rc.pins if p.net != fb), "")
        val = parse_resistance(rc.value)
        if val and rail(other) == out:
            top = val
        elif val and GND_RE.match(other or ""):
            bot = val
    if top and bot:
        rep.warnings.append(f"{c.ref} {c.value}: feedback divider {top:g}/{bot:g} ohm -> "
                            f"Vout = Vref x {1 + top / bot:.4g}; set Vout from the datasheet's reference voltage")


def _layout(p: Project) -> None:
    """Columns by depth from the sources, rows stacked by block height."""
    depth: dict[str, int] = {bid: 0 for bid in p.blocks}
    for _ in range(len(p.blocks)):
        changed = False
        for c in p.connections:
            if depth[c.dst] < depth[c.src] + 1 <= len(p.blocks):
                depth[c.dst] = depth[c.src] + 1
                changed = True
        if not changed:
            break
    for bid, b in p.blocks.items():  # loads in the last column
        if b.kind == "load":
            depth[bid] = max(depth.values())
    y_next: dict[int, float] = defaultdict(float)
    for bid in sorted(p.blocks, key=lambda b: (depth[b], _natural(p.blocks[b].name))):
        b = p.blocks[bid]
        rows = max(b.n_in(), b.n_out(), 1)
        b.x, b.y = depth[bid] * 360.0, y_next[depth[bid]]
        y_next[depth[bid]] += 26 + rows * 20 + 38 + 40


def main(argv=None) -> int:
    import argparse
    from ..library import load_library
    ap = argparse.ArgumentParser(description="Build a power-tree project from a KiCad schematic.")
    ap.add_argument("schematic", help=".kicad_pro or root .kicad_sch")
    ap.add_argument("-o", "--out", help="write the project JSON here")
    ns = ap.parse_args(argv)
    proj, rep = import_schematic(ns.schematic, load_library())
    print(rep.summary())
    for w in rep.warnings:
        print("  check:", w)
    for x in rep.link_suggestions:
        print("  suggested signal link:", x)
    if ns.out:
        proj.save(ns.out)
        print(f"saved {ns.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
