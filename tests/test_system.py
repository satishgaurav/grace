"""The spacecraft product tree: roll-ups, redundancy, temperatures, linked power-tree blocks and models."""
import copy
import math

import pytest

from grace import reliability as rel
from grace import system
from grace.analysis import analyze, subset_summary
from grace.example_satellite import build_satellite_example
from grace.model import Project


def project(*items: dict, **settings) -> Project:
    p = Project()
    p.settings.update({"mission_h": 10_000.0, **settings})
    p.system = {"items": list(items)}
    return p


def item(iid: str, parent: str | None = None, **kw) -> dict:
    return {"id": iid, "parent": parent, "name": iid, **kw}


def by_id(r: system.SystemResult) -> dict[str, system.ItemResult]:
    return {i.id: i for i in r.items}


def test_no_product_tree_no_result():
    assert system.compute(Project()) is None


def test_mass_rolls_up_with_quantities_and_maturity_margins():
    p = project(item("sat", mass=10.0, maturity="new"),
                item("box", "sat", qty=2, mass=1.0, maturity="modified"),
                item("screw", "box", qty=4, mass=0.01, maturity="off-the-shelf"),
                system_mass_margin=0.2)
    r = system.compute(p)
    box = by_id(r)["box"]
    assert box.mass == pytest.approx(2 * (1.0 + 4 * 0.01))
    assert box.mass_margin == pytest.approx(2 * (1.1 + 4 * 0.0105))
    assert r.mass == pytest.approx(10.0 + box.mass)
    assert r.mass_margin == pytest.approx(12.0 + box.mass_margin)
    assert r.mass_total == pytest.approx(r.mass_margin * 1.2)
    assert by_id(r)["box"].n_parts == 8


def test_over_allocation_is_an_error():
    r = system.compute(project(item("sat", mass=10.0, maturity="new", mass_alloc=11.0)))
    assert [i.severity for i in r.issues if i.item_id == "sat"] == ["error"]
    r = system.compute(project(item("sat", mass=10.0, maturity="new", mass_alloc=12.5)))
    assert not [i for i in r.issues if i.item_id == "sat"]


def test_series_failure_rates_and_one_shots():
    p = project(item("sat"), item("a", "sat", rel_model="failure rate", rel_unit="FIT", rel_value=1000.0),
                item("b", "sat", rel_model="one-shot", p_success=0.99, qty=2),
                item("c", "sat", rel_model="failure rate", rel_unit="MTBF (h)", rel_value=1e5, duty=0.5))
    r = system.compute(p)
    want = math.exp(-1e-6 * 1e4) * 0.99 ** 2 * math.exp(-1e-5 * 0.5 * 1e4)
    assert r.r_mission == pytest.approx(want)
    assert r.curve[0] == [0.0, 1.0]
    assert r.curve[-1][0] == pytest.approx(2e4)


def test_hot_and_cold_redundancy():
    lam_t = 1e-5 * 1e4
    hot = system.compute(project(item("w", qty=4, k_required=3, rel_model="failure rate", rel_unit="MTBF (h)",
                                      rel_value=1e5)))
    assert hot.r_mission == pytest.approx(rel.k_of_n_reliability(math.exp(-lam_t), 4, 3))
    cold = system.compute(project(item("obc", qty=2, k_required=1, redundancy="cold", rel_model="failure rate",
                                       rel_unit="MTBF (h)", rel_value=1e5, power=6.0)))
    assert cold.r_mission == pytest.approx((1 + lam_t) * math.exp(-lam_t))  # Poisson, one spare
    assert cold.power == pytest.approx(6.0)  # the spare is off
    both_on = system.compute(project(item("obc", qty=2, k_required=1, power=6.0)))
    assert both_on.power == pytest.approx(12.0)


def test_power_is_orbit_average():
    r = system.compute(project(item("sat"), item("tx", "sat", power=20.0, duty=0.1),
                               item("rw", "sat", qty=4, power=3.0)))
    assert r.power == pytest.approx(2.0 + 12.0)


def test_temperature_comes_from_the_nearest_prediction():
    p = project(item("sat", t_pred_min=-10.0, t_pred_max=40.0),
                item("ok", "sat", t_op_min=-40.0, t_op_max=85.0),
                item("tight", "sat", t_op_min=-15.0, t_op_max=45.0),
                item("box", "sat", t_pred_min=15.0, t_pred_max=25.0),
                item("hot", "box", t_op_min=0.0, t_op_max=20.0),
                thermal_margin_c=10.0)
    r = system.compute(p)
    res = by_id(r)
    assert res["ok"].t_env == [-10.0, 40.0] and res["ok"].t_margin == 30.0
    assert res["hot"].t_env == [15.0, 25.0] and res["hot"].t_margin == -5.0
    sev = {i.item_id: i.severity for i in r.issues if i.item_id}
    assert sev == {"tight": "warn", "hot": "error"}


