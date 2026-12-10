"""The mission (orbit, cases, modes) and the thermal network, alone and as they feed the system roll-up."""
import math

import pytest

from grace import system, thermal
from grace.example_satellite import build_satellite_example
from grace.mission import SIGMA, Case, eclipse_fraction, orbit
from grace.model import Project

K0 = 273.15


def case(solar=0.0, albedo=0.0, ir=0.0, eclipse=0.0, beta=0.0) -> dict[str, Case]:
    return {"hot": Case("hot", beta, solar, albedo, ir, eclipse)}


def node(nid, **kw):
    return {"id": nid, "name": nid, **kw}


def t(res, nid, c="hot"):
    return next(n for n in res.nodes if n.id == nid).t[c]


def test_a_radiating_plate_balances_what_it_dissipates():
    r = thermal.solve({"nodes": [node("p", area=1.0, eps=1.0, q=100.0)]}, case(), 0.0, {})
    assert t(r, "p") + K0 == pytest.approx((100.0 / SIGMA) ** 0.25, rel=1e-6)


def test_a_sun_facing_black_plate():
    r = thermal.solve({"nodes": [node("p", area=1.0, alpha=1.0, eps=1.0, f_sun=1.0)]}, case(solar=1361.0), 0.0, {})
    assert t(r, "p") + K0 == pytest.approx((1361.0 / SIGMA) ** 0.25, rel=1e-6)
    # half the orbit in shadow: half the heat on average
    r = thermal.solve({"nodes": [node("p", area=1.0, alpha=1.0, eps=1.0, f_sun=1.0)]},
                      case(solar=1361.0, eclipse=0.5), 0.0, {})
    assert t(r, "p") + K0 == pytest.approx((1361.0 / 2 / SIGMA) ** 0.25, rel=1e-6)


def test_conduction_and_boundaries():
    net = {"nodes": [node("u", q=10.0), node("b", kind="boundary", t_fixed=20.0)],
           "links": [{"id": "l", "a": "u", "b": "b", "kind": "conductive", "g": 2.0}]}
    r = thermal.solve(net, case(), 0.0, {})
    assert t(r, "u") == pytest.approx(25.0)
    assert r.links[0].flow["hot"] == pytest.approx(10.0)
    # an internal unit on a radiator: the heat flows through the link
    net = {"nodes": [node("u", q=100.0), node("r", area=1.0, eps=1.0)],
           "links": [{"id": "l", "a": "u", "b": "r", "g": 1.0}]}
    r = thermal.solve(net, case(), 0.0, {})
    assert t(r, "u") - t(r, "r") == pytest.approx(100.0)


def test_radiative_links():
    net = {"nodes": [node("u", q=50.0), node("r", area=1.0, eps=1.0)],
           "links": [{"id": "l", "a": "u", "b": "r", "kind": "radiative", "gr": 0.5}]}
    r = thermal.solve(net, case(), 0.0, {})
    tu, tr = t(r, "u") + K0, t(r, "r") + K0
    assert SIGMA * 0.5 * (tu ** 4 - tr ** 4) == pytest.approx(50.0, rel=1e-6)


def test_a_heater_holds_its_set_point_while_it_can():
    need = SIGMA * K0 ** 4  # a 1 m^2 black plate at 0 degC
    r = thermal.solve({"nodes": [node("p", area=1.0, eps=1.0, heater=500.0, heater_set=0.0)]}, case(), 0.0, {})
    assert t(r, "p") == pytest.approx(0.0, abs=1e-6)
    assert r.heater["hot"] == pytest.approx(need, rel=1e-6)
    # too small: it runs flat out and the plate settles colder
    r = thermal.solve({"nodes": [node("p", area=1.0, eps=1.0, heater=100.0, heater_set=0.0)]}, case(), 0.0, {})
    assert r.heater["hot"] == pytest.approx(100.0)
    assert t(r, "p") + K0 == pytest.approx((100.0 / SIGMA) ** 0.25, rel=1e-6)
    # warm enough without it: off
    r = thermal.solve({"nodes": [node("p", area=1.0, eps=1.0, q=400.0, heater=100.0, heater_set=0.0)]},
                      case(), 0.0, {})
    assert r.heater["hot"] == 0.0


