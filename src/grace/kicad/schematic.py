"""Netlist from a KiCad 6-9 schematic (.kicad_sch), computed from the drawing itself - no KiCad needed.

Follows the sheet hierarchy from the root sheet, places every symbol's pins (rotation / mirror),
joins pins, wires, junctions and labels that touch, then merges nets by name: local labels within a
sheet instance, global labels and power symbols everywhere, hierarchical labels to their sheet pins.
Buses are not expanded (a power rail is rarely carried on a bus).
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

from .sexpr import Sym, at, child, children, parse, properties, value

GRID = 100  # point keys in 1/100 mm


@dataclass
class Pin:
    number: str
    name: str
    etype: str  # KiCad electrical type: power_in, power_out, passive, input, output, bidirectional, ...
    net: str = ""


@dataclass
class Component:
    ref: str
    value: str
    lib_id: str
    fields: dict = field(default_factory=dict)
    description: str = ""
    pins: list[Pin] = field(default_factory=list)
    sheet: str = "/"
    dnp: bool = False

    def field(self, *names: str) -> str:
        low = {k.lower(): v for k, v in self.fields.items()}
        for n in names:
            v = low.get(n.lower(), "").strip()
            if v and v != "~":
                return v
        return ""


@dataclass
class Netlist:
    components: dict[str, Component]
    nets: dict[str, list[tuple[str, str]]]  # net name -> [(ref, pin number)]
    warnings: list[str] = field(default_factory=list)
    root: str = ""


# ------------------------------------------------------------------ library symbols
@dataclass
class _LibPin:
    number: str
    name: str
    etype: str
    x: float
    y: float
    hidden: bool


def _lib_pins(libsym, libs_by_name) -> tuple[dict[int, list[_LibPin]], bool]:
    """unit -> pins (unit 0 = pins common to all units) of a lib symbol, and whether it's a power symbol."""
    base = value(libsym, "extends")
    units: dict[int, list[_LibPin]] = {}
    if base and base in libs_by_name:
        units = {u: list(p) for u, p in _lib_pins(libs_by_name[base], libs_by_name)[0].items()}
    is_power = child(libsym, "power") is not None
    for sub in children(libsym, "symbol"):
        m = re.search(r"_(\d+)_(\d+)$", str(sub[1]))
        unit, style = (int(m.group(1)), int(m.group(2))) if m else (0, 1)
        if style not in (0, 1):  # De Morgan alternate body: same pins, skip
            continue
        for p in children(sub, "pin"):
            x, y, _a = at(p)
            name = child(p, "name")
            num = child(p, "number")
            hidden = any(isinstance(t, Sym) and t == "hide" for t in p) or value(p, "hide") == "yes"
            units.setdefault(unit, []).append(_LibPin(str(num[1]) if num else "", str(name[1]) if name else "",
                                                      str(p[1]), x, y, hidden))
    return units, is_power


def place(px: float, py: float, sx: float, sy: float, angle: float, mirror: str | None) -> tuple[float, float]:
    """Schematic position of a lib-symbol point (library Y axis points up, schematic Y points down)."""
    x, y = px, -py
    a = math.radians(angle)
    c, s = round(math.cos(a)), round(math.sin(a))
    x, y = x * c + y * s, -x * s + y * c
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    return sx + x, sy + y


def _key(x: float, y: float) -> tuple[int, int]:
    return int(round(x * GRID)), int(round(y * GRID))


class _UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


