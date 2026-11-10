"""Hand-calculated checks for the analysis and reliability engines."""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from powertree.analysis import analyze  # noqa: E402
from powertree.model import Project  # noqa: E402
from powertree.reliability import arrhenius_af, compute, k_of_n_reliability  # noqa: E402


def chain(vin=12.0, vout=3.3, eta=0.9, iq=0.0, load_a=1.0, mode="switching", dropout=0.0):
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": vin}])
    r = p.add_block("regulator", "R", {"iq": iq},
                    [{"name": "O", "vout": vout, "mode": mode, "eta": eta, "dropout": dropout}])
    l = p.add_block("load", "L", ports=[{"name": "VDD", "vnom": vout, "tol": 5, "typ": load_a, "max": load_a * 2}])
    p.connect(s.id, 0, r.id, 0)
    p.connect(r.id, 0, l.id, 0)
    return p, s, r, l


def test_switching_with_iq():
    p, s, r, l = chain(eta=0.9, iq=0.001)
    a = analyze(p)
    pout = 3.3
    pin = pout / 0.9 + 12 * 0.001
    br = a.blocks[r.id]
    assert br.pout == pytest.approx(pout)
    assert br.pin == pytest.approx(pin)
    assert br.pdiss == pytest.approx(pin - pout)
    assert br.p_iq == pytest.approx(0.012)
    assert br.iin == pytest.approx(pin / 12)
    assert a.blocks[s.id].pout == pytest.approx(pin)
    assert a.summary.eff == pytest.approx(pout / pin)
    # energy conservation: everything the source delivers ends up as heat
    heat = sum(b.pdiss for b in a.blocks.values())
    assert heat == pytest.approx(a.summary.p_source)


def test_linear_regulator_current_passthrough():
    p, s, r, l = chain(vin=5.0, vout=3.3, mode="linear", iq=50e-6, load_a=0.5, dropout=0.2)
    a = analyze(p)
    br = a.blocks[r.id]
    assert br.iin == pytest.approx(0.5 + 50e-6)
    assert br.pdiss == pytest.approx((5.0 - 3.3) * 0.5 + 5.0 * 50e-6)
    assert br.tj == pytest.approx(25 + br.pdiss * 30)  # default theta_ja = 30


def test_linear_dropout_violation_sags_and_flags():
    p, s, r, l = chain(vin=3.4, vout=3.3, mode="linear", dropout=0.3)
    a = analyze(p)
    assert a.blocks[l.id].inputs[0].v == pytest.approx(3.1)
    msgs = " ".join(i.message for i in a.issues)
    assert "dropout" in msgs and a.blocks[r.id].severity == "error"
    assert a.blocks[l.id].severity == "error"  # 3.1 V outside 3.3 +/-5 %


def test_efficiency_curve_interpolation():
    p, s, r, l = chain(load_a=0.5)
    r.ports[0]["eta_curve"] = "0.1:0.8, 1.0:0.9"
    a = analyze(p)
    eta = 0.8 + (0.9 - 0.8) * (0.5 - 0.1) / 0.9
    assert a.blocks[r.id].eff == pytest.approx(eta)


def test_cascade_current_multiplication():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 12}])
    b1 = p.add_block("regulator", "B1", {"iq": 0}, [{"name": "O", "vout": 5, "mode": "switching", "eta": 0.9}])
    b2 = p.add_block("regulator", "B2", {"iq": 0}, [{"name": "O", "vout": 1, "mode": "switching", "eta": 0.8}])
    l = p.add_block("load", "L", ports=[{"name": "V", "vnom": 1, "tol": 5, "typ": 2.0, "max": 2.0}])
    p.connect(s.id, 0, b1.id, 0)
    p.connect(b1.id, 0, b2.id, 0)
    p.connect(b2.id, 0, l.id, 0)
    a = analyze(p)
    i_b2 = 1 * 2.0 / (0.8 * 5)
    i_b1 = 5 * i_b2 / (0.9 * 12)
    assert a.blocks[b2.id].iin == pytest.approx(i_b2)
    assert a.blocks[b1.id].iin == pytest.approx(i_b1)
    assert a.summary.eff == pytest.approx(2.0 / (12 * i_b1))


def test_series_switch_drop_and_constant_power_load_converge():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 5.0}])
    sw = p.add_block("switch", "SW", {"vdrop": 0.0, "ron": 0.1, "iq": 0})
    l = p.add_block("load", "L", ports=[{"name": "V", "vnom": 5, "tol": 20, "model": "power", "typ": 5.0, "max": 5.0}])
    p.connect(s.id, 0, sw.id, 0)
    p.connect(sw.id, 0, l.id, 0)
    a = analyze(p)
    assert a.converged
    v = a.blocks[l.id].inputs[0].v
    i = a.blocks[l.id].inputs[0].i
    assert v * i == pytest.approx(5.0)            # constant power honoured
    assert v == pytest.approx(5.0 - 0.1 * i)      # drop consistent with current
    assert a.blocks[sw.id].pdiss == pytest.approx(i * i * 0.1)


def test_scenario_max_and_quantity():
    p, s, r, l = chain(load_a=1.0)
    l.params["quantity"] = 3
    p.settings["scenario"] = "max"
    a = analyze(p)
    assert a.blocks[l.id].iin == pytest.approx(1.0 * 2 * 3)


