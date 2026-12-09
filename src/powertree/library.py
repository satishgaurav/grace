"""Starter part templates shown in the parts palette.

IMPORTANT: every number below is an illustrative placeholder, not datasheet data.
Replace Iq, efficiency, current, theta_JA and MTBF/FIT with your real parts.
Users save their own parts (Edit > Save block as library part) to one of two libraries, both kept in
the tool's own folder, ``<PowerReliabilityTool>/library/`` (a JSON list per file, same schema as
``Template`` below: key, category, label, kind, name, params, ports):
* global - ``library/library.json``, in the palette of every project;
* project (local) - ``library/projects/<project id>.json``, only while that project is open. The
  project file stores just its ``id``, so renaming or moving the project keeps its parts.
Set ``POWERTREE_LIBRARY_DIR`` to use a different folder.
"""
from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .model import STATE_FIELDS, Project


@dataclass
class Template:
    key: str
    category: str
    label: str
    kind: str
    name: str
    params: dict = field(default_factory=dict)
    ports: list = field(default_factory=list)
    scope: str = "builtin"  # builtin | global (user's library file, all projects) | project (in the project file)

    def to_dict(self) -> dict:
        return {"key": self.key, "category": self.category, "label": self.label, "kind": self.kind,
                "name": self.name, "params": self.params, "ports": self.ports}


def _rel(mtbf=None, fit=None, **kw):
    d = {"rel_unit": "FIT", "rel_value": fit} if fit is not None else {"rel_unit": "MTBF (h)", "rel_value": mtbf}
    d.update(kw)
    return d


