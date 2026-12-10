"""Example spacecraft: a large Earth-observation telescope after the architecture of NASA's Nancy Grace Roman Space
Telescope - a 2.4 m obscured telescope on a metering structure, a wide-field instrument with a mosaic of 18
detectors behind a tertiary mirror, a second (infrared) instrument and a high-rate Ka-band downlink - turned from
L2 towards the Earth: a 600 km sun-synchronous orbit, a push-broom visible / near-infrared focal plane, and a
cryocooled short-wave infrared imager in place of the coronagraph.

Inspired by that architecture, not a model of the real observatory: every figure is a placeholder.

The image data processor owns the data example's board (one sensor's data path standing in for the 18 detector
chains). The mission has six modes; the spacecraft's thermal network holds the primary mirror, the metering
structure and the optical bench warm with heaters, cools the focal plane through its own radiator and the
infrared detector on a cryocooler, and puts the avionics on OSR radiators.
"""
from __future__ import annotations

import copy
import uuid

from .example import build_data_example
from .model import Project
from .system import snapshot


def _id() -> str:
    return uuid.uuid4().hex[:12]


class _Builder:
    """Items, lines, modes and a thermal network, referred to by item name."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.lines: list[dict] = []
        self.nodes: list[dict] = []
        self.links: list[dict] = []
        self.node_ids: dict[str, str] = {}

    def add(self, parent: str | None, name: str, level: str, discipline: str, **kw) -> str:
        iid = _id()
        self.items.append({"id": iid, "parent": parent, "name": name, "level": level, "discipline": discipline,
                           "status": "in design", **kw})
        return iid

    def named(self, name: str) -> dict:
        return next(i for i in self.items if i["name"] == name)

    def line(self, kind: str, a: str, b: str, label: str = "", **kw) -> None:
        self.lines.append({"id": _id(), "type": kind, "a": self.named(a)["id"], "b": self.named(b)["id"],
                           "label": label, **kw})

    def mode(self, name: str, share: float, on: list[str], notes: str = "") -> dict:
        return {"id": _id(), "name": name, "share": share, "notes": notes, "on": [self.named(n)["id"] for n in on]}

    def node(self, name: str, item: str | None, x: float, y: float, **kw) -> None:
        self.node_ids[name] = _id()
        self.nodes.append({"id": self.node_ids[name], "name": name, "item": self.named(item)["id"] if item else None,
                           "kind": kw.pop("kind", "node"), "x": x, "y": y, **kw})

    def link(self, a: str, b: str, label: str, kind: str = "conductive", **kw) -> None:
        self.links.append({"id": _id(), "a": self.node_ids[a], "b": self.node_ids[b], "kind": kind, "label": label,
                           **kw})


def rate(fit: float, **kw) -> dict:
    return {"rel_model": "failure rate", "rel_unit": "FIT", "rel_value": fit, **kw}


def shot(p_success: float, **kw) -> dict:
    return {"rel_model": "one-shot", "p_success": p_success, **kw}


def build_large_eo_example() -> Project:
    p = build_data_example()
    block = {b.name: b.id for b in p.blocks.values()}
    s = _Builder()
    add = s.add

    sat = add(None, "Grace HR", "system", "other", mass_alloc=4100.0,
              notes="Example after the Roman Space Telescope's architecture, for Earth observation: placeholder "
                    "figures")

    # -- the telescope: 2.4 m primary, secondary on a hexapod, CFRP metering structure, barrel and sunshade ----
    ota = add(sat, "Optical telescope assembly", "subsystem", "optics", mass_alloc=900.0,
              notes="2.4 m obscured telescope, f/8 with the instrument's tertiary: ~19 m focal length, 0.3 m GSD "
                    "from 600 km with 10 µm pixels")
    add(ota, "Primary mirror M1", "part", "optics", material="ULE, lightweighted core", mass=190.0,
        maturity="modified", part_no="OTA-M1-2400", t_op_min=15.0, t_op_max=25.0,
        **shot(0.9999, rel_source="launch survival, proof-tested"))
    add(ota, "M1 flexure mount", "part", "mechanical", qty=3, material="Ti-6Al-4V", mass=6.0, maturity="modified",
        t_op_min=-20.0, t_op_max=60.0, **shot(0.99999))
    add(ota, "Secondary mirror M2", "part", "optics", material="ULE", mass=15.0, maturity="modified",
        t_op_min=15.0, t_op_max=25.0, **shot(0.99995))
    hexa = add(ota, "M2 alignment hexapod", "assembly", "mechanical", maturity="new",
               notes="Six actuators: focus, decentre and tilt of the secondary on orbit")
    add(hexa, "Hexapod actuator", "part", "mechanical", qty=6, mass=1.8, maturity="new", power=1.5,
        t_op_min=-10.0, t_op_max=40.0, **rate(400.0, rel_source="NPRD-2016 stepper actuator"))
    add(hexa, "Hexapod drive electronics", "part", "electronics", mass=3.5, maturity="modified", power=6.0,
        t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))
    met = add(ota, "Metering structure", "assembly", "mechanical", maturity="new")
    add(met, "Main metering truss", "part", "mechanical", material="CFRP (M55J / cyanate ester)", mass=220.0,
        maturity="new", t_op_min=0.0, t_op_max=35.0, **shot(0.99999))
    add(met, "Secondary support tube and spider", "part", "mechanical", material="CFRP", mass=60.0, maturity="new",
        t_op_min=0.0, t_op_max=35.0, **shot(0.99999))
    add(met, "Invar end fitting", "part", "mechanical", qty=48, material="Invar 36", mass=0.4, maturity="new")
    add(met, "Fastener M6", "part", "mechanical", qty=320, material="A286", mass=0.008, maturity="off-the-shelf",
        **shot(0.9999999, rel_source="per fastener, preloaded and locked"))
    add(ota, "Barrel and sunshade", "part", "mechanical", material="CFRP honeycomb, black inside, MLI outside",
        mass=150.0, maturity="new", t_op_min=-100.0, t_op_max=100.0)
    add(ota, "Aperture cover", "part", "mechanical", mass=40.0, maturity="modified",
        **shot(0.9995, rel_source="one release after outgassing"))
    add(ota, "OTA heater controller", "part", "electronics", qty=2, k_required=1, redundancy="cold", mass=6.0,
        maturity="modified", power=12.0, t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))

    # -- the wide-field imager: tertiary, filter wheel, 18-detector push-broom mosaic -------------------------
    wfi = add(sat, "Wide-field imager", "subsystem", "optics", mass_alloc=420.0,
              notes="Tertiary and fold mirrors, a filter wheel and an 18-detector mosaic across a 19 km swath")
    add(wfi, "Tertiary mirror", "part", "optics", material="ULE", mass=25.0, maturity="new", t_op_min=10.0,
        t_op_max=30.0, **shot(0.99995))
    add(wfi, "Fold mirror", "part", "optics", qty=2, material="Zerodur", mass=5.0, maturity="new",
        t_op_min=10.0, t_op_max=30.0, **shot(0.99999))
    add(wfi, "Filter wheel", "part", "mechanical", mass=15.0, maturity="modified", power=10.0,
        t_op_min=-10.0, t_op_max=40.0, **rate(600.0, rel_source="bearing and motor, few moves per orbit"))
    add(wfi, "Instrument optical bench", "part", "mechanical", material="CFRP / SiC", mass=180.0, maturity="new",
        t_op_min=10.0, t_op_max=30.0, **shot(0.99999))
    fpa = add(wfi, "Focal plane array", "assembly", "electronics", maturity="new",
              notes="Swath lost a strip at a time: 16 of the 18 detectors keep the mission")
    add(fpa, "Detector module", "part", "electronics", qty=18, k_required=16, mass=0.6, maturity="new",
        part_no="TDI-CMOS 8k x 64", power=1.2, t_op_min=-10.0, t_op_max=30.0, **rate(50.0))
    add(fpa, "Mosaic plate", "part", "mechanical", material="SiC", mass=35.0, maturity="new",
        t_op_min=-40.0, t_op_max=60.0, **shot(0.99999))
    add(fpa, "Readout electronics", "part", "electronics", qty=18, k_required=16, mass=0.8, maturity="modified",
        power=3.5, t_op_min=-20.0, t_op_max=50.0, **rate(400.0, rel_source="ASIC-based, per detector chain"))
    add(wfi, "Focal-plane radiator", "part", "thermal", material="Al honeycomb, OSR", mass=20.0, maturity="new",
        t_op_min=-100.0, t_op_max=80.0)
    idp = add(wfi, "Image data processor", "assembly", "electronics", mass=12.0, maturity="modified",
              t_op_min=-20.0, t_op_max=50.0,
              notes="Its board: the data example's sensor-to-storage path, one chain standing for all 18")
    # the detector, the OBC and the X-band transmitter drawn on that board are items of their own: count them there
    for name in ("CIS125", "OBC", "X-band TX"):
        p.blocks[block[name]].params["in_rel"] = False

    # -- the infrared imager, where Roman has its coronagraph --------------------------------------------------
    swir = add(sat, "SWIR imager", "subsystem", "optics", mass_alloc=90.0,
               notes="Short-wave infrared camera on a pulse-tube cryocooler (detector at 120 K)")
    add(swir, "SWIR relay optics", "part", "optics", mass=30.0, maturity="new", t_op_min=-40.0, t_op_max=40.0,
        **shot(0.99995))
    add(swir, "SWIR detector (MCT 2k x 2k)", "part", "electronics", mass=1.0, maturity="off-the-shelf", power=2.0,
        t_op_min=-170.0, t_op_max=-130.0, **rate(100.0))
    add(swir, "Pulse-tube cryocooler", "part", "thermal", mass=22.0, maturity="off-the-shelf", power=110.0,
        t_op_min=-20.0, t_op_max=50.0, **rate(2500.0, rel_source="supplier life test, no moving contact"))
    add(swir, "Cooler drive electronics", "part", "electronics", mass=8.0, maturity="off-the-shelf", power=20.0,
        t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))

    # -- the bus ------------------------------------------------------------------------------------------------
    st = add(sat, "Structure", "subsystem", "mechanical", mass_alloc=600.0)
    add(st, "Bus primary structure", "part", "mechanical", material="Al honeycomb panels, CFRP central cylinder",
        mass=380.0, maturity="new", t_op_min=-60.0, t_op_max=80.0, **shot(0.99999))
    add(st, "Launch adapter ring", "part", "mechanical", material="Al 7075-T7351", mass=60.0, maturity="modified")
    add(st, "Telescope bipod strut", "part", "mechanical", qty=6, material="Ti-6Al-4V", mass=4.0,
        maturity="new", **shot(0.99999))
    add(st, "Insert", "part", "mechanical", qty=900, material="Ti-6Al-4V", mass=0.008, maturity="off-the-shelf")
    add(st, "Fastener M8", "part", "mechanical", qty=420, material="A286", mass=0.03, maturity="off-the-shelf",
        **shot(0.9999999))

    eps = add(sat, "Electrical power", "subsystem", "electronics", mass_alloc=380.0)
    add(eps, "Solar array panel", "part", "electronics", qty=4, k_required=3, mass=25.0, maturity="modified",
        notes="Fixed panels on the sunshade side", t_op_min=-150.0, t_op_max=110.0, **rate(200.0))
    add(eps, "Battery (Li-ion, 80 Ah)", "part", "electronics", qty=2, k_required=1, mass=60.0,
        maturity="off-the-shelf", t_op_min=0.0, t_op_max=30.0, **rate(400.0))
    add(eps, "PCDU", "part", "electronics", mass=45.0, maturity="modified", power=55.0, t_op_min=-20.0,
        t_op_max=50.0, **rate(2500.0))
    add(eps, "Power distribution unit", "part", "electronics", qty=2, k_required=1, redundancy="cold", mass=18.0,
        maturity="modified", power=20.0, t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))

    cdh = add(sat, "Command and data handling", "subsystem", "electronics")
    add(cdh, "C&DH computer", "part", "electronics", qty=2, k_required=1, redundancy="cold", mass=15.0,
        maturity="off-the-shelf", power=35.0, t_op_min=-20.0, t_op_max=50.0, **rate(2500.0))
    add(cdh, "Mass memory (16 Tbit)", "part", "electronics", mass=25.0, maturity="modified", power=55.0,
        t_op_min=-10.0, t_op_max=45.0, **rate(1800.0))

    com = add(sat, "Communications", "subsystem", "electronics")
    add(com, "Ka-band modulator and TWTA", "part", "electronics", qty=2, k_required=1, redundancy="cold",
        mass=12.0, maturity="off-the-shelf", power=170.0, t_op_min=-20.0, t_op_max=50.0, **rate(2000.0))
    add(com, "Ka-band antenna and gimbal", "part", "electronics", mass=30.0, maturity="modified", power=15.0,
        t_op_min=-100.0, t_op_max=100.0, **rate(800.0, rel_source="two-axis gimbal, harmonic drives"))
    add(com, "S-band transponder", "part", "electronics", qty=2, k_required=1, mass=4.0, maturity="off-the-shelf",
        power=22.0, t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))
    add(com, "S-band omni antenna", "part", "electronics", qty=2, k_required=1, mass=0.5,
        maturity="off-the-shelf", t_op_min=-100.0, t_op_max=100.0, **rate(10.0))

    aocs = add(sat, "AOCS", "subsystem", "electronics")
    add(aocs, "Reaction wheel", "part", "mechanical", qty=6, k_required=4, mass=18.0, maturity="off-the-shelf",
        power=25.0, t_op_min=-20.0, t_op_max=60.0, **rate(1000.0, rel_source="supplier, bearing life"))
    add(aocs, "Star tracker", "part", "optics", qty=3, k_required=2, mass=4.0, maturity="off-the-shelf",
        power=10.0, t_op_min=-30.0, t_op_max=60.0, **rate(800.0))
    add(aocs, "Inertial reference unit", "part", "electronics", qty=2, k_required=1, redundancy="cold", mass=8.0,
        maturity="off-the-shelf", power=25.0, t_op_min=-20.0, t_op_max=50.0, **rate(1500.0))
    add(aocs, "Magnetorquer", "part", "electronics", qty=3, mass=10.0, maturity="off-the-shelf", power=15.0,
        **rate(50.0))
    add(aocs, "Coarse sun sensor", "part", "optics", qty=8, k_required=6, mass=0.2, maturity="off-the-shelf",
        t_op_min=-80.0, t_op_max=100.0, **rate(30.0))

    prop = add(sat, "Propulsion", "subsystem", "propulsion")
    add(prop, "Hydrazine tank", "part", "propulsion", qty=2, mass=30.0, maturity="off-the-shelf",
        t_op_min=10.0, t_op_max=40.0, **shot(0.99995))
    add(prop, "Hydrazine load", "part", "propulsion", mass=300.0, maturity="off-the-shelf",
        notes="Drag make-up and disposal from 600 km")
    add(prop, "22 N thruster", "part", "propulsion", qty=8, k_required=6, mass=0.7, maturity="off-the-shelf",
        power=10.0, notes="Its power: the catalyst-bed heater, on before firing", t_op_min=5.0, t_op_max=120.0,
        **rate(300.0))
    add(prop, "Valves and pressure transducers", "part", "propulsion", mass=6.0, maturity="off-the-shelf",
        **rate(500.0))

    th = add(sat, "Thermal control", "subsystem", "thermal")
    add(th, "MLI blanket", "part", "thermal", qty=40, mass=1.5, material="Kapton / Mylar, 20 layers",
        maturity="modified")
    add(th, "Bus radiator (OSR)", "part", "thermal", qty=2, mass=12.0, material="Al honeycomb, OSR tiles",
        maturity="new")
    add(th, "Heater circuit", "part", "thermal", qty=140, k_required=120, mass=0.02, maturity="off-the-shelf",
        notes="Their power: the thermal network's heaters", **rate(100.0))
    add(th, "Thermistor", "part", "thermal", qty=320, k_required=280, mass=0.002, maturity="off-the-shelf",
        **rate(5.0))
    add(th, "Loop heat pipe", "part", "thermal", qty=2, k_required=1, mass=4.0, maturity="modified",
        notes="Cryocooler heat to its own radiator", t_op_min=-40.0, t_op_max=60.0, **rate(200.0))

    add(sat, "Harness", "subsystem", "harness", mass=180.0, maturity="new", **rate(100.0))

    # -- where each subsystem sits on the spacecraft's diagram, and the lines between them -------------------
    for row, names in enumerate((("Optical telescope assembly", "Wide-field imager", "SWIR imager", "Communications"),
                                 ("Structure", "Command and data handling", "Electrical power", "AOCS"),
                                 ("Propulsion", "Thermal control", "Harness"))):
        for col, name in enumerate(names):
            s.named(name).update(x=col * 300, y=row * 190)
    for name in ("Optical telescope assembly", "Wide-field imager", "SWIR imager", "Command and data handling",
                 "Communications", "AOCS", "Propulsion", "Thermal control"):
        s.line("power", "Electrical power", name, "28 V bus", v=28.0)
    s.line("power", "Electrical power", "Image data processor", "12 V regulated", v=12.0)
    s.line("data", "Focal plane array", "Image data processor", "video, 18 lanes", standard="SpaceFibre",
           rate=12e9)
    s.line("data", "Image data processor", "Mass memory (16 Tbit)", "compressed images", standard="SpaceFibre",
           rate=4e9)
    s.line("data", "SWIR imager", "Mass memory (16 Tbit)", "SWIR images", standard="SpaceWire", rate=200e6)
    s.line("data", "Mass memory (16 Tbit)", "Ka-band modulator and TWTA", "playback", standard="SpaceFibre",
           rate=3.5e9)
    for name, std, r in (("Optical telescope assembly", "MIL-STD-1553B", 1e6), ("Wide-field imager", "SpaceWire", 10e6),
                         ("SWIR imager", "SpaceWire", 10e6), ("AOCS", "MIL-STD-1553B", 1e6),
                         ("Electrical power", "MIL-STD-1553B", 1e6), ("Propulsion", "MIL-STD-1553B", 0.1e6)):
        s.line("data", "Command and data handling", name, "commands and housekeeping", standard=std, rate=r)
    s.line("data", "Command and data handling", "S-band transponder", "TM/TC", standard="UART", rate=2e6)
    s.line("mechanical", "Structure", "Optical telescope assembly", "six bipod struts", fasteners=24,
           fastener="M8 A286, 25 Nm")
    s.line("mechanical", "Optical telescope assembly", "Wide-field imager", "kinematic instrument mount",
           fasteners=9, fastener="M8 A286")
    s.line("mechanical", "Optical telescope assembly", "SWIR imager", "pick-off mount", fasteners=6,
           fastener="M6 A286")
    for name in ("Command and data handling", "Communications", "AOCS", "Electrical power", "Propulsion"):
        s.line("mechanical", "Structure", name, "unit mounting", fasteners=24, fastener="M5 A286, 5.5 Nm")
    s.line("thermal", "Wide-field imager", "Thermal control", "focal-plane heat pipe", g=2.0)
    s.line("thermal", "SWIR imager", "Thermal control", "cryocooler loop heat pipe", g=4.0)
    s.line("thermal", "Optical telescope assembly", "Structure", "isolating bipods", g=0.2)

    # -- the mission ----------------------------------------------------------------------------------------------
    platform = ["PCDU", "Power distribution unit", "C&DH computer", "Mass memory (16 Tbit)", "S-band transponder",
                "Reaction wheel", "Star tracker", "Inertial reference unit", "Magnetorquer", "OTA heater controller",
                "Pulse-tube cryocooler", "Cooler drive electronics"]
    imaging = ["Detector module", "Readout electronics", "Image data processor", "SWIR detector (MCT 2k x 2k)",
               "Filter wheel"]
    downlink = ["Ka-band modulator and TWTA", "Ka-band antenna and gimbal"]
    mission = {
        "altitude_km": 600.0, "inclination_deg": 97.8, "beta_hot": 35.0, "beta_cold": 15.0,
        "modes": [
            s.mode("Standby", 0.53, platform, "Between targets, cooler running and the telescope kept warm"),
            s.mode("Imaging", 0.20, platform + imaging, "Push-broom strips and stereo pairs"),
            s.mode("Ka-band downlink", 0.14, platform + downlink, "Polar ground stations, 3.5 Gbit/s"),
            s.mode("Imaging and downlink", 0.04, platform + imaging + downlink,
                   "Imaging near a station: the most power"),
            s.mode("Slew and focus", 0.07, platform + ["Hexapod actuator", "Hexapod drive electronics"],
                   "Agile retargeting, secondary mirror touch-up"),
            s.mode("Orbit maintenance", 0.02, platform + ["22 N thruster"], "Drag make-up burns"),
            s.mode("Safe", 0.0, ["PCDU", "Power distribution unit", "C&DH computer", "S-band transponder",
                                 "Magnetorquer", "OTA heater controller", "Pulse-tube cryocooler",
                                 "Cooler drive electronics"],
                   "Sun-pointing on the sun sensors, the cooler kept running to keep the SWIR detector clean: no "
                   "share of the plan, but the cold case"),
        ],
        "cold_mode": "Safe",
    }

    # -- the spacecraft's thermal network -------------------------------------------------------------------------
    n, lk = s.node, s.link
    n("Primary mirror", "Primary mirror M1", 0, 0, area=1.5, alpha=0.08, eps=0.05, f_earth=1.0, heater=300.0,
      heater_set=20.0)
    n("Secondary mirror", "Secondary mirror M2", 0, -170, area=0.2, alpha=0.08, eps=0.05, f_earth=1.0, heater=25.0,
      heater_set=20.0)
    n("Metering structure", "Optical telescope assembly", 280, -170, heater=150.0, heater_set=18.0)
    n("Barrel and sunshade (MLI)", "Barrel and sunshade", 560, -170, area=25.0, alpha=0.015, eps=0.03, f_sun=0.3,
      f_earth=0.3)
    n("Optical bench", "Wide-field imager", 280, 0, heater=80.0, heater_set=18.0)
    n("Focal plane", "Focal plane array", 280, 170, heater=40.0, heater_set=5.0)
    n("Focal-plane radiator", "Focal-plane radiator", 0, 340, area=0.4, alpha=0.1, eps=0.8, f_earth=0.3)
    n("Readout electronics", "Readout electronics", 560, 170, heater=40.0, heater_set=-10.0)
    n("Image data processor", "Image data processor", 560, 340, heater=25.0, heater_set=-10.0)
    n("SWIR detector", "SWIR detector (MCT 2k x 2k)", 840, 0)
    n("Cryocooler cold tip", None, 1120, 0, kind="boundary", t_fixed=-153.0)
    n("SWIR imager (cooler, drive)", "SWIR imager", 840, 170, heater=60.0, heater_set=-10.0)
    n("Cooler radiator", None, 1120, 170, area=1.2, alpha=0.1, eps=0.8, f_earth=0.3)
    n("C&DH", "Command and data handling", 840, 340, heater=40.0, heater_set=-5.0)
    n("Communications", "Communications", 1120, 340, heater=50.0, heater_set=-10.0)
    n("Power electronics", "Electrical power", 840, 510)
    n("Battery", "Battery (Li-ion, 80 Ah)", 1120, 510, heater=40.0, heater_set=10.0)
    n("AOCS units", "AOCS", 560, 510, heater=50.0, heater_set=-10.0)
    n("Propulsion", "Propulsion", 280, 510, heater=60.0, heater_set=15.0)
    n("Bus radiator (+Y)", "Bus radiator (OSR)", 840, 680, area=2.6, alpha=0.1, eps=0.8, f_earth=0.3)
    n("Bus panels (MLI)", "Structure", 280, 680, area=22.0, alpha=0.015, eps=0.03, f_sun=0.3, f_earth=0.3)
    n("Solar array and sunshade", "Solar array panel", 1400, 510, area=24.0, alpha=0.9, eps=0.85, f_sun=0.5,
      f_earth=0.3)
    n("Ka-band antenna", "Ka-band antenna and gimbal", 1400, 340, area=1.0, alpha=0.3, eps=0.8, f_sun=0.3,
      f_earth=0.5)

    lk("Primary mirror", "Metering structure", "flexure mount", g=1.5)
    lk("Primary mirror", "Barrel and sunshade (MLI)", "barrel cavity", "radiative", gr=1.2)
    lk("Secondary mirror", "Metering structure", "hexapod and spider", g=0.3)
    lk("Metering structure", "Barrel and sunshade (MLI)", "barrel cavity", "radiative", gr=2.0)
    lk("Metering structure", "Optical bench", "kinematic instrument mount", g=0.5)
    lk("Optical bench", "Focal plane", "isolating FPA mount", g=0.1)
    lk("Optical bench", "Barrel and sunshade (MLI)", "instrument cavity", "radiative", gr=0.6)
    lk("Focal plane", "Focal-plane radiator", "heat pipe", g=0.6)
    lk("Readout electronics", "Bus radiator (+Y)", "heat pipe", g=3.0)
    lk("Readout electronics", "Optical bench", "brackets", g=0.2)
    lk("Image data processor", "Bus radiator (+Y)", "doubler", g=1.5)
    lk("SWIR detector", "Cryocooler cold tip", "cold finger", g=0.5)
    lk("SWIR imager (cooler, drive)", "Cooler radiator", "loop heat pipe", g=4.0)
    lk("SWIR imager (cooler, drive)", "Optical bench", "mount", g=0.1)
    for unit, g in (("C&DH", 2.5), ("Communications", 6.0), ("Power electronics", 3.0), ("AOCS units", 6.0)):
        lk(unit, "Bus radiator (+Y)", "doubler and heat pipes", g=g)
        lk(unit, "Bus panels (MLI)", "bus cavity", "radiative", gr=0.3)
    lk("Battery", "Bus radiator (+Y)", "own radiator patch", g=0.4)
    lk("Propulsion", "Bus panels (MLI)", "tank mounts", g=1.0)
    lk("Bus panels (MLI)", "Bus radiator (+Y)", "panel joints", g=3.0)
    lk("Metering structure", "Bus panels (MLI)", "isolating bipods", g=0.2)
    lk("Barrel and sunshade (MLI)", "Bus panels (MLI)", "sunshade attachment", g=0.3)
    lk("Solar array and sunshade", "Bus panels (MLI)", "array brackets", g=0.05)
    lk("Ka-band antenna", "Communications", "rotary joint and waveguide", g=0.05)
    s.named("Grace HR")["thermal"] = {"nodes": s.nodes, "links": s.links}

    # -- the development models -------------------------------------------------------------------------------
    p.settings.update({"thermal_margin_c": 5.0, "system_mass_margin": 0.20})
    p.system = {"items": s.items, "board_item": idp, "interfaces": s.lines, "mission": mission}
    now = snapshot(p.to_dict())

    def variant(drop: tuple[str, ...] = (), status: str = "tested", **changes: dict) -> list[dict]:
        out = copy.deepcopy(now["items"])
        gone = {i["id"] for i in out if i["name"] in drop}
        for _ in range(4):  # what is inside a dropped item goes with it
            gone |= {i["id"] for i in out if i.get("parent") in gone}
        out = [i for i in out if i["id"] not in gone]
        named = {i["name"]: i for i in out}
        for name, change in changes.items():
            named[name.replace("_", " ")].update(change)
        for i in out:
            i["status"] = status
        return out

    def model(level: str, rev: str, status: str, date: str, notes: str, item_list: list[dict] | None) -> dict:
        m = {"id": _id(), "level": level, "rev": rev, "status": status, "date": date, "notes": notes}
        if item_list is not None:
            m["snapshot"] = {**copy.deepcopy(now), "items": item_list}
        return m

    # avionics breadboard: single string, two detectors on the bench, no infrared imager, no thermal model
    bbm = variant(("SWIR imager",), **{"Detector module": {"qty": 2, "k_required": 0},
                                       "Readout electronics": {"qty": 2, "k_required": 0},
                                       "C&DH computer": {"qty": 1, "k_required": 0},
                                       "Ka-band modulator and TWTA": {"qty": 1, "k_required": 0}})
    for i in bbm:
        i.pop("thermal", None)
    # engineering model: a half-populated mosaic and an aluminium M1 mount
    em = variant(**{"Detector module": {"qty": 9, "k_required": 8},
                    "Readout electronics": {"qty": 9, "k_required": 8},
                    "M1 flexure mount": {"material": "Al 7075-T6", "mass": 4.0}})
    # the telescope's structural-thermal model: flight structure and thermal hardware, mass dummies for the optics
    stm = variant(status="integrated", **{"Primary mirror M1": {"material": "mass dummy (steel / Al)"},
                                          "Secondary mirror M2": {"material": "mass dummy"},
                                          "Tertiary mirror": {"material": "mass dummy"}})
    p.system = {
        **p.system,
        "models": [
            model("BBM", "A", "complete", "2026-02", "Avionics and image chain breadboard", bbm),
            model("EM", "A", "complete", "2026-09", "Engineering model: half the detector mosaic", em),
            model("STM", "A", "in test", "2026-12",
                  "Telescope and bus structural-thermal model: mass dummy mirrors, flight heaters", stm),
            model("PFM", "A", "in build", "2027-10",
                  "Protoflight: full mosaic, Ti M1 mount, SWIR imager on its cryocooler", None),
        ],
    }
    p.system["active_model"] = p.system["models"][3]["id"]
    return p