def test_unconnected_load_and_limits_reported():
    p, s, r, l = chain()
    p.connections.clear()
    a = analyze(p)
    assert any("not connected" in i.message for i in a.issues)
    p2, s2, r2, l2 = chain(load_a=3.0)
    r2.params["imax"] = 2.0
    r2.params["vin_max"] = 10.0
    msgs = " ".join(i.message for i in analyze(p2).issues)
    assert "exceeds limit" in msgs and "above maximum" in msgs


def test_overtemperature_flag():
    p, s, r, l = chain(load_a=2.0)
    r.params.update(theta_ja=200.0, tj_max=60.0)
    a = analyze(p)
    assert a.blocks[r.id].tj > 60 and a.blocks[r.id].severity == "error"


def test_roundtrip_json(tmp_path):
    p, *_ = chain()
    f = tmp_path / "x.json"
    p.save(str(f))
    q = Project.load(str(f))
    assert analyze(q).summary.p_source == pytest.approx(analyze(p).summary.p_source)


def test_loop_and_double_drive_rejected():
    p, s, r, l = chain()
    with pytest.raises(ValueError):
        p.connect(s.id, 0, r.id, 0)  # input already driven
    with pytest.raises(ValueError):
        p.connect(l.id, 0, r.id, 0)  # load has no outputs


# ----------------------------------------------------------- reliability
def test_series_mtbf_and_fit_mix():
    p, s, r, l = chain()
    r.params.update(rel_unit="MTBF (h)", rel_value=1e6, ea=0.0)
    l.params.update(rel_unit="FIT", rel_value=500.0, ea=0.0)
    rel = compute(p, analyze(p))
    lam = 1e-6 + 500e-9
    assert rel.lam_sys == pytest.approx(lam)
    assert rel.mtbf == pytest.approx(1 / lam)
    assert rel.r_mission == pytest.approx(math.exp(-lam * 8760))
    assert sum(b.share for b in rel.blocks) == pytest.approx(1.0)
    assert not [b for b in rel.blocks if b.kind == "source" and b.included]


def test_arrhenius_factor():
    assert arrhenius_af(0.7, 25, 25) == pytest.approx(1.0)
    expected = math.exp(0.7 / 8.617333262e-5 * (1 / 298.15 - 1 / 358.15))
    assert arrhenius_af(0.7, 25, 85) == pytest.approx(expected)
    assert 90 < expected < 100  # sanity: ~96x at 85 C vs 25 C for Ea = 0.7 eV


def test_thermal_derating_uses_analysed_tj():
    p, s, r, l = chain(load_a=2.0)
    r.params.update(rel_value=1e6, theta_ja=50.0, ea=0.7)
    a = analyze(p)
    rel = compute(p, a)
    row = next(b for b in rel.blocks if b.block_id == r.id)
    assert row.tj == pytest.approx(a.blocks[r.id].tj)
    assert row.af == pytest.approx(arrhenius_af(0.7, 25.0, row.tj))
    p.settings["thermal_derating"] = False
    assert next(b for b in compute(p, a).blocks if b.block_id == r.id).af == 1.0


def test_missing_data_excluded_with_note():
    p, s, r, l = chain()
    r.params["rel_value"] = 1e6
    rel = compute(p, analyze(p))
    assert any("no MTBF/FIT data" in n for n in rel.notes)


def test_redundancy_two_of_three_and_1of2():
    assert k_of_n_reliability(0.9, 2, 1) == pytest.approx(1 - 0.1 ** 2)
    assert k_of_n_reliability(0.9, 3, 2) == pytest.approx(3 * 0.81 * 0.1 + 0.729)
    p, s, r, l = chain()
    r.params.update(rel_value=1000.0, ea=0.0, rel_n=2, rel_k=1)
    l.params.update(rel_value=0.0)
    rel = compute(p, analyze(p))
    # 1-of-2 identical exponential units: MTBF = 1.5 / lambda
    assert rel.mtbf == pytest.approx(1500.0, rel=1e-3)
    assert rel.reliability(0.0) == pytest.approx(1.0)


def test_remove_port_reindexes_connections():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 12}])
    r = p.add_block("regulator", "R", {"iq": 0}, [
        {"name": "A", "vout": 5, "mode": "switching", "eta": 0.9},
        {"name": "B", "vout": 3, "mode": "switching", "eta": 0.9},
        {"name": "C", "vout": 1, "mode": "switching", "eta": 0.9}])
    l1 = p.add_block("load", "L1", ports=[{"name": "x", "vnom": 3, "tol": 5, "typ": 0.1, "max": 0.1}])
    l2 = p.add_block("load", "L2", ports=[{"name": "x", "vnom": 1, "tol": 5, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, r.id, 0)
    p.connect(r.id, 1, l1.id, 0)
    p.connect(r.id, 2, l2.id, 0)
    p.remove_port(r.id, 0)  # drop 'A': B becomes port 0, C port 1
    assert {(c.src_port, c.dst) for c in p.connections if c.src == r.id} == {(0, l1.id), (1, l2.id)}
    a = analyze(p)
    assert a.blocks[l1.id].inputs[0].v == pytest.approx(3.0)
    assert a.blocks[l2.id].inputs[0].v == pytest.approx(1.0)
    p.remove_port(r.id, 0)  # drop 'B': its wire to L1 disappears, C becomes port 0
    assert all(c.dst != l1.id for c in p.connections)
    assert [(c.src_port, c.dst) for c in p.connections if c.src == r.id] == [(0, l2.id)]
    with pytest.raises(ValueError):
        p.remove_port(r.id, 0)  # last port stays