BUILTIN: list[Template] = [
    Template("src_12v", "Sources", "12 V supply", "source", "12V_IN",
             _rel(), [{"name": "12V", "v": 12.0, "imax": 5.0}]),
    Template("src_5v", "Sources", "5 V supply", "source", "5V_IN",
             _rel(), [{"name": "5V", "v": 5.0, "imax": 3.0}]),
    Template("src_batt", "Sources", "Li-ion battery", "source", "BATT",
             _rel(), [{"name": "VBAT", "v": 3.7, "imax": 3.0}]),
    Template("src_28v_unreg", "Sources", "28 V unregulated bus", "source", "28V_BUS",
             _rel(), [{"name": "28V", "regulation": "uncontrolled", "v": 28.0,
                       "v_min": 22.0, "v_typ": 28.0, "v_max": 38.0, "imax": 10.0}]),

    Template("buck", "Regulators", "DC-DC buck", "regulator", "BUCK",
             {"iq": 100e-6, "vin_min": 4.5, "vin_max": 24.0, "imax": 3.0, "theta_ja": 40.0,
              **_rel(fit=40.0, ea=0.7)},
             [{"name": "VOUT", "vout": 3.3, "mode": "switching", "eta": 0.92, "imax": 3.0,
               "eta_curve": "0.01:0.70, 0.1:0.88, 0.5:0.93, 3:0.91"}]),
    Template("boost", "Regulators", "DC-DC boost", "regulator", "BOOST",
             {"iq": 40e-6, "vin_min": 2.7, "vin_max": 5.5, "imax": 2.0, "theta_ja": 45.0,
              **_rel(fit=45.0)},
             [{"name": "VOUT", "vout": 5.0, "mode": "switching", "eta": 0.90, "imax": 2.0}]),
    Template("ldo", "Regulators", "LDO", "regulator", "LDO",
             {"iq": 50e-6, "vin_min": 2.2, "vin_max": 6.0, "imax": 1.0, "theta_ja": 60.0,
              **_rel(fit=25.0)},
             [{"name": "VOUT", "vout": 1.8, "mode": "linear", "dropout": 0.2, "imax": 1.0}]),
    Template("pmic", "Regulators", "Multi-rail PMIC", "regulator", "PMIC",
             {"iq": 150e-6, "vin_min": 2.7, "vin_max": 5.5, "imax": 5.0, "theta_ja": 35.0,
              **_rel(fit=80.0)},
             [{"name": "BUCK1", "vout": 1.2, "mode": "switching", "eta": 0.90, "imax": 2.0},
              {"name": "BUCK2", "vout": 1.8, "mode": "switching", "eta": 0.90, "imax": 2.0},
              {"name": "LDO1", "vout": 3.3, "mode": "linear", "dropout": 0.25, "imax": 0.5}]),
    Template("opamp", "Op-amps", "Op-amp buffer (source/sink)", "regulator", "OPAMP",
             {"iq": 1e-3, "vin_min": 2.7, "vin_max": 36.0, "imax": 0.05, "theta_ja": 200.0,
              **_rel(fit=10.0)},
             [{"name": "VOUT", "vout": 2.5, "mode": "push-pull", "dropout": 1.0, "imax": 0.05, "isink_max": 0.05}]),
    Template("rail_splitter", "Op-amps", "Rail splitter / virtual ground", "regulator", "VGND",
             {"iq": 200e-6, "vin_min": 4.0, "vin_max": 40.0, "imax": 0.02, "theta_ja": 180.0,
              **_rel(fit=8.0)},
             [{"name": "VMID", "vout": 6.0, "mode": "push-pull", "dropout": 1.5, "imax": 0.02, "isink_max": 0.02}]),
    Template("vtt", "Op-amps", "DDR VTT termination (source/sink)", "regulator", "VTT",
             {"iq": 500e-6, "vin_min": 1.1, "vin_max": 3.5, "imax": 3.0, "theta_ja": 50.0,
              **_rel(fit=20.0)},
             [{"name": "VTT", "vout": 0.6, "mode": "push-pull", "dropout": 0.2, "imax": 3.0, "isink_max": 3.0}]),

    Template("lsw", "Series elements", "Load switch", "switch", "LOAD_SW",
             {"ron": 0.04, "iq": 1e-6, "imax": 3.0, "theta_ja": 80.0, **_rel(fit=10.0)}),
    Template("diode", "Series elements", "Schottky / ORing diode", "switch", "DIODE",
             {"vdrop": 0.35, "ron": 0.02, "imax": 5.0, "theta_ja": 60.0, **_rel(fit=8.0)}),

    Template("fpga", "Loads", "FPGA", "load", "FPGA",
             {"theta_ja": 12.0, "tj_max": 100.0, **_rel(fit=150.0, ea=0.7), "data_role": "processor"},
             [{"name": "VCCINT", "vnom": 0.85, "tol": 3, "model": "current", "typ": 2.0, "max": 3.0},
              {"name": "VCCAUX", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.3, "max": 0.45},
              {"name": "VCCO", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.2, "max": 0.4}]),
    Template("nand", "Loads", "NAND flash", "load", "NAND",
             {"theta_ja": 45.0, "tj_max": 85.0, **_rel(fit=20.0, ea=0.7), "data_role": "storage"},
             [{"name": "VCC", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.05, "max": 0.15},
              {"name": "VCCQ", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.03, "max": 0.08}]),
    Template("mcu", "Loads", "MCU", "load", "MCU",
             {"theta_ja": 40.0, "tj_max": 105.0, **_rel(fit=30.0)},
             [{"name": "VDD", "vnom": 3.3, "tol": 10, "model": "current", "typ": 0.03, "max": 0.08}]),
    Template("sensor", "Loads", "Sensor", "load", "SENSOR",
             {"theta_ja": 100.0, **_rel(fit=15.0), "data_role": "producer",
              "data_channels": [{"name": "DATA", "type": "fixed", "rate": 1e6}]},
             [{"name": "VDD", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.002, "max": 0.004}]),
    Template("ddr4", "Loads", "DDR4 SDRAM (x16)", "load", "DDR4",
             {"theta_ja": 30.0, "tj_max": 95.0, **_rel(fit=25.0, ea=0.7), "data_role": "memory",
              "mem_standard": "DDR4", "mem_mts": 2400.0, "mem_width": 16, "mem_burst": 8, "mem_eff": 0.9,
              "mem_access": 2.0, "mem_size": 8.0 * 1024**3},
             [{"name": "VDD", "vnom": 1.2, "tol": 5, "model": "current", "typ": 0.25, "max": 0.45},
              {"name": "VPP", "vnom": 2.5, "tol": 5, "model": "current", "typ": 0.01, "max": 0.02}]),
    Template("termination", "Loads", "Termination network (VDDQ to VTT)", "load", "RTT",
             {"theta_ja": 0.0, "tj_max": 0.0, "in_rel": False},
             [{"name": "VDDQ", "vnom": 1.2, "tol": 5, "model": "current", "typ": 0.2, "max": 0.4},
              {"name": "VTT", "vnom": 0.6, "tol": 5, "model": "current", "typ": -0.2, "max": -0.4}]),
    Template("generic_load", "Loads", "Generic load (constant power)", "load", "LOAD",
             {**_rel(fit=50.0)},
             [{"name": "VIN", "vnom": 5.0, "tol": 10, "model": "power", "typ": 2.0, "max": 3.0}]),

    # data converters and interface parts: on the data path they pass data on (PHY, level shifter), make it
    # (ADC) or take it (DAC); their links say over what (RGMII / SGMII to the PHY, 1000BASE-T beyond it, ...)
    Template("eth_phy", "Data & interfaces", "Ethernet PHY", "load", "ETH_PHY",
             {"theta_ja": 40.0, "tj_max": 105.0, **_rel(fit=20.0), "data_role": "none",
              "function": "Ethernet PHY: the FPGA's MAC (RGMII / SGMII / XFI) to the cable"},
             [{"name": "DVDD", "vnom": 1.0, "tol": 5, "model": "current", "typ": 0.15, "max": 0.25},
              {"name": "AVDD", "vnom": 2.5, "tol": 5, "model": "current", "typ": 0.06, "max": 0.1},
              {"name": "VDDIO", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.02, "max": 0.04}]),
    Template("adc", "Data & interfaces", "ADC", "load", "ADC",
             {"theta_ja": 30.0, "tj_max": 105.0, **_rel(fit=15.0), "data_role": "producer",
              "data_channels": [{"name": "Samples", "type": "samples", "adc_ch": 2, "sps": 125e6, "bits": 14}]},
             [{"name": "AVDD", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.35, "max": 0.45},
              {"name": "DVDD", "vnom": 1.2, "tol": 5, "model": "current", "typ": 0.15, "max": 0.2}]),
    Template("dac", "Data & interfaces", "DAC", "load", "DAC",
             {"theta_ja": 30.0, "tj_max": 105.0, **_rel(fit=15.0), "data_role": "none",
              "function": "DAC: takes samples (the data ends here)"},
             [{"name": "AVDD", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.1, "max": 0.15},
              {"name": "DVDD", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.05, "max": 0.08}]),
    Template("cfg_flash", "Data & interfaces", "Config flash (QSPI NOR)", "load", "CFG_FLASH",
             {"theta_ja": 60.0, "tj_max": 105.0, **_rel(fit=10.0), "data_role": "config",
              "cfg_size": 512.0 * 1024**2, "cfg_images": 2,
              "function": "FPGA configuration memory: golden + update bitstreams, read over Quad SPI"},
             [{"name": "VCC", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.02, "max": 0.04}]),
    Template("level_shifter", "Data & interfaces", "Level shifter", "load", "LVL_SHIFT",
             {"theta_ja": 120.0, **_rel(fit=5.0), "data_role": "none",
              "function": "Level shifter: passes the signals on between two I/O voltages"},
             [{"name": "VCCA", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.001, "max": 0.005},
              {"name": "VCCB", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.001, "max": 0.005}]),
]


