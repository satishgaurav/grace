"""Example spacecraft: a small Earth-observation satellite with a Ritchey-Chretien telescope, its product tree
across disciplines and its development models (BBM -> EM rev A -> EM rev B -> QM -> FM).

The payload data handling unit owns the data example's board (sensor, FPGA, DDR4, NAND ...), so its failure
rate and power come from what is drawn there. The subsystems are joined by power, data, mechanical and thermal
lines, some of them reaching inside (the focal plane's video to the PDHU). The mission (600 km sun-synchronous)
has five modes; the satellite's thermal network predicts the units' temperatures in the hot case (downlink) and
the cold case (safe mode), with heaters on the battery, the telescope and the focal plane. All figures are
placeholders.
"""
from __future__ import annotations

import copy
import uuid

from .example import build_data_example
from .model import Project
from .system import snapshot


def build_satellite_example() -> Project:
    p = build_data_example()
    block = {b.name: b.id for b in p.blocks.values()}
    items: list[dict] = []

    def add(parent: str | None, name: str, level: str, discipline: str, **kw) -> str:
        iid = uuid.uuid4().hex[:12]
        items.append({"id": iid, "parent": parent, "name": name, "level": level, "discipline": discipline,
                      "status": "tested", **kw})
        return iid

    def rate(fit: float, **kw) -> dict:
        return {"rel_model": "failure rate", "rel_unit": "FIT", "rel_value": fit, **kw}

    def shot(p_success: float, **kw) -> dict:
        return {"rel_model": "one-shot", "p_success": p_success, **kw}

    sat = add(None, "Grace EO-1", "system", "other", mass_alloc=110.0, notes="Example: placeholder figures")

    # -- payload: the telescope and its electronics -------------------------------------------------------
    tel = add(sat, "RC telescope", "subsystem", "optics", t_pred_min=16.0, t_pred_max=24.0, mass_alloc=10.0,
              notes="300 mm aperture Ritchey-Chretien, 2.6 m focal length")
    add(tel, "Primary mirror M1", "part", "optics", material="Zerodur", mass=3.2, maturity="modified",
        part_no="TEL-M1-300", t_op_min=-20.0, t_op_max=50.0, **shot(0.99995, rel_source="launch survival"))
    add(tel, "M1 bipod flexure", "part", "mechanical", qty=3, material="Ti-6Al-4V", mass=0.08, maturity="new",
        t_op_min=-40.0, t_op_max=80.0, **shot(0.99999, rel_source="launch survival"))
    add(tel, "Secondary mirror M2", "part", "optics", material="Zerodur", mass=0.35, maturity="modified",
        t_op_min=-20.0, t_op_max=50.0, **shot(0.99998, rel_source="launch survival"))
    add(tel, "M2 focus mechanism", "part", "mechanical", mass=0.6, maturity="new", power=2.0, duty=0.02,
        t_op_min=-20.0, t_op_max=50.0, **rate(500.0, rel_source="NPRD-2016 actuator, 2 % duty"))
    met = add(tel, "Metering structure", "assembly", "mechanical", maturity="new")
    add(met, "Strut", "part", "mechanical", qty=6, material="CFRP (M55J)", mass=0.25, maturity="new",
        t_op_min=-60.0, t_op_max=90.0, **shot(0.99999))
    add(met, "Strut end fitting", "part", "mechanical", qty=12, material="Invar 36", mass=0.04, maturity="new",
        t_op_min=-100.0, t_op_max=120.0)
    add(met, "Fastener M4", "part", "mechanical", qty=48, material="A286", mass=0.003, maturity="off-the-shelf",
        part_no="NAS1352-04", **shot(0.999999, rel_source="per fastener, preloaded and locked"))
    add(tel, "Baffle", "part", "mechanical", material="Al 6061-T6, black anodised", mass=0.9, maturity="new")
    fpa = add(tel, "Focal plane assembly", "assembly", "electronics", t_pred_min=18.0, t_pred_max=22.0,
              mass=0.4, maturity="new")
    add(fpa, "CMOS detector", "part", "electronics", mass=0.05, maturity="off-the-shelf", part_no="CIS125",
        t_op_min=-10.0, t_op_max=28.0, **rate(15.0, rel_source="the CIS125 on the PDHU board is left out there"))
    add(fpa, "FPA heater", "part", "thermal", qty=2, k_required=1, mass=0.01, maturity="off-the-shelf",
        t_op_min=-50.0, t_op_max=120.0, notes="Its power: the thermal network's focal-plane heater", **rate(100.0))
    add(fpa, "Thermistor", "part", "thermal", qty=4, k_required=2, mass=0.002, maturity="off-the-shelf",
        t_op_min=-55.0, t_op_max=125.0, **rate(5.0))
    pdhu = add(sat, "Payload data handling unit", "subsystem", "electronics", mass=2.1, maturity="modified",
               t_pred_min=-5.0, t_pred_max=35.0, t_op_min=-30.0, t_op_max=60.0,
               notes="Its board: the data example's sensor, FPGA, DDR4 and NAND")
    # the detector, the OBC and the X-band transmitter drawn on that board are items of their own: count them there
    for name in ("CIS125", "OBC", "X-band TX"):
        p.blocks[block[name]].params["in_rel"] = False

    # -- platform -----------------------------------------------------------------------------------------
    st = add(sat, "Structure", "subsystem", "mechanical", t_pred_min=-15.0, t_pred_max=40.0, mass_alloc=36.0)
    add(st, "Honeycomb panel", "part", "mechanical", qty=6, material="Al 5056 core, Al 2024 skins", mass=2.8,
        maturity="new", t_op_min=-100.0, t_op_max=100.0, **shot(0.99999))
    add(st, "Launch adapter ring", "part", "mechanical", material="Al 7075-T7351", mass=3.5, maturity="modified")
    add(st, "Insert", "part", "mechanical", qty=180, material="Ti-6Al-4V", mass=0.006, maturity="off-the-shelf")
    add(st, "Fastener M5", "part", "mechanical", qty=220, material="A286", mass=0.004, maturity="off-the-shelf",
        **shot(0.9999999))

    mech = add(sat, "Mechanisms", "subsystem", "mechanical", t_pred_min=-40.0, t_pred_max=60.0)
    add(mech, "Hold-down and release", "part", "mechanical", qty=4, mass=0.35, maturity="off-the-shelf",
        t_op_min=-50.0, t_op_max=80.0, **shot(0.9995, rel_source="supplier lot test"))
    add(mech, "Solar array hinge", "part", "mechanical", qty=4, mass=0.15, maturity="modified",
        t_op_min=-60.0, t_op_max=90.0, **shot(0.9998))

    eps = add(sat, "Electrical power", "subsystem", "electronics", t_pred_min=-5.0, t_pred_max=35.0)
    add(eps, "Solar array wing", "part", "electronics", qty=2, mass=4.5, maturity="modified",
        t_pred_min=-80.0, t_pred_max=85.0, t_op_min=-100.0, t_op_max=100.0, **rate(300.0))
    add(eps, "Battery string (8s Li-ion)", "part", "electronics", qty=8, k_required=7, mass=0.6,
        maturity="off-the-shelf", t_pred_min=10.0, t_pred_max=25.0, t_op_min=0.0, t_op_max=40.0, **rate(200.0))
    add(eps, "PCDU", "part", "electronics", mass=4.2, maturity="modified", power=8.0, t_op_min=-20.0,
        t_op_max=50.0, **rate(1500.0))

    obc = add(sat, "On-board computer", "subsystem", "electronics", t_pred_min=-5.0, t_pred_max=35.0)
    add(obc, "OBC module", "part", "electronics", qty=2, k_required=1, redundancy="cold", mass=1.8,
        maturity="off-the-shelf", power=6.0, t_op_min=-20.0, t_op_max=50.0, **rate(2000.0))

    ttc = add(sat, "TT&C", "subsystem", "electronics", t_pred_min=-5.0, t_pred_max=35.0)
    add(ttc, "S-band transceiver", "part", "electronics", qty=2, k_required=1, mass=0.9,
        maturity="off-the-shelf", power=4.0, t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))
    add(ttc, "S-band patch antenna", "part", "electronics", qty=2, k_required=1, mass=0.1,
        maturity="off-the-shelf", t_pred_min=-70.0, t_pred_max=70.0, t_op_min=-100.0, t_op_max=100.0, **rate(10.0))
    add(ttc, "X-band transmitter", "part", "electronics", mass=1.2, maturity="modified", power=25.0, duty=0.05,
        t_op_min=-20.0, t_op_max=50.0, **rate(1200.0))

    aocs = add(sat, "AOCS", "subsystem", "electronics", t_pred_min=-5.0, t_pred_max=35.0)
    add(aocs, "Reaction wheel", "part", "mechanical", qty=4, k_required=3, mass=0.95, maturity="off-the-shelf",
        power=4.0, t_op_min=-20.0, t_op_max=60.0, **rate(1000.0, rel_source="supplier, bearing life"))
    add(aocs, "Star tracker", "part", "optics", qty=3, k_required=2, mass=0.5, maturity="off-the-shelf",
        power=1.5, t_op_min=-30.0, t_op_max=60.0, **rate(800.0))
    add(aocs, "Magnetorquer", "part", "electronics", qty=3, mass=0.4, maturity="off-the-shelf", power=0.5,
        duty=0.3, **rate(50.0))
    add(aocs, "Fine sun sensor", "part", "optics", qty=6, k_required=4, mass=0.05, maturity="off-the-shelf",
        t_pred_min=-60.0, t_pred_max=80.0, t_op_min=-80.0, t_op_max=100.0, **rate(30.0))
    add(aocs, "Gyro unit", "part", "electronics", mass=0.7, maturity="off-the-shelf", power=3.0,
        t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))

    th = add(sat, "Thermal control", "subsystem", "thermal")
    add(th, "MLI blanket", "part", "thermal", qty=8, mass=0.3, material="Kapton / Mylar, 20 layers",
        maturity="modified", status="manufactured")
    add(th, "Heater circuit", "part", "thermal", qty=24, k_required=12, mass=0.01, maturity="off-the-shelf",
        notes="Their power: the thermal network's heaters", **rate(100.0))
    add(th, "Thermistor", "part", "thermal", qty=32, k_required=24, mass=0.002, maturity="off-the-shelf",
        **rate(5.0))
    add(th, "Radiator with OSRs", "part", "thermal", mass=1.2, material="Al 6061-T6, OSR tiles", maturity="new")

    add(sat, "Harness", "subsystem", "harness", mass=4.5, maturity="new", **rate(50.0))

    # -- where each sits on its parent's diagram, and the lines between them ---------------------------------
    named = {i["name"]: i for i in items}
    for row, names in enumerate((("Mechanisms", "RC telescope", "Payload data handling unit", "TT&C"),
                                 ("Electrical power", None, "On-board computer", "AOCS"),
                                 ("Harness", "Structure", None, "Thermal control"))):
        for col, name in enumerate(names):
            if name:
                named[name].update(x=col * 300, y=row * 190)
    for row, names in enumerate((("Baffle", "Primary mirror M1", "M1 bipod flexure"),
                                 ("Secondary mirror M2", "Metering structure", "Focal plane assembly"),
                                 ("M2 focus mechanism",))):
        for col, name in enumerate(names):
            named[name].update(x=col * 300, y=row * 190)
    lines: list[dict] = []

    def line(kind: str, a: str, b: str, label: str = "", **kw) -> None:
        lines.append({"id": uuid.uuid4().hex[:12], "type": kind, "a": named[a]["id"], "b": named[b]["id"],
                      "label": label, **kw})

    eps = "Electrical power"
    line("power", eps, "Payload data handling unit", "12 V regulated", v=12.0)
    for name in ("On-board computer", "TT&C", "AOCS", "Thermal control", "Focal plane assembly",
                 "M2 focus mechanism"):
        line("power", eps, name, "28 V bus", v=28.0)
    line("data", "Focal plane assembly", "Payload data handling unit", "video", standard="LVDS", rate=1.2e9)
    line("data", "Payload data handling unit", "TT&C", "payload data", standard="LVDS to X-band", rate=300e6)
    line("data", "On-board computer", "Payload data handling unit", "TC/HK", standard="Ethernet 100M", rate=0.2e6)
    line("data", "On-board computer", "TT&C", "TM/TC", standard="UART", rate=0.1e6)
    line("data", "On-board computer", "AOCS", "AOCS bus", standard="CAN", rate=0.5e6)
    line("data", "On-board computer", eps, "EPS control", standard="CAN", rate=0.05e6)
    line("mechanical", "Structure", "RC telescope", "telescope mount", fasteners=12, fastener="M6 A286, 9 Nm")
    line("mechanical", "Structure", "Mechanisms", "hold-downs and hinges", fasteners=32, fastener="M5 A286")
    for name in ("Payload data handling unit", "On-board computer", "TT&C", "AOCS", eps):
        line("mechanical", "Structure", name, "unit mounting", fasteners=4 if name != "AOCS" else 24,
             fastener="M5 A286, 5.5 Nm")
    line("thermal", "Payload data handling unit", "Thermal control", "to the radiator", g=1.5)
    line("thermal", "RC telescope", "Thermal control", "isolated mount", g=0.05)
    line("mechanical", "Primary mirror M1", "M1 bipod flexure", "bonded pads")
    line("mechanical", "M1 bipod flexure", "Metering structure", "bipod feet", fasteners=6, fastener="M4 A286")
    line("mechanical", "Metering structure", "M2 focus mechanism", "spider", fasteners=4, fastener="M4 A286")
    line("mechanical", "M2 focus mechanism", "Secondary mirror M2", "M2 mount")
    line("mechanical", "Metering structure", "Focal plane assembly", "FPA bracket", fasteners=4, fastener="M4 A286")
    line("mechanical", "Baffle", "Metering structure", "baffle ring", fasteners=8, fastener="M3 A286")

    # -- the mission: what is on in each mode ---------------------------------------------------------------
    platform = ["PCDU", "OBC module", "S-band transceiver", "Reaction wheel", "Star tracker", "Magnetorquer",
                "Gyro unit"]

    def mode(name: str, share: float, on: list[str], notes: str = "") -> dict:
        return {"id": uuid.uuid4().hex[:12], "name": name, "share": share, "notes": notes,
                "on": [named[n]["id"] for n in on]}

    mission = {"altitude_km": 600.0, "inclination_deg": 97.8, "beta_hot": 35.0, "beta_cold": 15.0,
               "modes": [mode("Standby", 0.84, platform, "Sun-pointing between passes"),
                         mode("Imaging", 0.08, platform + ["Payload data handling unit"]),
                         mode("Downlink", 0.06, platform + ["Payload data handling unit", "X-band transmitter"],
                              "X-band pass over a ground station"),
                         mode("Focus adjust", 0.02, platform + ["M2 focus mechanism"]),
                         mode("Safe", 0.0, ["PCDU", "OBC module", "S-band transceiver", "Magnetorquer"],
                              "Contingency: no share of the plan, but the cold case")],
               "cold_mode": "Safe"}

    # -- the satellite's thermal network: units on a radiator, the telescope and its focal plane kept warm ---
    nodes: list[dict] = []
    nid: dict[str, str] = {}

    def node(name: str, item: str | None, x: float, y: float, **kw) -> None:
        nid[name] = uuid.uuid4().hex[:12]
        nodes.append({"id": nid[name], "name": name, "item": named[item]["id"] if item else None, "kind": "node",
                      "x": x, "y": y, **kw})

    node("Radiator (+Y, OSR)", "Radiator with OSRs", 600, 0, area=0.22, alpha=0.1, eps=0.8, f_earth=0.3)
    node("Body panels (MLI)", "Structure", 0, 0, area=3.0, alpha=0.015, eps=0.03, f_sun=0.3, f_earth=0.3)
    node("PDHU", "Payload data handling unit", 450, 170, heater=10.0, heater_set=-5.0)
    node("OBC", "On-board computer", 600, 170)
    node("TT&C", "TT&C", 750, 170)
    node("EPS / PCDU", "Electrical power", 900, 170)
    node("AOCS units", "AOCS", 150, 170)
    node("Battery", "Battery string (8s Li-ion)", 900, 340, heater=6.0, heater_set=12.0)
    node("Solar array", "Solar array wing", 900, -170, area=4.8, alpha=0.9, eps=0.85, f_sun=0.5, f_earth=0.5)
    node("Telescope", "RC telescope", 0, 340, area=0.9, alpha=0.015, eps=0.03, f_sun=0.3, f_earth=0.5, heater=12.0,
         heater_set=18.0)
    node("Focal plane", "Focal plane assembly", 300, 340, heater=3.0, heater_set=18.0)
    node("Mechanisms", "Mechanisms", 0, -170, area=0.2, alpha=0.4, eps=0.3, f_sun=0.3, f_earth=0.3)
    tlinks: list[dict] = []

    def tlink(a: str, b: str, label: str, kind: str = "conductive", **kw) -> None:
        tlinks.append({"id": uuid.uuid4().hex[:12], "a": nid[a], "b": nid[b], "kind": kind, "label": label, **kw})

    for unit, g in (("PDHU", 1.5), ("OBC", 1.0), ("TT&C", 1.5), ("EPS / PCDU", 1.2)):
        tlink(unit, "Radiator (+Y, OSR)", "doubler and heat pipe", g=g)
        tlink(unit, "Body panels (MLI)", "cavity", "radiative", gr=0.04)
    tlink("AOCS units", "Body panels (MLI)", "unit mounting", g=1.5)
    tlink("AOCS units", "Radiator (+Y, OSR)", "cavity", "radiative", gr=0.05)
    tlink("Body panels (MLI)", "Radiator (+Y, OSR)", "panel joint", g=0.8)
    tlink("Battery", "Radiator (+Y, OSR)", "own radiator patch", g=0.12)
    tlink("Telescope", "Body panels (MLI)", "isolated mount", g=0.05)
    tlink("Focal plane", "Telescope", "FPA bracket", g=0.15)
    tlink("Focal plane", "Radiator (+Y, OSR)", "cold strap", g=0.08)
    tlink("Mechanisms", "Body panels (MLI)", "brackets", g=0.3)
    tlink("Solar array", "Body panels (MLI)", "hinges", g=0.02)
    named["Grace EO-1"]["thermal"] = {"nodes": nodes, "links": tlinks}

    # -- the development models ---------------------------------------------------------------------------
    p.settings.update({"thermal_margin_c": 10.0, "system_mass_margin": 0.20})
    p.system = {"items": items, "board_item": pdhu, "interfaces": lines, "mission": mission}
    now = snapshot(p.to_dict())

    def variant(**changes: dict) -> list[dict]:
        out = copy.deepcopy(now["items"])
        named = {i["name"]: i for i in out}
        for name, change in changes.items():
            named[name.replace("_", " ")].update(change)
        return out

    def model(level: str, rev: str, status: str, date: str, notes: str, item_list: list[dict] | None) -> dict:
        m = {"id": uuid.uuid4().hex[:12], "level": level, "rev": rev, "status": status, "date": date,
             "notes": notes}
        if item_list is not None:
            m["snapshot"] = {**copy.deepcopy(now), "items": item_list}
        return m

    def planned(item_list: list[dict]) -> list[dict]:
        for i in item_list:
            i["status"] = "planned"
        return item_list

    # the breadboard: single string, an aluminium M1 and an off-the-shelf mount, no FPA heater control
    bbm = variant(**{"Primary mirror M1": {"material": "Al 6061-T6 (BBM)", "mass": 2.4},
                     "M1 bipod flexure": {"material": "Al 7075-T6", "mass": 0.05},
                     "OBC module": {"qty": 1, "k_required": 0},
                     "S-band transceiver": {"qty": 1, "k_required": 0},
                     "Reaction wheel": {"qty": 3, "k_required": 0}})
    bbm = [i for i in bbm if i["name"] != "FPA heater"]
    for i in bbm:
        i["status"] = "tested"
        i.pop("thermal", None)  # a breadboard has no thermal model
    # EM rev A: flight design, but aluminium bipods and the first focus mechanism
    em_a = variant(**{"M1 bipod flexure": {"material": "Al 7075-T6", "mass": 0.05, "t_op_min": -30.0,
                                           "t_op_max": 60.0},
                      "M2 focus mechanism": {"rel_value": 800.0, "mass": 0.55}})
    p.system = {
        **p.system,
        "models": [
            model("BBM", "A", "complete", "2026-03", "Breadboard: single string, aluminium M1", bbm),
            model("EM", "A", "complete", "2026-07", "First engineering model", em_a),
            model("EM", "B", "in test", "2026-11",
                  "Ti-6Al-4V bipods after the thermal test showed M1 distortion; new focus-mechanism bearing", None),
            model("QM", "A", "planned", "2027-04", "Qualification model", planned(copy.deepcopy(now["items"]))),
            model("FM", "A", "planned", "2027-12", "Flight model", planned(copy.deepcopy(now["items"]))),
        ],
    }
    p.system["active_model"] = p.system["models"][2]["id"]
    return p