def test_a_node_with_no_way_to_lose_heat_is_reported():
    net = {"nodes": [node("a", q=5.0), node("b"), node("r", area=1.0, eps=1.0)],
           "links": [{"id": "l", "a": "a", "b": "b", "g": 1.0}]}
    r = thermal.solve(net, case(), 0.0, {})
    assert set(r.floating) == {"a", "b"} and t(r, "a") is None and t(r, "r") is not None
    assert r.issues


def test_orbit():
    o = orbit({"altitude_km": 600.0, "beta_hot": 0.0, "beta_cold": 80.0})
    assert o.period_min == pytest.approx(96.5, abs=0.1)
    assert o.cases["hot"].eclipse * o.period_min == pytest.approx(35.5, abs=0.3)
    assert o.cases["cold"].eclipse == 0.0  # beyond beta* (66 deg at 600 km): always in the sun
    assert eclipse_fraction(600.0, 60.0) < eclipse_fraction(600.0, 30.0) < eclipse_fraction(600.0, 0.0)
    assert o.earth_view == pytest.approx((6371 / 6971) ** 2)


def sat(*items, **system_kw) -> Project:
    p = Project()
    p.system = {"items": list(items), **system_kw}
    return p


def test_modes_set_operating_shares_and_mode_power():
    a = {"id": "a", "name": "a", "power": 10.0}
    b = {"id": "b", "name": "b", "power": 30.0, "qty": 2}
    modes = [{"id": "m1", "name": "Standby", "share": 0.75, "on": ["a"]},
             {"id": "m2", "name": "Downlink", "share": 0.25, "on": ["a", "b"]}]
    r = system.compute(sat(a, b, mission={"modes": modes}))
    res = {i.id: i for i in r.items}
    assert res["a"].share == 1.0 and res["b"].share == 0.25
    assert r.power == pytest.approx(10.0 + 2 * 30.0 * 0.25)
    assert [(m.name, m.power) for m in r.modes] == [("Standby", 10.0), ("Downlink", 70.0)]
    assert r.mission["cases"]["hot"]["mode"] == "m2" and r.mission["cases"]["cold"]["mode"] == "m1"
    # shares not adding up to 100 %: averaged over their total, and said
    modes[0]["share"] = 0.5
    r = system.compute(sat(a, b, mission={"modes": modes}))
    assert {i.id: i for i in r.items}["b"].share == pytest.approx(1 / 3)
    assert any("add up to 75" in x.message for x in r.issues)


def test_thermal_temperatures_replace_entered_ones_and_take_the_case_modes_heat():
    unit = {"id": "u", "name": "Unit", "parent": "s", "power": 20.0, "t_pred_min": 0.0, "t_pred_max": 10.0,
            "t_op_min": -20.0, "t_op_max": 50.0}
    s = {"id": "s", "name": "Sat", "thermal": {
        "nodes": [node("n1", item="u"), node("rad", area=0.2, eps=0.8)],
        "links": [{"id": "l", "a": "n1", "b": "rad", "g": 2.0}]}}
    modes = [{"id": "on", "name": "On", "share": 0.5, "on": ["u"]}, {"id": "off", "name": "Off", "share": 0.5, "on": []}]
    r = system.compute(sat(s, unit, mission={"modes": modes}))
    u = {i.id: i for i in r.items}["u"]
    tr = r.thermal[0]
    n1 = next(n for n in tr.nodes if n.id == "n1")
    assert n1.dissipation == {"hot": 20.0, "cold": 0.0}
    assert u.t_source == "thermal" and u.t_env == [round(n1.t["cold"], 2), round(n1.t["hot"], 2)]
    # without modes the orbit-average power heats it in both cases
    r = system.compute(sat(s, {**unit, "duty": 0.5}))
    n1 = next(n for n in r.thermal[0].nodes if n.id == "n1")
    assert n1.dissipation == {"hot": 10.0, "cold": 10.0}