def test_missing_data_is_listed_once():
    r = system.compute(project(item("sat"), item("a", "sat", mass=1.0), item("b", "sat")))
    info = [i.message for i in r.issues if i.severity == "info"]
    assert any("reliability data for 2" in m for m in info)
    assert any("No mass for 1" in m and "b" in m for m in info)
    assert by_id(r)["a"].rel_missing


def test_an_items_board_brings_its_failure_rate_and_power():
    p = build_satellite_example()
    a = analyze(p)
    pdhu = p.system["board_item"]
    r = system.compute(p, a)
    res = by_id(r)[pdhu]
    # its failure rates are taken at its hottest predicted temperature, not the project's ambient
    assert res.t_source == "thermal" and res.t_board == res.t_env[1]
    hot = copy.deepcopy(p.to_dict())
    hot["settings"]["ambient_c"] = res.t_env[1]
    hp = Project.from_dict(hot)
    whole = rel.compute(hp, analyze(hp))
    assert res.r_mission == pytest.approx(whole.reliability(p.settings["mission_h"]))
    # on in the imaging and downlink modes only
    assert res.share == pytest.approx(0.14)
    assert res.power == pytest.approx(a.summary.p_source * 0.14)
    assert res.has_rel and not res.rel_missing and res.n_blocks == len(p.blocks)


def test_boards_stored_in_items_count_the_same():
    """The board shown and a board kept in its item give the same roll-up."""
    p = build_satellite_example()
    before = system.compute(p)
    d = p.to_dict()
    pdhu = d["system"]["board_item"]
    board = {k: d.pop(k) for k in system.BOARD_KEYS}
    next(i for i in d["system"]["items"] if i["id"] == pdhu)["board"] = board
    d["system"]["board_item"] = None
    q = Project.from_dict(d)
    assert not q.blocks
    after = system.compute(q)
    assert after.r_mission == pytest.approx(before.r_mission)
    assert after.power == pytest.approx(before.power)
    assert set(system.board_dicts(d)) == {pdhu, None}


def test_power_lines_carry_what_they_feed_and_check_the_supply():
    p = build_satellite_example()
    r = system.compute(p)
    res = by_id(r)
    eps = next(i["id"] for i in p.system["items"] if i["name"] == "Electrical power")
    pdhu = p.system["board_item"]
    line = next(x for x in r.interfaces if x.b == pdhu and x.type == "power")
    assert line.power == pytest.approx(res[pdhu].power)
    assert res[eps].power_out == pytest.approx(sum(x.power for x in r.interfaces if x.a == eps and x.type == "power"))
    assert not [x for x in r.issues if "power line" in x.message]
    # a 28 V line into the 12 V board, and a unit left without power
    p.system["interfaces"] = [dict(x, v=28.0) if x["b"] == pdhu and x["type"] == "power" else x
                              for x in p.system["interfaces"]
                              if not (x["type"] == "power" and res[x["b"]].name == "AOCS")]
    msgs = [x.message for x in system.compute(p).issues]
    assert any("28 V but its board's supply is 12 V" in m for m in msgs)
    assert any(m.startswith("No power line into") and "Reaction wheel" in m for m in msgs)


def test_data_lines_keep_their_rate():
    r = system.compute(build_satellite_example())
    video = next(x for x in r.interfaces if x.label == "video")
    assert video.type == "data" and video.rate == 1.2e9


def test_example_rolls_up_and_flags_the_detector():
    p = build_satellite_example()
    r = system.compute(p)
    assert 60 < r.mass < 100 and 0.3 < r.r_mission < 1.0
    assert {i.name for i in r.items} >= {"Primary mirror M1", "Reaction wheel", "Fastener M4"}
    assert any(x.severity == "warn" and "CMOS detector" in x.message for x in r.issues)
    assert set(r.by_discipline) >= {"optics", "mechanical", "electronics", "thermal"}


def test_project_keeps_its_system_through_save_and_load():
    p = build_satellite_example()
    q = Project.from_dict(p.to_dict())
    assert q.system == p.system
    assert "system" not in Project().to_dict()


