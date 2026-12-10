"""KiCad's own netlist exports: the XML that Tools > Generate BOM hands to a BOM command (%I), and .net files.

Both carry KiCad's connectivity directly (no geometry), with each pin's function and electrical type
(KiCad 6 and later), so they convert straight to the same Netlist the schematic reader produces.
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET

from .schematic import Component, Netlist, Pin
from .sexpr import child, children, parse, value


def _finish(comps: dict[str, Component], nets: dict[str, list], source: str) -> Netlist:
    for name, nodes in nets.items():
        for ref, num, func, ptype in nodes:
            c = comps.get(ref)
            if c is not None:
                c.pins.append(Pin(num, func or num, ptype or "passive", name))
    return Netlist(comps, {n: [(r, p) for r, p, _f, _t in nodes] for n, nodes in nets.items()}, [], source)


def load_xml(path: str) -> Netlist:
    root = ET.parse(path).getroot()
    source = os.path.basename(root.findtext("design/source", default=path))
    comps: dict[str, Component] = {}
    for comp in root.iter("comp"):
        ref = comp.get("ref", "?")
        fields = {f.get("name", ""): (f.text or "") for f in comp.iter("field")}
        fields.setdefault("Datasheet", comp.findtext("datasheet", default=""))
        lib = comp.find("libsource")
        lib_id = f"{lib.get('lib', '')}:{lib.get('part', '')}" if lib is not None else ""
        desc = comp.findtext("description", default="") or (lib.get("description", "") if lib is not None else "")
        props = {p.get("name") for p in comp.iter("property")}
        comps[ref] = Component(ref, comp.findtext("value", default=""), lib_id, fields, desc, [],
                               dnp="dnp" in props)
    nets: dict[str, list] = {}
    for net in root.iter("net"):
        nets[net.get("name", "")] = [(n.get("ref", ""), n.get("pin", ""), n.get("pinfunction", ""),
                                      n.get("pintype", "")) for n in net.iter("node")]
    return _finish(comps, nets, source)


def load_net(path: str) -> Netlist:
    with open(path, encoding="utf-8") as fh:
        root = parse(fh.read())
    design = child(root, "design")
    source = os.path.basename(str(value(design, "source", path))) if design else os.path.basename(path)
    comps: dict[str, Component] = {}
    for comp in children(child(root, "components") or ["components"], "comp"):
        ref = str(value(comp, "ref", "?"))
        fields = {str(value(f, "name", "")): str(f[2]) if len(f) > 2 and not isinstance(f[2], list) else ""
                  for f in children(child(comp, "fields") or ["fields"], "field")}
        fields.setdefault("Datasheet", str(value(comp, "datasheet", "")))
        lib = child(comp, "libsource")
        lib_id = f"{value(lib, 'lib', '')}:{value(lib, 'part', '')}" if lib else ""
        desc = str(value(comp, "description", "") or (value(lib, "description", "") if lib else ""))
        dnp = any(value(p, "name") == "dnp" for p in children(comp, "property"))
        comps[ref] = Component(ref, str(value(comp, "value", "")), lib_id, fields, desc, [], dnp=dnp)
    nets: dict[str, list] = {}
    for net in children(child(root, "nets") or ["nets"], "net"):
        nets[str(value(net, "name", ""))] = [(str(value(n, "ref", "")), str(value(n, "pin", "")),
                                              str(value(n, "pinfunction", "")), str(value(n, "pintype", "")))
                                             for n in children(net, "node")]
    return _finish(comps, nets, source)
