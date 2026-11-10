"""Starter part templates shown in the GUI palette.

IMPORTANT: every number below is an illustrative placeholder, not datasheet data.
Replace Iq, efficiency, current, theta_JA and MTBF/FIT with your real parts.
Users can add their own templates in ``~/.powertree/library.json`` (same schema
as ``Template`` below: key, category, label, kind, name, params, ports).
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field

from .model import Project


@dataclass
class Template:
    key: str
    category: str
    label: str
    kind: str
    name: str
    params: dict = field(default_factory=dict)
    ports: list = field(default_factory=list)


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
    Template("lsw", "Series elements", "Load switch", "switch", "LOAD_SW",
             {"ron": 0.04, "iq": 1e-6, "imax": 3.0, "theta_ja": 80.0, **_rel(fit=10.0)}),
    Template("diode", "Series elements", "Schottky / ORing diode", "switch", "DIODE",
             {"vdrop": 0.35, "ron": 0.02, "imax": 5.0, "theta_ja": 60.0, **_rel(fit=8.0)}),

    Template("fpga", "Loads", "FPGA", "load", "FPGA",
             {"theta_ja": 12.0, "tj_max": 100.0, **_rel(fit=150.0, ea=0.7)},
             [{"name": "VCCINT", "vnom": 0.85, "tol": 3, "model": "current", "typ": 2.0, "max": 3.0},
              {"name": "VCCAUX", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.3, "max": 0.45},
              {"name": "VCCO", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.2, "max": 0.4}]),
    Template("nand", "Loads", "NAND flash", "load", "NAND",
             {"theta_ja": 45.0, "tj_max": 85.0, **_rel(fit=20.0, ea=0.7)},
             [{"name": "VCC", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.05, "max": 0.15},
              {"name": "VCCQ", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.03, "max": 0.08}]),
    Template("mcu", "Loads", "MCU", "load", "MCU",
             {"theta_ja": 40.0, "tj_max": 105.0, **_rel(fit=30.0)},
             [{"name": "VDD", "vnom": 3.3, "tol": 10, "model": "current", "typ": 0.03, "max": 0.08}]),
    Template("sensor", "Loads", "Sensor", "load", "SENSOR",
             {"theta_ja": 100.0, **_rel(fit=15.0)},
             [{"name": "VDD", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.002, "max": 0.004}]),
    Template("generic_load", "Loads", "Generic load (constant power)", "load", "LOAD",
             {**_rel(fit=50.0)},
             [{"name": "VIN", "vnom": 5.0, "tol": 10, "model": "power", "typ": 2.0, "max": 3.0}]),
]


def user_library_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".powertree", "library.json")


def load_library() -> list[Template]:
    lib = list(BUILTIN)
    path = user_library_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for d in json.load(fh):
                    lib.append(Template(d["key"], d.get("category", "User"), d["label"], d["kind"],
                                        d.get("name", d["label"]), d.get("params", {}), d.get("ports", [])))
        except (OSError, ValueError, KeyError):
            pass  # a broken user library must never stop the app starting
    return lib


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