def test_models_keep_snapshots_and_compare():
    d = build_satellite_example().to_dict()
    models = d["system"]["models"]
    assert [system.model_label(m) for m in models] == ["BBM rev A", "EM rev A", "EM rev B", "QM rev A", "FM rev A"]
    active = d["system"]["active_model"]
    assert all(("snapshot" in m) == (m["id"] != active) for m in models)
    assert system.model_view(d, active) is d
    with pytest.raises(KeyError):
        system.model_view(d, "nope")

    c = system.compare(d, models[1]["id"], active)
    assert (c["a"]["label"], c["b"]["label"]) == ("EM rev A", "EM rev B")
    changed = {x["name"]: {f["key"] for f in x["fields"]} for x in c["items"]}
    assert changed == {"M1 bipod flexure": {"mass", "material", "t_op_min", "t_op_max"},
                       "M2 focus mechanism": {"mass", "rel_value"}}
    assert c["blocks"] == {"added": [], "removed": [], "changed": []}

    assert c["status_only"] == 0

    c = system.compare(d, models[0]["id"], active)
    assert ("FPA heater", "added") in {(x["name"], x["change"]) for x in c["items"]}
    assert "MLI blanket" not in {x["name"] for x in c["items"]}  # only its status changed
    assert c["status_only"] == 1
    assert c["a"]["r_mission"] < c["b"]["r_mission"]  # the breadboard is single string
    c = system.compare(d, active, models[3]["id"])  # the QM: planned, same design
    assert c["items"] == [] and c["status_only"] == len(d["system"]["items"])


def test_compare_sees_power_tree_changes_but_not_moves():
    d = build_satellite_example().to_dict()
    m0 = d["system"]["models"][0]
    m0["snapshot"]["blocks"][0]["x"] += 100  # moved on the canvas: no design change
    m0["snapshot"]["blocks"][1]["name"] = "BUCK old"
    m0["snapshot"]["interfaces"].pop()
    m0["snapshot"]["items"][1]["x"] = 999  # moved on its diagram: no design change
    gone = m0["snapshot"]["blocks"].pop()["id"]
    m0["snapshot"]["connections"] = [c for c in m0["snapshot"]["connections"] if gone not in (c["src"], c["dst"])]
    c = system.compare(d, m0["id"], d["system"]["active_model"])
    assert c["blocks"]["changed"] == ["Payload data handling unit: BUCK"]
    assert len(c["blocks"]["added"]) == 1 and not c["blocks"]["removed"]
    assert c["interfaces"]["added"] == ["mechanical Baffle - Metering structure (baffle ring)"]
    assert m0["snapshot"]["items"][1]["name"] not in {x["name"] for x in c["items"]}


@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    from grace.server.app import create_app
    return TestClient(create_app(web_dist=None))


def test_api_system(api):
    d = api.get("/api/example", params={"name": "satellite"}).json()
    assert d["system"]["items"]
    res = api.post("/api/analyze", json=d).json()
    assert res["system"]["mass"] > 0 and res["system"]["items"][0]["depth"] == 0
    assert api.post("/api/analyze", json=Project().to_dict()).json()["system"] is None
    ms = d["system"]["models"]
    c = api.post("/api/system/compare", json={"project": d, "a": ms[0]["id"], "b": ms[1]["id"]}).json()
    assert c["a"]["label"] == "BBM rev A"
    assert api.post("/api/system/compare", json={"project": d, "a": "x", "b": ms[1]["id"]}).status_code == 404
    schema = api.get("/api/schema").json()["system"]
    assert "Reliability" in schema["item_fields"] and schema["model_names"]["STM"]
    assert schema["interface_type_fields"]["power"] == ["v", "p"]
    maturity = next(f for f in schema["item_fields"]["Mass"] if f["key"] == "maturity")
    assert len(maturity["labels"]) == len(maturity["choices"])


def test_export_has_the_product_tree():
    from grace import export
    p = build_satellite_example()
    tabs = {title: (header, rows) for title, header, rows in export.results(p)}
    header, rows = tabs["Product tree"]
    assert rows[0][0] == "Grace EO-1" and rows[1][0] == "Grace EO-1 / RC telescope"
    assert rows[-1][0].startswith("TOTAL with 20%")
    assert any("CMOS detector" in m for _, m in tabs["Issues"][1])
    assert "Product tree" in export.to_csv(p)
    header, rows = tabs["Interfaces"]
    assert ["data", "Focal plane assembly", "Payload data handling unit", "video"] == rows[next(
        n for n, r in enumerate(rows) if r[3] == "video")][:4]