def test_children_dissipate_into_their_nearest_node():
    s = {"id": "s", "name": "Sat", "thermal": {"nodes": [node("n", item="box", area=1.0, eps=1.0)]}}
    box = {"id": "box", "name": "Box", "parent": "s", "qty": 1}
    card = {"id": "card", "name": "Card", "parent": "box", "qty": 3, "power": 2.0}
    loose = {"id": "loose", "name": "Loose", "parent": "s", "power": 5.0}
    r = system.compute(sat(s, box, card, loose))
    assert r.thermal[0].nodes[0].dissipation["hot"] == pytest.approx(6.0)
    assert any("5 W (hot case) dissipated" in x.message for x in r.issues)


def test_the_example_satellite():
    p = build_satellite_example()
    r = system.compute(p)
    res = {i.name: i for i in r.items}
    assert [m.name for m in r.modes] == ["Standby", "Imaging", "Downlink", "Focus adjust", "Safe"]
    downlink = next(m for m in r.modes if m.name == "Downlink")
    safe = next(m for m in r.modes if m.name == "Safe")
    assert r.mission["cases"]["hot"]["mode"] == downlink.id and r.mission["cases"]["cold"]["mode"] == safe.id
    # the units sit inside their limits with the thermal network's temperatures, heaters doing the cold case
    for name in ("Payload data handling unit", "OBC module", "X-band transmitter", "Battery string (8s Li-ion)"):
        assert res[name].t_source in ("thermal", "parent") and res[name].t_margin > 0, name
    assert res["CMOS detector"].t_source == "parent"
    assert r.heater_power["cold"] > r.heater_power["hot"] > 0
    assert r.thermal[0].converged and not r.thermal[0].floating
    assert not [x for x in r.issues if x.severity == "error"]
    # the board is taken at the PDHU's hot-case temperature
    assert res["Payload data handling unit"].t_board == res["Payload data handling unit"].t_env[1]


def test_models_compare_thermal_networks():
    d = build_satellite_example().to_dict()
    models = d["system"]["models"]
    cmp = system.compare(d, models[0]["id"], d["system"]["active_model"])
    assert cmp["thermal"] == ["Grace EO-1"]  # the breadboard had none
    assert not any(f["key"] == "thermal" for row in cmp["items"] for f in row["fields"])
    assert math.isfinite(cmp["b"]["power"])


def test_the_large_telescope_example():
    from grace.example_large_eo import build_large_eo_example
    p = build_large_eo_example()
    r = system.compute(p)
    res = {i.name: i for i in r.items}
    assert 2500 < r.mass < 3500 and r.mass_total < 4100
    assert not [x for x in r.issues if x.severity != "info"], [x.message for x in r.issues]
    t = r.thermal[0]
    assert t.converged and not t.floating
    temps = {n.name: n.t for n in t.nodes}
    assert temps["Primary mirror"] == {"hot": pytest.approx(20.0), "cold": pytest.approx(20.0)}  # held warm
    assert temps["SWIR detector"]["hot"] < -140
    assert r.heater_power["cold"] > r.heater_power["hot"] > 0
    imaging_downlink = next(m for m in r.modes if m.name == "Imaging and downlink")
    assert r.mission["cases"]["hot"]["mode"] == imaging_downlink.id
    assert res["Detector module"].qty == 18 and res["Image data processor"].n_blocks > 0
    assert [system.model_label(m) for m in p.system["models"]] == ["BBM rev A", "EM rev A", "STM rev A", "PFM rev A"]
    cmp = system.compare(p.to_dict(), p.system["models"][0]["id"], p.system["active_model"])
    assert any(x["name"] == "SWIR imager" and x["change"] == "added" for x in cmp["items"])


def test_the_example_endpoint_serves_it():
    from fastapi.testclient import TestClient
    from grace.server.app import create_app
    d = TestClient(create_app()).get("/api/example?name=large-eo").json()
    assert d["system"]["items"][0]["name"] == "Grace HR"