# the tool's folder (src/powertree/library.py -> repo root); parts are kept there, not in the home folder
TOOL_DIR = Path(__file__).resolve().parents[2]


def library_dir(base: str | None = None) -> str:
    """Where every saved part lives: ``base`` (tests), else $POWERTREE_LIBRARY_DIR, else <tool folder>/library."""
    return base or os.environ.get("POWERTREE_LIBRARY_DIR") or str(TOOL_DIR / "library")


def global_library_path(base: str | None = None) -> str:
    return os.path.join(library_dir(base), "library.json")


def project_library_path(project: Project, base: str | None = None) -> str:
    return os.path.join(library_dir(base), "projects", f"{project.id}.json")


def _path(scope: str, project: Project | None, base: str | None) -> str:
    if scope == "project":
        if project is None:
            raise ValueError("a project part needs a project")
        return project_library_path(project, base)
    return global_library_path(base)


def _read_parts(path: str, scope: str) -> list[Template]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            items = json.load(fh)
    except (OSError, ValueError):
        return []  # a broken library file must never stop the app starting
    out: list[Template] = []
    for d in items if isinstance(items, list) else []:
        try:
            out.append(Template(d["key"], d.get("category", "User"), d["label"], d["kind"],
                                d.get("name", d["label"]), d.get("params", {}), d.get("ports", []), scope))
        except (KeyError, TypeError):
            continue  # skip one malformed entry rather than lose the whole library
    return out


