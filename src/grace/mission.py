"""The mission every discipline works against: the orbit, the thermal environment of its hot and cold cases, and
the operating modes.

A project's ``system.mission`` holds the orbit and environment (MISSION_FIELDS) and ``modes``: each a share of the
mission and the items that are on in it ({id, name, share, on: [item id, ...]}). With modes, an item that uses
power runs for the share of the modes it is on in (its own "operating share" is then not used); without modes,
each item's operating share stands.

The hot case takes the mode that dissipates most, the cold case the one that dissipates least, unless the mission
names them. The orbit gives the eclipse of each case (beta angle) and how much of the Earth a nadir face sees.

First-order and orbit-averaged, for the early phases (as ESA's CDF studies do): eclipse from a cylindrical
shadow, albedo averaged over the sunlit arc.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .model import FieldSpec

R_EARTH = 6371.0  # km
MU = 398600.4418  # km^3/s^2
SIGMA = 5.670374e-8  # W/m^2/K^4

MISSION_FIELDS: dict[str, list[FieldSpec]] = {
    "Orbit": [
        FieldSpec("altitude_km", "Altitude", "float", 600.0, "km", 1.0, 150, 50000, 1,
                  tip="Circular orbit. Sets the period, the eclipse and how much Earth a nadir face sees."),
        FieldSpec("inclination_deg", "Inclination", "float", 97.8, "°", 1.0, 0, 180, 2,
                  tip="For the record (a sun-synchronous orbit at 600 km is about 97.8°); the cases below set "
                      "the sun angle."),
    ],
    "Hot case": [
        FieldSpec("beta_hot", "Beta angle", "float", 35.0, "°", 1.0, 0, 90, 1,
                  tip="Sun to orbit-plane angle in the hot case: usually the highest of the year (least eclipse)."),
        FieldSpec("solar_hot", "Solar flux", "float", 1414.0, "W/m²", 1.0, 0, 3000, 0,
                  tip="1414 W/m² at winter solstice (ECSS-E-ST-10-04)."),
        FieldSpec("albedo_hot", "Albedo", "float", 0.35, "", 1.0, 0, 1, 2),
        FieldSpec("ir_hot", "Earth IR", "float", 258.0, "W/m²", 1.0, 0, 500, 0),
        FieldSpec("hot_mode", "Mode", "str", "",
                  tip="The mode the hot case runs in. Empty: the one that dissipates most."),
    ],
    "Cold case": [
        FieldSpec("beta_cold", "Beta angle", "float", 15.0, "°", 1.0, 0, 90, 1,
                  tip="The lowest of the year (longest eclipse)."),
        FieldSpec("solar_cold", "Solar flux", "float", 1322.0, "W/m²", 1.0, 0, 3000, 0,
                  tip="1322 W/m² at summer solstice."),
        FieldSpec("albedo_cold", "Albedo", "float", 0.25, "", 1.0, 0, 1, 2),
        FieldSpec("ir_cold", "Earth IR", "float", 218.0, "W/m²", 1.0, 0, 500, 0),
        FieldSpec("cold_mode", "Mode", "str", "",
                  tip="The mode the cold case runs in. Empty: the one that dissipates least."),
    ],
}
MISSION_DEFAULTS = {f.key: f.default for fs in MISSION_FIELDS.values() for f in fs}

MODE_FIELDS = [
    FieldSpec("name", "Mode", "str", "New mode"),
    FieldSpec("share", "Share of mission", "float", 0.0, "%", 0.01, 0, 1, 1,
              tip="How much of the mission is spent in this mode. The shares should add up to 100 %."),
    FieldSpec("notes", "Notes", "str", ""),
]


@dataclass
class Case:
    """One thermal case: its environment and the eclipse it sees."""
    name: str  # hot | cold
    beta: float  # deg
    solar: float  # W/m^2
    albedo: float
    ir: float  # W/m^2
    eclipse: float  # share of the orbit in shadow
    mode: str | None = None  # mode id the case runs in (None: no modes)


@dataclass
class ModeResult:
    id: str
    name: str
    share: float
    power: float = 0.0  # W while in this mode, all units on in it


@dataclass
class MissionResult:
    altitude_km: float
    period_min: float
    earth_view: float  # view factor of a nadir face to the Earth
    beta_star: float  # deg: above this beta there is no eclipse
    cases: dict[str, Case] = field(default_factory=dict)
    modes: list[ModeResult] = field(default_factory=list)
    shares_sum: float = 0.0


def mission_of(system: dict) -> dict:
    m = system.get("mission")
    return {**MISSION_DEFAULTS, **(m if isinstance(m, dict) else {})}


def modes_of(system: dict) -> list[dict]:
    m = system.get("mission")
    modes = m.get("modes", []) if isinstance(m, dict) else []
    return [x for x in modes if isinstance(x, dict) and x.get("id")]


def eclipse_fraction(altitude_km: float, beta_deg: float) -> float:
    """Share of a circular orbit in the Earth's (cylindrical) shadow."""
    a = R_EARTH + altitude_km
    beta = math.radians(abs(beta_deg))
    if math.sin(beta) >= R_EARTH / a:
        return 0.0
    x = math.sqrt(altitude_km ** 2 + 2 * R_EARTH * altitude_km) / (a * math.cos(beta))
    return math.acos(min(1.0, x)) / math.pi


def orbit(m: dict) -> MissionResult:
    h = float(m.get("altitude_km") or MISSION_DEFAULTS["altitude_km"])
    a = R_EARTH + h
    res = MissionResult(h, 2 * math.pi * math.sqrt(a ** 3 / MU) / 60.0, (R_EARTH / a) ** 2,
                        math.degrees(math.asin(R_EARTH / a)))
    for c in ("hot", "cold"):
        beta = float(m.get(f"beta_{c}", MISSION_DEFAULTS[f"beta_{c}"]))
        res.cases[c] = Case(c, beta, float(m.get(f"solar_{c}", 0.0)), float(m.get(f"albedo_{c}", 0.0)),
                            float(m.get(f"ir_{c}", 0.0)), eclipse_fraction(h, beta))
    return res