# ------------------------------------------------------------------ loading
def load(path: str) -> Netlist:
    """Netlist of a KiCad project (.kicad_pro) or root schematic (.kicad_sch)."""
    if path.endswith(".kicad_pro"):
        path = path[: -len(".kicad_pro")] + ".kicad_sch"
    root_dir = os.path.dirname(os.path.abspath(path))
    cache: dict[str, list] = {}

    def doc(fname: str):
        full = os.path.join(root_dir, fname)
        if full not in cache:
            with open(full, encoding="utf-8") as fh:
                cache[full] = parse(fh.read())
        return cache[full]

    top = doc(os.path.basename(path))
    root_uuid = str(value(top, "uuid", ""))
    # KiCad 6 keeps references in the root's symbol_instances: "/sheet-uuids.../symbol-uuid" -> reference
    v6_refs: dict[str, tuple[str, int]] = {}
    si = child(top, "symbol_instances")
    if si is not None:
        for p in children(si, "path"):
            v6_refs[str(p[1])] = (str(value(p, "reference", "")), int(value(p, "unit", 1) or 1))

    uf = _UF()
    warnings: list[str] = []
    comps: dict[str, Component] = {}
    pin_nodes: list[tuple[tuple, str, _LibPin]] = []  # (node, ref, pin)
    names: dict = {}  # node -> list of (priority, name) - lower priority number wins
    global_names: dict[str, list] = {}
    visited_files: list[str] = []

    def walk(fname: str, sheet_path: str, v6_path: str, inst_name: str, depth: int = 0) -> dict[str, tuple]:
        """Process one sheet instance; returns hierarchical label name -> node, for the parent's sheet pins."""
        if depth > 30:
            warnings.append(f"sheet nesting too deep at {fname} - stopped")
            return {}
        d = doc(fname)
        visited_files.append(fname)
        scope = sheet_path  # node keys are scoped per sheet instance
        libs_by_name = {str(s[1]): s for s in children(child(d, "lib_symbols") or ["lib_symbols"], "symbol")}
        lib_cache: dict[str, tuple] = {}

        def node(x, y):
            return (scope, _key(x, y))

        attach: list[tuple[float, float]] = []  # every point that can sit on a wire

        # wires (bus wires are separate "bus" items and are skipped)
        segs = []
        for w in children(d, "wire"):
            pts = [(float(p[1]), float(p[2])) for p in children(child(w, "pts"), "xy")]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                segs.append((x1, y1, x2, y2))
                uf.union(node(x1, y1), node(x2, y2))
                attach += [(x1, y1), (x2, y2)]
        for j in children(d, "junction"):
            x, y, _ = at(j)
            attach.append((x, y))

        # labels
        local_labels: dict[str, list] = {}
        for lab in children(d, "label"):
            x, y, _ = at(lab)
            attach.append((x, y))
            local_labels.setdefault(str(lab[1]), []).append(node(x, y))
            names.setdefault(node(x, y), []).append((3, f"{inst_name}{lab[1]}"))
        for lab in children(d, "global_label"):
            x, y, _ = at(lab)
            attach.append((x, y))
            global_names.setdefault(str(lab[1]), []).append(node(x, y))
            names.setdefault(node(x, y), []).append((1, str(lab[1])))
        hier: dict[str, tuple] = {}
        for lab in children(d, "hierarchical_label"):
            x, y, _ = at(lab)
            attach.append((x, y))
            n = node(x, y)
            if str(lab[1]) in hier:
                uf.union(n, hier[str(lab[1])])
            hier[str(lab[1])] = n
            names.setdefault(n, []).append((4, f"{inst_name}{lab[1]}"))

        # symbols
        for s in children(d, "symbol"):
            lib_id = str(value(s, "lib_id", ""))
            lib_name = str(value(s, "lib_name", "")) or lib_id
            libsym = libs_by_name.get(lib_name) or libs_by_name.get(lib_id)
            if libsym is None:
                warnings.append(f"{fname}: symbol {lib_id} has no library definition - skipped")
                continue
            if lib_name not in lib_cache:
                lib_cache[lib_name] = _lib_pins(libsym, libs_by_name)
            units, is_power = lib_cache[lib_name]
            props = properties(s)
            unit = int(value(s, "unit", 1) or 1)
            sx, sy, ang = at(s)
            mirror = value(s, "mirror")
            mirror = str(mirror) if mirror is not None else None
            pins = units.get(unit, []) + units.get(0, [])
            if is_power:  # power symbol: its pin joins the global net named by its value
                net_name = props.get("Value", "")
                for p in pins:
                    x, y = place(p.x, p.y, sx, sy, ang, mirror)
                    attach.append((x, y))
                    if net_name and not net_name.upper().startswith("PWR_FLAG"):
                        global_names.setdefault(net_name, []).append(node(x, y))
                        names.setdefault(node(x, y), []).append((0, net_name))
                continue
            ref = props.get("Reference", "?")
            inst = child(s, "instances")
            if inst is not None:
                for proj in children(inst, "project"):
                    for pth in children(proj, "path"):
                        if str(pth[1]) == sheet_path:
                            ref = str(value(pth, "reference", ref))
            elif v6_refs:
                ref = v6_refs.get(f"{v6_path}/{value(s, 'uuid', '')}", (ref, unit))[0]
            if ref.startswith("#"):  # flags, logos etc.
                continue
            if value(s, "in_bom") == "no" and value(s, "on_board") == "no":
                continue
            comp = comps.get(ref)
            if comp is None:
                lib_desc = properties(libsym).get("Description", "") or properties(libsym).get("ki_description", "")
                comp = comps[ref] = Component(ref, props.get("Value", ""), lib_id, dict(props),
                                              props.get("Description", "") or lib_desc, [], inst_name or "/",
                                              value(s, "dnp") == "yes")
            for p in pins:
                x, y = place(p.x, p.y, sx, sy, ang, mirror)
                attach.append((x, y))
                pin_nodes.append((node(x, y), ref, p))

        # child sheets
        for sh in children(d, "sheet"):
            props = properties(sh)
            sub = props.get("Sheetfile") or props.get("Sheet file", "")
            sname = props.get("Sheetname") or props.get("Sheet name", "")
            suuid = str(value(sh, "uuid", ""))
            if not sub or not os.path.isfile(os.path.join(root_dir, sub)):
                warnings.append(f"sheet file {sub!r} not found - skipped")
                continue
            child_labels = walk(sub, f"{sheet_path}/{suuid}", f"{v6_path}/{suuid}", f"{inst_name}{sname}/", depth + 1)
            for sp in children(sh, "pin"):
                x, y, _ = at(sp)
                attach.append((x, y))
                if str(sp[1]) in child_labels:
                    uf.union(node(x, y), child_labels[str(sp[1])])
                else:
                    warnings.append(f"sheet {sname}: pin {sp[1]} has no hierarchical label inside")

        # anything that sits on a wire segment joins it (T-joins, labels and pins placed on a wire)
        horiz: dict[int, list] = {}
        vert: dict[int, list] = {}
        diag = []
        for seg in segs:
            x1, y1, x2, y2 = seg
            if abs(y1 - y2) < 1e-6:
                horiz.setdefault(_key(0, y1)[1], []).append(seg)
            elif abs(x1 - x2) < 1e-6:
                vert.setdefault(_key(x1, 0)[0], []).append(seg)
            else:
                diag.append(seg)
        for x, y in attach:
            kx, ky = _key(x, y)
            for x1, y1, x2, y2 in horiz.get(ky, ()):
                if min(x1, x2) - 0.005 <= x <= max(x1, x2) + 0.005:
                    uf.union(node(x, y), node(x1, y1))
            for x1, y1, x2, y2 in vert.get(kx, ()):
                if min(y1, y2) - 0.005 <= y <= max(y1, y2) + 0.005:
                    uf.union(node(x, y), node(x1, y1))
            for x1, y1, x2, y2 in diag:
                cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
                if abs(cross) < 0.01 and min(x1, x2) - 0.005 <= x <= max(x1, x2) + 0.005 \
                        and min(y1, y2) - 0.005 <= y <= max(y1, y2) + 0.005:
                    uf.union(node(x, y), node(x1, y1))
        for nodes in local_labels.values():
            for n in nodes[1:]:
                uf.union(n, nodes[0])
        return hier

    root_path = f"/{root_uuid}" if root_uuid else "/"
    walk(os.path.basename(path), root_path, "", "/")
    for nodes in global_names.values():
        for n in nodes[1:]:
            uf.union(n, nodes[0])

    # name every net: power symbol > global label > local label > hierarchical label > Net-(REF-PIN)
    best: dict = {}
    for n, lst in names.items():
        r = uf.find(n)
        for cand in lst:
            if r not in best or cand < best[r]:
                best[r] = cand
    nets: dict[str, list[tuple[str, str]]] = {}
    root_name: dict = {}
    for n, ref, p in pin_nodes:
        r = uf.find(n)
        if r not in root_name:
            root_name[r] = best[r][1] if r in best else f"Net-({ref}-Pad{p.number})"
        net = root_name[r]
        comps[ref].pins.append(Pin(p.number, p.name, p.etype, net))
        nets.setdefault(net, []).append((ref, p.number))
    # a net with a single pin and no name is unconnected
    for name in [k for k, v in nets.items() if k.startswith("Net-(") and len(v) == 1]:
        ref, num = nets.pop(name)[0]
        for p in comps[ref].pins:
            if p.number == num and p.net == name:
                p.net = ""
    return Netlist(comps, nets, warnings, os.path.basename(path))