def _write_parts(parts: list[Template], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump([t.to_dict() for t in parts], fh, indent=2)
    os.replace(tmp, path)  # atomic: a crash mid-write can't corrupt the existing library


def load_global_parts(base: str | None = None) -> list[Template]:
    return _read_parts(global_library_path(base), "global")


def project_parts(project: Project, base: str | None = None) -> list[Template]:
    return _read_parts(project_library_path(project, base), "project")


def load_library(project: Project | None = None, base: str | None = None) -> list[Template]:
    """Built-in parts, then the global library, then (if given) the project's local library."""
    return list(BUILTIN) + load_global_parts(base) + (project_parts(project, base) if project is not None else [])


def part_key(label: str, scope: str = "global") -> str:
    """Global and project parts get different key prefixes, so the same name can exist in both."""
    prefix = "proj_" if scope == "project" else "user_"
    return prefix + (re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_") or "part")


def template_from_block(block, label: str, category: str, scope: str = "global") -> Template:
    """A reusable part from a configured block: its component/electrical/thermal/reliability settings and
    ports. Project-specific things - State, per-system-state overrides, severity, position, size,
    wiring - are left out."""
    skip = {f.key for f in STATE_FIELDS} | {"severity"}  # severity is the block's role in a system
    params = {k: copy.deepcopy(v) for k, v in block.params.items() if k not in skip}
    return Template(part_key(label, scope), category.strip() or "My parts", label.strip(), block.kind, block.name,
                    params, copy.deepcopy(block.ports), scope)


def copy_to_scope(t: Template, scope: str) -> Template:
    return replace(t, key=part_key(t.label, scope), params=copy.deepcopy(t.params),
                   ports=copy.deepcopy(t.ports), scope=scope)


def save_part(t: Template, project: Project | None = None, base: str | None = None) -> bool:
    """Add ``t`` to its scope's library file, replacing a part with the same key. Returns True if one was
    replaced."""
    path = _path(t.scope, project, base)
    parts = _read_parts(path, t.scope)
    replaced = any(p.key == t.key for p in parts)
    _write_parts([p for p in parts if p.key != t.key] + [t], path)
    return replaced


def delete_part(t: Template, project: Project | None = None, base: str | None = None) -> bool:
    if t.scope == "project" and project is None:
        return False
    path = _path(t.scope, project, base)
    parts = _read_parts(path, t.scope)
    keep = [p for p in parts if p.key != t.key]
    if len(keep) == len(parts):
        return False
    _write_parts(keep, path)
    return True


def by_key(lib: list[Template]) -> dict[str, Template]:
    return {t.key: t for t in lib}


def instantiate(project: Project, t: Template, x: float = 0.0, y: float = 0.0):
    """Add a block built from template ``t`` to ``project``; names are made unique."""
    base, n = t.name, 1
    existing = {b.name for b in project.blocks.values()}
    name = base
    while name in existing:
        n += 1
        name = f"{base}_{n}"
    return project.add_block(t.kind, name, copy.deepcopy(t.params),
                             copy.deepcopy(t.ports) if t.ports else None, x, y)
