"""Hand-calculated checks for the analysis and reliability engines."""

import math
import os

import pytest

from grace.analysis import analyze, status_label, subset_summary
from grace.model import Project
from grace.reliability import (arrhenius_af, base_rate, compute, fmt_fit, fmt_mission, hypoexp_survival,
                                   k_of_n_reliability)


def chain(
    vin=12.0, vout=3.3, eta=0.9, iq=0.0, load_a=1.0, mode="switching", dropout=0.0
):
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": vin}])
    r = p.add_block(
        "regulator",
        "R",
        {"iq": iq},
        [{"name": "O", "vout": vout, "mode": mode, "eta": eta, "dropout": dropout}],
    )
    l = p.add_block(
        "load",
        "L",
        ports=[
            {"name": "VDD", "vnom": vout, "tol": 5, "typ": load_a, "max": load_a * 2}
        ],
    )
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
    p, s, r, l = chain(
        vin=5.0, vout=3.3, mode="linear", iq=50e-6, load_a=0.5, dropout=0.2
    )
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
    b1 = p.add_block(
        "regulator",
        "B1",
        {"iq": 0},
        [{"name": "O", "vout": 5, "mode": "switching", "eta": 0.9}],
    )
    b2 = p.add_block(
        "regulator",
        "B2",
        {"iq": 0},
        [{"name": "O", "vout": 1, "mode": "switching", "eta": 0.8}],
    )
    l = p.add_block(
        "load", "L", ports=[{"name": "V", "vnom": 1, "tol": 5, "typ": 2.0, "max": 2.0}]
    )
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
    l = p.add_block(
        "load",
        "L",
        ports=[
            {
                "name": "V",
                "vnom": 5,
                "tol": 20,
                "model": "power",
                "typ": 5.0,
                "max": 5.0,
            }
        ],
    )
    p.connect(s.id, 0, sw.id, 0)
    p.connect(sw.id, 0, l.id, 0)
    a = analyze(p)
    assert a.converged
    v = a.blocks[l.id].inputs[0].v
    i = a.blocks[l.id].inputs[0].i
    assert v * i == pytest.approx(5.0)  # constant power honoured
    assert v == pytest.approx(5.0 - 0.1 * i)  # drop consistent with current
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


def test_mtbf_megahours_unit():
    assert base_rate("MTBF (Mh)", 12.2) == pytest.approx(1 / 12.2e6)
    assert base_rate("MTBF (Mh)", 12.2) == pytest.approx(base_rate("MTBF (h)", 12.2e6))
    assert base_rate("FIT", 0.24) == pytest.approx(0.24e-9)


def test_fmt_fit_keeps_sub_unity_precision():
    assert fmt_fit(0.24) == "0.24"
    assert fmt_fit(0.1) == "0.1"
    assert fmt_fit(81.97) == "82.0"
    assert fmt_fit(1234.56) == "1,234.6"
    assert fmt_fit(0.0) == "0.0"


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
    assert k_of_n_reliability(0.9, 2, 1) == pytest.approx(1 - 0.1**2)
    assert k_of_n_reliability(0.9, 3, 2) == pytest.approx(3 * 0.81 * 0.1 + 0.729)
    p, s, r, l = chain()
    r.params.update(rel_value=1000.0, ea=0.0, rel_n=2, rel_k=1)
    l.params.update(rel_value=0.0)
    rel = compute(p, analyze(p))
    # 1-of-2 identical exponential units: MTBF = 1.5 / lambda
    assert rel.mtbf == pytest.approx(1500.0, rel=1e-3)
    assert rel.reliability(0.0) == pytest.approx(1.0)


# ------------------------------------------------------ block state
def test_load_off_draws_nothing_idle_uses_idle_field():
    p, s, r, l = chain(load_a=1.0)
    l.ports[0]["idle"] = 0.1

    l.params["state"] = "off"
    a = analyze(p)
    assert a.blocks[l.id].iin == 0.0 and a.blocks[l.id].pin == 0.0
    assert status_label(a.blocks[l.id]) == "OFF"
    assert not any(i.block_id == l.id for i in a.issues)  # no stray warnings

    l.params["state"] = "idle"
    a = analyze(p)
    assert a.blocks[l.id].iin == pytest.approx(0.1)
    assert status_label(a.blocks[l.id]) == "Idle"

    l.params["state"] = "on"
    a = analyze(p)
    assert a.blocks[l.id].iin == pytest.approx(1.0)


def test_regulator_off_skips_its_own_checks_and_blocks_downstream():
    p, s, r, l = chain(load_a=1.0)
    r.params.update(
        state="off", vin_min=100.0
    )  # would normally fail "Vin below minimum"
    a = analyze(p)
    br = a.blocks[r.id]
    assert br.pdiss == 0.0 and br.p_iq == 0.0 and status_label(br) == "OFF"
    assert not any("below minimum" in i.message for i in a.issues)
    assert a.blocks[l.id].inputs[0].v is None  # downstream sees the rail as unpowered


def test_regulator_idle_uses_idle_iq():
    p, s, r, l = chain(iq=1e-3)
    r.params.update(state="idle", iq_idle=1e-5)
    a = analyze(p)
    assert a.blocks[r.id].p_iq == pytest.approx(12.0 * 1e-5)


# ------------------------------------------------------ system states (operating modes)
def test_block_state_resolution_overrides_and_fallback():
    p, s, r, l = chain(load_a=1.0)
    assert p.block_state(l.id) == "on"  # no system states at all -> base field

    p.add_system_state("STANDBY")
    p.add_system_state("IMAGING")
    l.state_overrides["STANDBY"] = "off"

    p.settings["active_system_state"] = "STANDBY"
    assert p.block_state(l.id) == "off"  # override wins

    p.settings["active_system_state"] = "IMAGING"
    assert p.block_state(l.id) == "on"  # no override for IMAGING -> falls back to base

    p.settings["active_system_state"] = None
    assert p.block_state(l.id) == "on"  # no active state -> base field


def test_system_state_solver_integration():
    p, s, r, l = chain(load_a=1.0)
    p.add_system_state("STANDBY")
    p.add_system_state("IMAGING")
    l.state_overrides["STANDBY"] = "off"

    p.settings["active_system_state"] = "STANDBY"
    assert analyze(p).blocks[l.id].iin == 0.0

    p.settings["active_system_state"] = "IMAGING"
    assert analyze(p).blocks[l.id].iin == pytest.approx(1.0)


def test_add_system_state_rejects_empty_and_duplicate():
    p = Project()
    p.add_system_state("STANDBY")
    with pytest.raises(ValueError):
        p.add_system_state("STANDBY")
    with pytest.raises(ValueError):
        p.add_system_state("   ")


def test_rename_system_state_moves_overrides_and_active_pointer():
    p, s, r, l = chain()
    p.add_system_state("STANDBY")
    l.state_overrides["STANDBY"] = "idle"
    p.settings["active_system_state"] = "STANDBY"

    p.rename_system_state("STANDBY", "SAFE_MODE")
    assert p.system_states == ["SAFE_MODE"]
    assert l.state_overrides == {"SAFE_MODE": "idle"}
    assert p.settings["active_system_state"] == "SAFE_MODE"


def test_remove_system_state_clears_overrides_and_active_pointer():
    p, s, r, l = chain()
    p.add_system_state("STANDBY")
    l.state_overrides["STANDBY"] = "off"
    p.settings["active_system_state"] = "STANDBY"

    p.remove_system_state("STANDBY")
    assert p.system_states == []
    assert l.state_overrides == {}
    assert p.settings["active_system_state"] is None


def test_system_states_roundtrip_json(tmp_path):
    p, s, r, l = chain()
    p.add_system_state("A")
    p.add_system_state("B")
    l.state_overrides["A"] = "idle"
    p.settings["active_system_state"] = "B"
    f = tmp_path / "x.json"
    p.save(str(f))
    q = Project.load(str(f))
    assert q.system_states == ["A", "B"]
    assert q.settings["active_system_state"] == "B"
    l2 = next(b for b in q.blocks.values() if b.id == l.id)
    assert l2.state_overrides == {"A": "idle"}


# ------------------------------------------------------ redundant sources
def two_sources_into(mode, fit_a=100.0, fit_b=100.0):
    p = Project()
    a = p.add_block("source", "A", ports=[{"name": "12V", "v": 12.0, "imax": 5.0}])
    b = p.add_block("source", "B", ports=[{"name": "12V", "v": 12.0, "imax": 5.0}])
    for blk, fit in ((a, fit_a), (b, fit_b)):
        blk.params.update(rel_unit="FIT", rel_value=fit, ea=0.0, in_rel=True)
    reg = p.add_block("regulator", "REG", {"iq": 0})
    reg.params["vin_redundancy"] = mode
    p.connect(a.id, 0, reg.id, 0, priority=0)
    p.connect(b.id, 0, reg.id, 0, priority=1)
    ld = p.add_block(
        "load",
        "L",
        ports=[{"name": "VDD", "vnom": 3.3, "tol": 50, "typ": 0.01, "max": 0.01}],
    )
    p.connect(reg.id, 0, ld.id, 0)
    return p, a, b, reg, ld


def test_connect_rejects_second_driver_unless_redundant():
    p, s, r, l = chain()
    s2 = p.add_block("source", "S2", ports=[{"name": "V", "v": 12}])
    with pytest.raises(ValueError):
        p.connect(s2.id, 0, r.id, 0)  # 'single' mode (default): rejected
    r.params["vin_redundancy"] = "hot_shared"
    p.connect(s2.id, 0, r.id, 0)  # now allowed
    assert len([c for c in p.connections if c.dst == r.id]) == 2


def test_cold_standby_failover():
    p, a, b, reg, ld = two_sources_into("cold_standby")
    res = analyze(p)
    assert res.blocks[a.id].outputs[0].i > 0 and res.blocks[b.id].outputs[0].i == 0

    a.params["state"] = "off"
    res = analyze(p)
    assert res.blocks[a.id].outputs[0].i == 0
    assert res.blocks[b.id].outputs[0].i > 0
    assert res.blocks[reg.id].vin == pytest.approx(12.0)


def test_hot_shared_equal_and_proportional_split():
    p, a, b, reg, ld = two_sources_into("hot_shared")
    res = analyze(p)
    ia, ib = res.blocks[a.id].outputs[0].i, res.blocks[b.id].outputs[0].i
    assert ia == pytest.approx(ib)

    for c in p.connections:
        if c.src == b.id:
            p.set_connection_meta(c, share=2.0)
    res = analyze(p)
    ia, ib = res.blocks[a.id].outputs[0].i, res.blocks[b.id].outputs[0].i
    assert ib == pytest.approx(2 * ia)


def test_source_group_reliability_formulas():
    lam = 100e-9  # FIT=100, per hour
    t = 10_000.0

    p, a, b, reg, ld = two_sources_into("cold_standby")
    p.settings["dormant_ratio"] = 0.0  # a spare that can't fail while it waits: the textbook formula
    rel = compute(p)
    assert rel.reliability(t) == pytest.approx(hypoexp_survival([lam, lam], t))
    assert rel.mtbf == pytest.approx(2.0 / lam, rel=1e-6)  # Erlang(2, lam) MTBF
    members = [row for row in rel.blocks if row.in_group]
    assert len(members) == 2 and sum(row.share for row in rel.blocks) == pytest.approx(
        1.0
    )

    p, a, b, reg, ld = two_sources_into("hot_standby")
    rel = compute(p)
    expected = 1 - (1 - math.exp(-lam * t)) ** 2
    assert rel.reliability(t) == pytest.approx(expected)
    assert rel.mtbf == pytest.approx(1.5 / lam, rel=1e-6)  # 1-of-2 active-parallel MTBF


# ------------------------------------------------------ negative-voltage rails
def test_inverting_charge_pump_positive_vin_negative_vout():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "5V", "v": 5.0}])
    cp = p.add_block("regulator", "CP", {"iq": 0},
                     [{"name": "VOUT", "vout": -5.0, "mode": "switching", "eta": 0.8}])
    l = p.add_block("load", "L", ports=[{"name": "VDD", "vnom": -5.0, "tol": 10, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, cp.id, 0)
    p.connect(cp.id, 0, l.id, 0)
    a = analyze(p)
    r = a.blocks[cp.id]
    assert r.iin == pytest.approx((5.0 * 0.1) / 0.8 / 5.0)  # positive input current
    assert r.pout == pytest.approx(0.5) and r.pin == pytest.approx(0.625)
    assert r.pdiss == pytest.approx(0.125)
    assert a.blocks[l.id].inputs[0].v == pytest.approx(-5.0)
    assert not a.issues


def test_negative_ldo_negative_vin_negative_vout():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "-5V", "v": -5.0}])
    ldo = p.add_block("regulator", "LDO", {"iq": 0},
                      [{"name": "VOUT", "vout": -3.0, "mode": "linear", "dropout": 0.2}])
    l = p.add_block("load", "L", ports=[{"name": "VDD", "vnom": -3.0, "tol": 10, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, ldo.id, 0)
    p.connect(ldo.id, 0, l.id, 0)
    a = analyze(p)
    r = a.blocks[ldo.id]
    assert r.iin == pytest.approx(0.1)  # linear passthrough, sign-agnostic
    assert r.pin == pytest.approx(0.5) and r.pout == pytest.approx(0.3)
    assert r.pdiss == pytest.approx(0.2)
    assert not a.issues


def test_negative_ldo_dropout_sags_toward_zero():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "-3V", "v": -3.0}])
    ldo = p.add_block("regulator", "LDO", {"iq": 0},
                      [{"name": "VOUT", "vout": -3.0, "mode": "linear", "dropout": 0.5}])
    l = p.add_block("load", "L", ports=[{"name": "VDD", "vnom": -2.5, "tol": 50, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, ldo.id, 0)
    p.connect(ldo.id, 0, l.id, 0)
    a = analyze(p)
    assert a.blocks[ldo.id].outputs[0].v == pytest.approx(-2.5)  # sags toward 0, not past -3.0
    assert any("dropout" in i.message for i in a.issues)


def test_negative_load_tolerance_range_not_inverted():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": -3.3}])
    l = p.add_block("load", "L", ports=[{"name": "VDD", "vnom": -3.3, "tol": 5, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, l.id, 0)
    assert not analyze(p).issues  # -3.3 V is within +/-5% of -3.3 V

    s.ports[0]["v"] = -3.6
    msgs = " ".join(i.message for i in analyze(p).issues)
    assert "outside" in msgs


def test_negative_vin_min_threshold_enforced():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "-7V", "v": -7.0}])
    r = p.add_block("regulator", "R", {"iq": 0, "vin_min": -6.0, "vin_max": -2.0},
                    [{"name": "VOUT", "vout": -3.0, "mode": "linear", "dropout": 0.2}])
    p.connect(s.id, 0, r.id, 0)
    msgs = " ".join(i.message for i in analyze(p).issues)
    assert "below minimum" in msgs


# ------------------------------------------------------ uncontrolled sources
def test_uncontrolled_source_follows_voltage_corner():
    p = Project()
    s = p.add_block(
        "source",
        "BUS",
        ports=[
            {
                "name": "28V",
                "regulation": "uncontrolled",
                "v": 28.0,
                "v_min": 22.0,
                "v_typ": 28.0,
                "v_max": 38.0,
                "imax": 10.0,
            }
        ],
    )
    l = p.add_block(
        "load",
        "L",
        ports=[{"name": "VDD", "vnom": 28.0, "tol": 50, "typ": 1.0, "max": 1.0}],
    )
    p.connect(s.id, 0, l.id, 0)
    for corner, expected in (("min", 22.0), ("typ", 28.0), ("max", 38.0)):
        p.settings["source_corner"] = corner
        a = analyze(p)
        assert a.blocks[s.id].outputs[0].v == pytest.approx(expected)
        assert a.blocks[l.id].inputs[0].v == pytest.approx(expected)


def test_controlled_source_ignores_voltage_corner():
    p, s, r, l = chain(vin=12.0)
    p.settings["source_corner"] = "min"  # s is "controlled" by default - unaffected
    assert analyze(p).blocks[s.id].outputs[0].v == pytest.approx(12.0)


# ------------------------------------------------------ selection subset summary
def fanout_tree():
    p = Project()
    src = p.add_block("source", "SRC", ports=[{"name": "5V", "v": 5.0}])
    buck = p.add_block(
        "regulator",
        "BUCK",
        {"iq": 0},
        [{"name": "O", "vout": 3.3, "mode": "switching", "eta": 0.9}],
    )
    ldo = p.add_block(
        "regulator", "LDO", {"iq": 0}, [{"name": "O", "vout": 1.8, "mode": "linear"}]
    )
    l1 = p.add_block(
        "load",
        "L1",
        ports=[{"name": "VDD", "vnom": 3.3, "tol": 10, "typ": 1.0, "max": 1.0}],
    )
    l2 = p.add_block(
        "load",
        "L2",
        ports=[{"name": "VDD", "vnom": 1.8, "tol": 10, "typ": 0.5, "max": 0.5}],
    )
    for b in (buck, ldo, l1, l2):
        b.params.update(rel_unit="FIT", rel_value=100.0, ea=0.0)
    p.connect(src.id, 0, buck.id, 0)
    p.connect(buck.id, 0, ldo.id, 0)
    p.connect(buck.id, 0, l1.id, 0)
    p.connect(ldo.id, 0, l2.id, 0)
    return p, src, buck, ldo, l1, l2


def test_subset_power_summary_matches_block_results():
    p, src, buck, ldo, l1, l2 = fanout_tree()
    a = analyze(p)
    s = subset_summary(a, p, {ldo.id, l2.id})
    assert s.p_in_external == pytest.approx(
        a.blocks[ldo.id].pin
    )  # the only edge crossing into the subset
    assert s.p_heat == pytest.approx(a.blocks[ldo.id].pdiss + a.blocks[l2.id].pdiss)
    assert s.p_load == pytest.approx(a.blocks[l2.id].pin)
    assert s.eff == pytest.approx(s.p_load / s.p_in_external)
    assert (
        s.p_in_internal == 0.0 and s.p_out_external == 0.0
    )  # no source, no edges leaving the subset


def test_subset_efficiency_counts_power_passed_on_and_loads_inside():
    p, src, buck, ldo, l1, l2 = fanout_tree()
    a = analyze(p)
    s = subset_summary(a, p, {buck.id, l1.id})  # buck feeds L1 inside and the LDO outside
    assert s.p_out_external == pytest.approx(a.blocks[ldo.id].pin) and s.p_load == pytest.approx(a.blocks[l1.id].pin)
    assert s.eff == pytest.approx((s.p_out_external + s.p_load) / s.p_in_external)
    assert s.eff == pytest.approx(a.blocks[buck.id].eff)  # the section's only loss is the buck's


def test_subset_reliability_equals_sum_of_member_fit():
    p, src, buck, ldo, l1, l2 = fanout_tree()
    a = analyze(p)
    full = compute(p, a)
    sub = compute(p, a, block_ids={ldo.id, l2.id})
    by_name = {r.name: r for r in full.blocks}
    assert sub.fit == pytest.approx(by_name["LDO"].fit + by_name["L2"].fit)
    assert {r.name for r in sub.blocks} == {"LDO", "L2"}


def test_subset_with_partial_redundant_group_falls_back_to_series():
    p, a_src, b_src, reg, ld = two_sources_into("cold_standby")
    a = analyze(p)
    full = compute(p, a)
    group_members = [r for r in full.blocks if r.in_group]
    assert len(group_members) == 2  # sanity: the full computation forms the group

    # select only one of the two redundant sources + the regulator: the group can't form (A is missing)
    sub = compute(p, a, block_ids={b_src.id, reg.id})
    b_row = next(r for r in sub.blocks if r.block_id == b_src.id)
    assert not b_row.in_group
    assert sub.fit == pytest.approx(
        b_row.fit
    )  # treated as plain series, not as a redundant pair


def test_remove_port_reindexes_connections():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 12}])
    r = p.add_block(
        "regulator",
        "R",
        {"iq": 0},
        [
            {"name": "A", "vout": 5, "mode": "switching", "eta": 0.9},
            {"name": "B", "vout": 3, "mode": "switching", "eta": 0.9},
            {"name": "C", "vout": 1, "mode": "switching", "eta": 0.9},
        ],
    )
    l1 = p.add_block(
        "load", "L1", ports=[{"name": "x", "vnom": 3, "tol": 5, "typ": 0.1, "max": 0.1}]
    )
    l2 = p.add_block(
        "load", "L2", ports=[{"name": "x", "vnom": 1, "tol": 5, "typ": 0.1, "max": 0.1}]
    )
    p.connect(s.id, 0, r.id, 0)
    p.connect(r.id, 1, l1.id, 0)
    p.connect(r.id, 2, l2.id, 0)
    p.remove_port(r.id, 0)  # drop 'A': B becomes port 0, C port 1
    assert {(c.src_port, c.dst) for c in p.connections if c.src == r.id} == {
        (0, l1.id),
        (1, l2.id),
    }
    a = analyze(p)
    assert a.blocks[l1.id].inputs[0].v == pytest.approx(3.0)
    assert a.blocks[l2.id].inputs[0].v == pytest.approx(1.0)
    p.remove_port(r.id, 0)  # drop 'B': its wire to L1 disappears, C becomes port 0
    assert all(c.dst != l1.id for c in p.connections)
    assert [(c.src_port, c.dst) for c in p.connections if c.src == r.id] == [(0, l2.id)]
    with pytest.raises(ValueError):
        p.remove_port(r.id, 0)  # last port stays


def test_move_port_reorders_but_keeps_wiring():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 12}])
    r = p.add_block(
        "regulator",
        "R",
        {"iq": 0},
        [
            {"name": "A", "vout": 5, "mode": "switching", "eta": 0.9},
            {"name": "B", "vout": 3, "mode": "switching", "eta": 0.9},
            {"name": "C", "vout": 1, "mode": "switching", "eta": 0.9},
        ],
    )
    lb = p.add_block("load", "LB", ports=[{"name": "x", "vnom": 3, "tol": 5, "typ": 0.1, "max": 0.1}])
    lc = p.add_block("load", "LC", ports=[{"name": "x", "vnom": 1, "tol": 5, "typ": 0.1, "max": 0.1}])
    p.connect(s.id, 0, r.id, 0)
    p.connect(r.id, 1, lb.id, 0)  # B -> LB
    p.connect(r.id, 2, lc.id, 0)  # C -> LC

    p.move_port(r.id, 1, -1)  # move 'B' up above 'A'
    assert [port["name"] for port in r.ports] == ["B", "A", "C"]
    wires = {c.dst: c.src_port for c in p.connections if c.src == r.id}
    assert r.ports[wires[lb.id]]["name"] == "B"  # LB's wire followed B to its new index
    assert r.ports[wires[lc.id]]["name"] == "C"  # C didn't move, its wire is untouched

    # out-of-range moves (top/bottom boundary) are a no-op, not an error
    p.move_port(r.id, 0, -1)
    assert [port["name"] for port in r.ports] == ["B", "A", "C"]


def test_same_part_number_shares_reliability_data():
    p = Project()
    a = p.add_block("regulator", "A", {"mpn": "LT3033"})
    b = p.add_block("regulator", "B", {"mpn": " lt3033 "})
    own = p.add_block("regulator", "OWN", {"mpn": "LT3033", "rel_own": True, "rel_value": 5.0})
    other = p.add_block("regulator", "OTHER", {"mpn": "LT3045"})
    blank = p.add_block("regulator", "BLANK")
    a.params.update(rel_unit="FIT", rel_value=0.24, t_ref=55.0, ea=0.7, rel_source="90% CL", rel_n=2)
    assert p.push_part_reliability(a.id) == 1
    assert (b.get("rel_unit"), b.get("rel_value"), b.get("t_ref"), b.get("rel_source")) == ("FIT", 0.24, 55.0, "90% CL")
    assert b.get("rel_n") == 1  # redundancy belongs to the block, not the part
    assert own.get("rel_value") == 5.0 and other.get("rel_value") == 0.0 and blank.get("rel_value") == 0.0
    assert p.push_part_reliability(own.id) == 0 and p.push_part_reliability(blank.id) == 0
    assert b.get("rel_value") == 0.24

    # a block newly given the part number adopts the existing data; clearing an override does too
    blank.params["mpn"] = "LT3033"
    assert p.link_part_reliability(blank.id) == 1 and blank.get("rel_value") == 0.24
    own.params["rel_own"] = False
    assert p.link_part_reliability(own.id) == 1 and own.get("rel_value") == 0.24

    # no peer has data yet: the block's own data is shared out instead
    c = p.add_block("regulator", "C", {"mpn": "LT3045", "rel_value": 1e6})
    assert p.link_part_reliability(c.id) == 1 and other.get("rel_value") == 1e6


def test_mission_shown_in_hours_or_years():
    assert fmt_mission(8760.0) == "8760 h"
    assert fmt_mission(43800.0, "y") == "5 y"
    assert fmt_mission(13140.0, "y") == "1.5 y"
    p, s, r, l = chain()
    r.params.update(rel_value=1e6, ea=0.0)
    p.settings.update(mission_h=43800.0, mission_unit="y")
    rel = compute(p, analyze(p))
    assert rel.mission_h == 43800.0 and rel.mission_label == "5 y"  # unit is display-only


def test_set_state_on_many_blocks_at_once():
    p = Project()
    a, b, c = (p.add_block("load", n) for n in "ABC")
    p.add_system_state("STANDBY")
    b.state_overrides["STANDBY"] = "on"
    assert p.set_block_states([a.id, b.id], "off") == 2
    assert (a.get("state"), b.get("state"), c.get("state")) == ("off", "off", "on")
    assert p.set_block_states([a.id, b.id], "idle", "STANDBY") == 2
    assert a.state_overrides == {"STANDBY": "idle"} and b.state_overrides == {"STANDBY": "idle"}
    assert p.set_block_states([a.id, b.id], "idle", "STANDBY") == 0
    assert p.set_block_states([a.id, c.id], "base", "STANDBY") == 1
    assert a.state_overrides == {} and c.state_overrides == {}


def test_global_and_project_part_libraries(tmp_path):
    import json
    from grace.library import (BUILTIN, copy_to_scope, delete_part, instantiate, load_library, save_part,
                                   template_from_block)
    home = str(tmp_path / "grace")  # stands in for the library/ folder
    src = Project()
    b = src.add_block("regulator", "VDD_TX", {"mpn": "LT3033", "rel_unit": "FIT", "rel_value": 0.24,
                                              "t_ref": 55.0, "state": "off"})
    b.state_overrides["STANDBY"] = "idle"
    b.ports[0]["vout"] = 2.15

    # global: library/library.json, seen by any project
    g = template_from_block(b, "LT3033 2.15V", "LDOs")
    assert g.scope == "global" and g.key == "user_lt3033_2_15v" and "state" not in g.params
    assert save_part(g, base=home) is False
    assert save_part(g, base=home) is True  # same name replaces, no duplicate
    other = Project()
    lib = load_library(other, home)
    assert len(lib) == len(BUILTIN) + 1 and lib[-1].scope == "global" and lib[-1].category == "LDOs"
    nb = instantiate(other, lib[-1])
    assert (nb.get("mpn"), nb.get("t_ref"), nb.get("state"), nb.state_overrides) == ("LT3033", 55.0, "on", {})
    nb.params["rel_value"] = 9.0
    assert load_library(other, home)[-1].params["rel_value"] == 0.24  # placed block is a copy

    # project (local): library/projects/<id>.json; the project file holds only the id
    local = template_from_block(b, "LT3033 2.15V", "LDOs", scope="project")
    assert local.key == "proj_lt3033_2_15v"  # same name can exist in both libraries
    save_part(local, src, home)
    assert (tmp_path / "grace" / "projects" / f"{src.id}.json").is_file()
    f = tmp_path / "moved" / "renamed.json"
    f.parent.mkdir()
    src.save(str(f))
    saved = json.loads(f.read_text())
    assert "parts" not in saved and saved["id"] == src.id
    reopened = Project.load(str(f))
    assert reopened.id == src.id and not reopened.id_unsaved
    keys = [t.key for t in load_library(reopened, home)]
    assert "proj_lt3033_2_15v" in keys and "user_lt3033_2_15v" in keys
    assert "proj_lt3033_2_15v" not in [t.key for t in load_library(Project(), home)]
    assert load_library(reopened, home)[-1].ports[0]["vout"] == 2.15

    # an older project file without an id gets a fresh one, written on the next save
    legacy = Project.from_dict({k: v for k, v in saved.items() if k != "id"})
    assert legacy.id != src.id and legacy.id_unsaved

    # copy between libraries, then delete from each
    up = copy_to_scope(load_library(reopened, home)[-1], "global")
    assert up.key == "user_lt3033_2_15v" and save_part(up, base=home) is True
    assert delete_part(load_library(reopened, home)[-1], reopened, home)
    assert [t.scope for t in load_library(reopened, home)][-1] == "global"
    assert delete_part(g, base=home) and not delete_part(g, base=home)
    assert len(load_library(reopened, home)) == len(BUILTIN)


# ------------------------------------------- failure severity (ECSS-Q-ST-30C criticality)
def _sensor_tree():
    """12V -> MAIN -> {VDD_TX, PRE_MS -> VLABG_MS} -> SENSOR (3 rails); every block 100 FIT, no derating."""
    p = Project()
    s = p.add_block("source", "12V", ports=[{"name": "V", "v": 12.0}])
    reg = lambda n, v: p.add_block("regulator", n, {"rel_unit": "FIT", "rel_value": 100.0, "ea": 0.0},
                                   [{"name": "O", "vout": v, "mode": "linear", "dropout": 0.1}])
    main, tx, pre, labg = reg("MAIN", 5.0), reg("VDD_TX", 2.15), reg("PRE_MS", 4.0), reg("VLABG_MS", 2.85)
    sensor = p.add_block("load", "SENSOR", {"rel_unit": "FIT", "rel_value": 100.0, "ea": 0.0},
                         [{"name": n, "vnom": v, "tol": 5, "typ": 0.01, "max": 0.01}
                          for n, v in (("VDD_TX", 2.15), ("VLABG_MS", 2.85))])
    p.connect(s.id, 0, main.id, 0)
    p.connect(main.id, 0, tx.id, 0)
    p.connect(main.id, 0, pre.id, 0)
    p.connect(pre.id, 0, labg.id, 0)
    p.connect(tx.id, 0, sensor.id, 0)
    p.connect(labg.id, 0, sensor.id, 1)
    return p, main, tx, pre, labg, sensor


MAJOR, MINOR = "3 Major - major mission degradation", "4 Minor - minor degradation / negligible"
CRITICAL, CATASTROPHIC = "2 Critical - loss of mission", "1 Catastrophic - failure propagation"


def test_severity_default_auto_is_loss_of_mission_everywhere():
    p, *_ = _sensor_tree()
    rel = compute(p, analyze(p))
    assert {b.severity_label for b in rel.blocks if b.included} == {"2SP"}
    assert rel.full is None and rel.no_major is None
    assert rel.fit == pytest.approx(500.0)
    assert all(b.critical_item for b in rel.blocks if b.included)  # single point, severity <= 3


def test_major_rail_and_its_dedicated_upstream_leave_the_loss_of_mission_figure():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params["severity"] = MAJOR
    rel = compute(p, analyze(p))
    by = {b.name: b for b in rel.blocks}
    assert by["VLABG_MS"].severity == 3
    assert by["PRE_MS"].severity == 3 and "level 3 from VLABG_MS" in by["PRE_MS"].note  # auto, ECSS 5.4.1f
    assert [by[n].severity for n in ("MAIN", "VDD_TX", "SENSOR")] == [2, 2, 2]
    assert rel.fit == pytest.approx(300.0)  # MAIN + VDD_TX + SENSOR
    assert rel.r_mission == pytest.approx(math.exp(-300e-9 * 8760))
    assert rel.full is not None and rel.full.fit == pytest.approx(500.0) and rel.no_major is None
    assert by["VLABG_MS"].share == 0.0 and by["VLABG_MS"].critical_item  # single point, major
    assert sum(b.share for b in rel.blocks) == pytest.approx(1.0)


def test_three_success_levels():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params["severity"] = MINOR
    pre.params["severity"] = MAJOR  # explicit, and not below VLABG_MS's level, so it stays 3
    rel = compute(p, analyze(p))
    assert rel.fit == pytest.approx(300.0)
    assert rel.no_major.fit == pytest.approx(400.0) and rel.full.fit == pytest.approx(500.0)
    by = {b.name: b for b in rel.blocks}
    assert not by["VLABG_MS"].critical_item and by["PRE_MS"].critical_item


def test_explicit_level_raised_when_its_loss_takes_out_a_more_severe_block():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    pre.params["severity"] = MINOR  # but it is VLABG_MS's only input, and VLABG_MS is level 2
    rel = compute(p, analyze(p))
    pre_row = next(b for b in rel.blocks if b.name == "PRE_MS")
    assert pre_row.severity == 2 and "takes out VLABG_MS (level 2)" in pre_row.note
    assert rel.fit == pytest.approx(500.0) and rel.full is None


def test_catastrophic_counts_in_mission_but_upstream_inherits_only_level_2():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params["severity"] = CATASTROPHIC  # its failure propagates
    rel = compute(p, analyze(p))
    by = {b.name: b for b in rel.blocks}
    assert by["VLABG_MS"].severity == 1 and by["VLABG_MS"].critical
    assert by["PRE_MS"].severity == 2  # losing its supply is loss of VLABG_MS, not propagation
    assert rel.fit == pytest.approx(500.0)


def test_redundant_block_is_R_and_a_critical_item_only_through_its_criticality_number():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    tx.params.update(rel_n=2, rel_k=1)
    rel = compute(p, analyze(p))
    row = next(b for b in rel.blocks if b.name == "VDD_TX")
    m = row.modes[0]
    assert row.severity_label == "2R" and m.severity_label == "2R"
    assert m.pn == 3 and m.cn == 9 and row.critical_item  # 2 x 100 FIT over 8760 h ~ 1.8e-3: occasional
    tx.params["rel_value"] = 0.1
    m = next(b for b in compute(p, analyze(p)).blocks if b.name == "VDD_TX").modes[0]
    assert m.pn == 1 and m.cn == 3 and not m.critical_item  # extremely remote, redundant: not critical


def test_severity_uses_whole_project_for_a_subset():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params["severity"] = MAJOR
    sub = compute(p, analyze(p), block_ids={pre.id})  # PRE_MS alone: still level 3 - it only feeds VLABG_MS
    assert next(b for b in sub.blocks if b.name == "PRE_MS").severity == 3


# ------------------------------------------------------------- FMEA / FMECA failure modes
def test_no_failure_modes_is_one_loss_of_function_mode():
    p, *_ = _sensor_tree()
    rel = compute(p, analyze(p))
    main = next(b for b in rel.blocks if b.name == "MAIN")
    assert [(m.mode, m.share, m.effect) for m in main.modes] == [("Loss of function", 1.0, "loss of output")]
    assert len(rel.fmeca) == 5 and rel.fit == pytest.approx(500.0)


def test_shares_below_100_leave_remainder_as_loss_of_output():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params["failure_modes"] = [{"mode": "Pass element short", "share": 0.3, "effect": "overvoltage on output"}]
    modes = next(b for b in compute(p, analyze(p)).blocks if b.name == "VLABG_MS").modes
    assert [(m.effect, round(m.share, 3)) for m in modes] == [("overvoltage on output", 0.3), ("loss of output", 0.7)]


def test_short_on_input_of_a_major_rail_collapses_the_shared_rail():
    """VLABG_MS is level 3, but 20 % of its failures short its input: that pulls PRE_MS's output down -
    and, with PRE_MS not containing shorts, MAIN's rail too, which also feeds VDD_TX (level 2)."""
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params.update(severity=MAJOR, failure_modes=[
        {"mode": "Input cap short", "share": 0.2, "effect": "short on input rail", "detection": "OCP telemetry"}])
    pre.params["contains_faults"] = False
    rel = compute(p, analyze(p))
    labg_row = next(b for b in rel.blocks if b.name == "VLABG_MS")
    short = next(m for m in labg_row.modes if m.effect == "short on input rail")
    assert short.level == 2 and short.propagates and set(short.hits) == {"MAIN", "PRE_MS", "VDD_TX"}
    assert short.detection == "OCP telemetry" and short.critical_item
    assert "takes out MAIN, PRE_MS, VDD_TX (level 2)" in labg_row.note
    # loss of mission: MAIN, VDD_TX, SENSOR (300) + the propagating 20 % of VLABG_MS (20)
    assert rel.fit == pytest.approx(320.0)
    assert rel.full.fit == pytest.approx(500.0)  # nothing fails: all modes counted once


def test_a_short_stops_at_a_supplier_that_contains_it():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params.update(severity=MAJOR,
                       failure_modes=[{"mode": "Short", "share": 0.2, "effect": "short on input rail"}])
    rel = compute(p, analyze(p))  # PRE_MS is a regulator: contains shorts by default
    short = next(m for b in rel.blocks if b.name == "VLABG_MS" for m in b.modes if m.effect != "loss of output")
    assert short.hits == ["PRE_MS"] and short.level == 3  # PRE_MS only feeds the level-3 rail
    assert rel.fit == pytest.approx(300.0)


def test_overvoltage_damages_every_consumer_including_a_multi_rail_load():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    labg.params.update(severity=MAJOR,
                       failure_modes=[{"mode": "Pass element short", "share": 0.1, "effect": "overvoltage on output"}])
    rel = compute(p, analyze(p))
    ov = next(m for b in rel.blocks if b.name == "VLABG_MS" for m in b.modes if m.effect != "loss of output")
    assert ov.hits == ["SENSOR"] and ov.level == 2
    assert rel.fit == pytest.approx(310.0)


def test_short_defeats_redundancy():
    """Hot-shared pair feeding one rail: one leg shorting the shared output takes the rail down for both."""
    p = Project()
    s = p.add_block("source", "BUS", ports=[{"name": "V", "v": 12.0}])
    legs = [p.add_block("regulator", f"PSU{i}", {"rel_unit": "FIT", "rel_value": 1000.0, "ea": 0.0},
                        [{"name": "O", "vout": 5.0, "mode": "switching", "eta": 0.9}]) for i in (1, 2)]
    load = p.add_block("load", "LOAD", {"rel_unit": "FIT", "rel_value": 0.0},
                       [{"name": "VIN", "vnom": 5.0, "tol": 5, "typ": 0.1, "max": 0.1, "redundancy": "hot_shared"}])
    for leg in legs:
        p.connect(s.id, 0, leg.id, 0)
        p.connect(leg.id, 0, load.id, 0)
    t = 8760.0
    r_leg = math.exp(-1000e-9 * t)
    assert compute(p, analyze(p)).r_mission == pytest.approx(1 - (1 - r_leg) ** 2)
    for leg in legs:
        leg.params["failure_modes"] = [{"mode": "Output short", "share": 0.1, "effect": "short on output rail"}]
    rel = compute(p, analyze(p))
    r_open = math.exp(-900e-9 * t)
    assert rel.r_mission == pytest.approx((1 - (1 - r_open) ** 2) * math.exp(-2 * 100e-9 * t))
    short = next(m for m in rel.blocks[1].modes if m.effect == "short on output rail")
    assert short.single_point and short.severity_label == "2SP"


def test_degraded_mode_uses_its_own_severity():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    tx.params["failure_modes"] = [{"mode": "Noise above spec", "share": 0.5, "effect": "degraded", "severity": MINOR}]
    rel = compute(p, analyze(p))
    assert rel.fit == pytest.approx(450.0) and rel.full.fit == pytest.approx(500.0)


def test_fmeca_criticality_numbers_follow_ecss_q_st_30_02():
    from grace.reliability import probability_number
    assert [probability_number(x)[0] for x in (0.5, 0.1, 1e-2, 1e-3, 1e-4, 1e-5, 1e-7)] == [4, 3, 3, 2, 2, 1, 1]
    p, *_ = _sensor_tree()
    p.settings["mission_h"] = 1e6  # 100 FIT over 1e6 h -> P ~ 0.095: occasional
    m = compute(p, analyze(p)).fmeca[0]
    assert (m.sn, m.pn, m.cn) == (3, 3, 9) and m.critical_item


def test_failure_modes_shared_by_part_number_are_copies():
    p, main, tx, pre, labg, sensor = _sensor_tree()
    for b in (tx, labg):
        b.params["mpn"] = "LT3045"
    tx.params["failure_modes"] = [{"mode": "Short", "share": 0.2, "effect": "short on input rail"}]
    p.push_part_reliability(tx.id)
    assert labg.params["failure_modes"] == tx.params["failure_modes"]
    assert labg.params["failure_modes"] is not tx.params["failure_modes"]


# ------------------------------------------------------------- web part lookup (part_agent)
LT3045_RESULT = {
    "part_number": "LT3045", "manufacturer": "Analog Devices",
    "description": "20 V, 500 mA ultralow-noise LDO", "datasheet_url": "https://www.analog.com/lt3045.pdf",
    "kind": "regulator",
    "regulator": {"topology": "linear", "vin_min_v": 1.8, "vin_max_v": 20.0, "iq_a": 0.0022,
                  "outputs": [{"name": "OUT", "vout_v": None, "vout_min_v": 0.0, "vout_max_v": 15.0,
                               "imax_a": 0.5, "efficiency": None, "dropout_v": 0.26}]},
    "switch": {"ron_ohm": None, "imax_a": None, "vdrop_v": None, "iq_a": None, "current_limited": None},
    "load": {"rails": [], "power_typ_w": None},
    "thermal": {"theta_ja_c_per_w": 34.0, "tj_max_c": 125.0},
    "reliability": {"value": 0.24, "unit": "FIT", "reference_temp_c": 55.0, "confidence_level_pct": 60.0,
                    "activation_energy_ev": 0.7, "method": "BiCMOS life test", "source_url": "https://www.analog.com/rel"},
    "failure_modes": [{"mode": "Pass element short", "share": 0.15, "effect": "overvoltage on output",
                       "source": "FMD-2016"}],
    "sources": [{"field": "reliability.value", "url": "https://www.analog.com/rel", "quote": "FIT Rate (60% CL, 55 C) 0.1"}],
    "notes": "MSOP package",
}


class _FakeStream:
    def __init__(self, response, events=()):
        self.response, self.events = response, events

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.response


class _FakeClient:
    """Stands in for anthropic.Anthropic(): returns the queued responses in order and records each request."""

    def __init__(self, *responses):
        from types import SimpleNamespace
        self.queue, self.calls = list(responses), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw):
        from types import SimpleNamespace
        self.calls.append(kw)
        events = [SimpleNamespace(type="content_block_start",
                                  content_block=SimpleNamespace(type="server_tool_use", name="web_search"))]
        return _FakeStream(self.queue.pop(0), events)


def _response(stop_reason, text=None, searches=1):
    from types import SimpleNamespace
    content = [SimpleNamespace(type="server_tool_use", name="web_search")]
    if text is not None:
        content.append(SimpleNamespace(type="text", text=text))
    usage = SimpleNamespace(input_tokens=10000, output_tokens=2000, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=searches))
    return SimpleNamespace(stop_reason=stop_reason, content=content, usage=usage)


def test_lookup_resumes_a_paused_turn_and_parses_the_result():
    import json as _json
    from grace.part_agent import MODEL, lookup_part
    client = _FakeClient(_response("pause_turn"), _response("end_turn", _json.dumps(LT3045_RESULT)))
    steps = []
    r = lookup_part("LT3045 https://www.analog.com/lt3045.pdf", client=client, on_progress=steps.append)
    assert r.ok and r.data["part_number"] == "LT3045" and not r.error
    assert len(client.calls) == 2
    first, second = client.calls
    assert first["model"] == MODEL and first["fallbacks"] == "default"
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert {t["name"] for t in first["tools"]} == {"web_search", "web_fetch"}
    assert "Datasheet URL: https://www.analog.com/lt3045.pdf" in first["messages"][0]["content"]
    assert second["messages"][1]["role"] == "assistant"  # paused turn sent back as-is, no extra user message
    assert len(second["messages"]) == 2
    assert "searching the web" in steps and "continuing research" in steps
    assert r.web_searches == 2 and r.cost_usd == pytest.approx(2 * (10000 * 4 + 2000 * 20) / 1e6 + 0.02)
    assert "output OUT is adjustable - set its Vout" in r.warnings


def test_lookup_reports_refusal_and_bad_json_instead_of_raising():
    from grace.part_agent import lookup_part
    r = lookup_part("X1", client=_FakeClient(_response("refusal")))
    assert not r.ok and "declined" in r.error
    r = lookup_part("X1", client=_FakeClient(_response("end_turn", "not json")))
    assert not r.ok and "not valid JSON" in r.error


def test_lookup_result_maps_to_a_library_part():
    from grace.library import instantiate
    from grace.part_agent import template_from_lookup
    t = template_from_lookup(LT3045_RESULT, "LDOs", "project")
    assert (t.kind, t.key, t.label, t.category, t.scope) == ("regulator", "proj_lt3045", "LT3045 (Analog Devices)",
                                                             "LDOs", "project")
    p = t.params
    assert (p["mpn"], p["rel_unit"], p["rel_value"], p["t_ref"], p["ea"]) == ("LT3045", "FIT", 0.24, 55.0, 0.7)
    assert "60% CL" in p["rel_source"] and "verify" in p["rel_source"]
    assert (p["vin_min"], p["vin_max"], p["iq"], p["imax"], p["theta_ja"]) == (1.8, 20.0, 0.0022, 0.5, 34.0)
    assert p["failure_modes"][0]["effect"] == "overvoltage on output"
    assert t.ports == [{"name": "OUT", "vout": 0.0, "mode": "linear", "eta": 0.9, "dropout": 0.26, "imax": 0.5}]
    b = instantiate(Project(), t)  # usable in a project straight away
    assert b.get("rel_value") == 0.24 and b.ports[0]["dropout"] == 0.26


def test_lookup_maps_switch_and_multi_rail_load():
    from grace.part_agent import template_from_lookup
    sw = dict(LT3045_RESULT, kind="switch", part_number="TPS22918",
              switch={"ron_ohm": 0.052, "imax_a": 2.0, "vdrop_v": None, "iq_a": 8e-6, "current_limited": False})
    t = template_from_lookup(sw)
    assert (t.params["ron"], t.params["imax"], t.params["contains_faults"]) == (0.052, 2.0, False) and t.ports == []
    load = dict(LT3045_RESULT, kind="load", part_number="XC7A35T",
                load={"power_typ_w": 1.2, "rails": [{"name": "VCCINT", "vnom_v": 1.0, "tol_pct": 3, "i_typ_a": 0.5,
                                                     "i_max_a": None},
                                                    {"name": "VCCAUX", "vnom_v": 1.8, "tol_pct": 5, "i_typ_a": 0.1,
                                                     "i_max_a": 0.2}]})
    t = template_from_lookup(load)
    assert [(p["name"], p["vnom"], p["typ"], p["max"]) for p in t.ports] == [("VCCINT", 1.0, 0.5, 0.5),
                                                                              ("VCCAUX", 1.8, 0.1, 0.2)]


# ------------------------------------------------------------------ KiCad schematic import
KICAD_MINI = os.path.join(os.path.dirname(__file__), "fixtures", "kicad_mini", "mini.kicad_pro")


def test_kicad_netlist_follows_wires_labels_rotation_and_sheets():
    from grace.kicad.schematic import load
    nl = load(KICAD_MINI)
    assert set(nl.components) == {"U1", "R1", "U2"}  # references from the per-sheet instance paths
    pins = {(c.ref, p.name if p.name != "~" else p.number): p.net for c in nl.components.values() for p in c.pins}
    assert pins[("U1", "IN")] == "+12V" and pins[("U1", "GND")] == "GND" and pins[("U2", "GND")] == "GND"
    assert pins[("U1", "OUT")] == "/VDD_TX"  # local label (KiCad names it by sheet path) mid-wire
    assert (pins[("R1", "1")], pins[("R1", "2")]) == ("/VDD_TX", "/VDD_TX_F")  # rotated resistor lands on both wires
    assert pins[("U2", "VDD")] == "/VDD_TX_F"  # through the sheet pin into the sub-sheet's hierarchical label
    assert pins[("U2", "NC")] == ""  # unconnected pin


def test_kicad_import_builds_the_power_tree():
    from grace.kicad.importer import import_schematic
    p, rep = import_schematic(KICAD_MINI)
    by = {b.name: b for b in p.blocks.values()}
    assert set(by) == {"+12V", "VDD_TX", "U2 CIS125"}
    src, reg, load = by["+12V"], by["VDD_TX"], by["U2 CIS125"]
    assert src.kind == "source" and src.ports[0]["v"] == 12.0
    assert reg.kind == "regulator" and reg.get("mpn") == "LT3033EUDC" and reg.get("ref") == "U1"
    assert reg.get("manufacturer") == "Analog Devices" and reg.ports[0]["mode"] == "linear"
    assert load.kind == "load" and [pt["name"] for pt in load.ports] == ["VDD_TX"]
    assert {(p.blocks[c.src].name, p.blocks[c.dst].name) for c in p.connections} == {("+12V", "VDD_TX"),
                                                                                    ("VDD_TX", "U2 CIS125")}
    assert rep.merged == ["R1 20mR"]  # the 20 mOhm shunt passes the rail through to the sub-sheet
    assert any("VDD_TX voltage unknown" in w for w in rep.warnings)
    assert any("+12V: no regulator or connector drives it" in w for w in rep.warnings)
    assert rep.lookup_candidates == ["CIS125", "LT3033EUDC"]  # no MPN field on U2: its Value is used


def test_kicad_import_takes_part_data_from_the_library():
    from grace.kicad.importer import import_schematic
    from grace.library import Template
    t = Template("user_lt3033", "LDOs", "LT3033", "regulator", "LT3033",
                 {"mpn": "lt3033eudc", "rel_unit": "FIT", "rel_value": 0.24, "t_ref": 55.0, "iq": 2e-3},
                 [{"name": "OUT", "vout": 1.0, "mode": "linear", "eta": 0.9, "dropout": 0.31}], "global")
    p, rep = import_schematic(KICAD_MINI, [t])
    reg = next(b for b in p.blocks.values() if b.name == "VDD_TX")
    assert (reg.get("rel_value"), reg.get("t_ref"), reg.get("iq"), reg.get("ref")) == (0.24, 55.0, 2e-3, "U1")
    assert reg.ports[0]["dropout"] == 0.31 and reg.ports[0]["name"] == "VDD_TX"  # port keeps the schematic rail
    assert rep.from_library == ["VDD_TX <- LT3033"] and rep.lookup_candidates == ["CIS125"]


def test_kicad_value_parsers():
    from grace.kicad.importer import net_voltage, parse_resistance
    assert [net_voltage(n) for n in ("3V_SEN", "-2V7_SEN", "VDDA_1V8", "+5V", "2.15V", "P0V85", "VDD_TX", "+1V2")] == \
        [3.0, -2.7, 1.8, 5.0, 2.15, 0.85, None, 1.2]
    assert [parse_resistance(v) for v in ("24.9k", "4k99", "20mR", "39R", "2R2", "0R", "1M", "100", "x")] == \
        [24900.0, 4990.0, 0.02, 39.0, 2.2, 0.0, 1e6, 100.0, None]


def _signal_netlist():
    """+3V3 feeds an oscillator Y1, a sensor U2, an MCU U3 and an LDO U4 (-> 1V8). Y1 clocks U2 through a 33R
    damping resistor and an AC-coupling capacitor; U3 enables U4 and reads U2's data (not a dependency)."""
    from grace.kicad.schematic import Component, Netlist, Pin
    parts = {
        "Y1": ("SIT8008", "MEMS oscillator", [("1", "EN", "input", ""), ("2", "GND", "power_in", "GND"),
                                              ("3", "OUT", "output", "Net-(R5-Pad1)"), ("4", "VDD", "power_in", "+3V3")]),
        "R5": ("33R", "", [("1", "~", "passive", "Net-(R5-Pad1)"), ("2", "~", "passive", "Net-(C1-Pad1)")]),
        "C1": ("100nF", "", [("1", "~", "passive", "Net-(C1-Pad1)"), ("2", "~", "passive", "/SEN_MCLK")]),
        "C2": ("100nF", "", [("1", "~", "passive", "+3V3"), ("2", "~", "passive", "GND")]),
        "U2": ("CIS125", "image sensor", [("1", "VDD", "power_in", "+3V3"), ("2", "MCLK", "input", "/SEN_MCLK"),
                                          ("3", "DOUT", "output", "/DATA"), ("4", "GND", "power_in", "GND")]),
        "U3": ("STM32", "MCU", [("1", "VDD", "power_in", "+3V3"), ("2", "PA0", "input", "/DATA"),
                                ("3", "PB1", "output", "/EN_LDO"), ("4", "VSS", "power_in", "GND")]),
        "U4": ("TPS7A20", "LDO regulator", [("1", "IN", "power_in", "+3V3"), ("2", "OUT", "power_out", "/1V8"),
                                            ("3", "EN", "input", "/EN_LDO"), ("4", "GND", "power_in", "GND")]),
        "U5": ("ADC", "ADC", [("1", "VDD", "power_in", "/1V8"), ("2", "GND", "power_in", "GND")]),
    }
    comps, nets = {}, {}
    for ref, (val, desc, pins) in parts.items():
        comps[ref] = Component(ref, val, f"lib:{val}", {}, desc, [Pin(n, nm, t, net) for n, nm, t, net in pins])
        for n, _nm, _t, net in pins:
            if net:
                nets.setdefault(net, []).append((ref, n))
    return Netlist(comps, nets, root="sig.kicad_sch")


def test_kicad_import_suggests_signal_links_without_adding_them():
    from grace.kicad.importer import build_project
    p, rep = build_project(_signal_netlist())
    name = {b.id: b.name for b in p.blocks.values()}
    got = {(x["label"], name[x["dependent"]], name[x["provider"]]) for x in p.link_suggestions}
    assert got == {("CLK", "U2 CIS125", "Y1 SIT8008"), ("EN", "1V8", "U3 STM32")}  # not U3 <- U2 on /DATA
    clk = next(x for x in p.link_suggestions if x["label"] == "CLK")
    assert clk["why"] == "Y1 OUT -> U2 MCLK on SEN_MCLK"  # through R5 and C1
    assert p.signal_links == [] and len(rep.link_suggestions) == 2
    assert compute(p).blocks  # suggestions don't affect the analysis
    q = Project.from_dict(p.to_dict())
    assert q.link_suggestions == p.link_suggestions
    q.remove_block(clk["provider"])
    assert [x["label"] for x in q.link_suggestions] == ["EN"]
    assert "link_suggestions" not in Project().to_dict()  # files without any stay as they were


def test_kicad_xml_netlist_import_matches_schematic_import():
    from grace.kicad.importer import import_schematic
    xml = os.path.join(os.path.dirname(KICAD_MINI), "mini.xml")
    p, rep = import_schematic(xml)
    assert rep.source == "mini.kicad_sch"
    assert sorted(b.name for b in p.blocks.values()) == ["+12V", "U2 CIS125", "VDD_TX"]  # DNP U3 left out
    assert {(p.blocks[c.src].name, p.blocks[c.dst].name) for c in p.connections} == {("+12V", "VDD_TX"),
                                                                                    ("VDD_TX", "U2 CIS125")}
    assert rep.merged == ["R1 20mR"]


def test_kicad_action_plugin_opens_the_boards_project(tmp_path, monkeypatch):
    """Run the generated PCB-editor plugin against a fake pcbnew and check what it launches."""
    import subprocess
    import sys as _sys
    import types
    from grace.kicad.plugin import install, plugin_source
    board = tmp_path / "proj" / "board.kicad_pcb"
    board.parent.mkdir()
    board.write_text("")
    (tmp_path / "proj" / "board.kicad_pro").write_text("{}")
    registered, launched = [], []

    class ActionPlugin:
        def register(self):
            registered.append(self)
    fake = types.SimpleNamespace(ActionPlugin=ActionPlugin,
                                 GetBoard=lambda: types.SimpleNamespace(GetFileName=lambda: str(board)))
    monkeypatch.setitem(_sys.modules, "pcbnew", fake)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: launched.append((cmd, kw)))
    monkeypatch.setenv("PYTHONHOME", "/kicad/python")
    ns: dict = {"__file__": str(tmp_path / "grace_launcher" / "__init__.py")}  # KiCad imports it as a file
    exec(compile(plugin_source(["/venv/python", "-m", "grace"]), "plugin", "exec"), ns)
    plug = registered[0]
    plug.defaults()
    assert plug.name == "Open in Grace" and plug.show_toolbar_button
    plug.Run()
    cmd, kw = launched[0]
    assert cmd == ["/venv/python", "-m", "grace", str(tmp_path / "proj" / "board.kicad_pro")]
    assert "PYTHONHOME" not in kw["env"]
    (tmp_path / "plugins" / "powertree_launcher").mkdir(parents=True)  # the button from before the rename
    target = install([str(tmp_path / "plugins")])[0]
    assert os.path.isfile(os.path.join(target, "__init__.py")) and os.path.isfile(os.path.join(target, "grace.png"))
    assert not (tmp_path / "plugins" / "powertree_launcher").exists()  # replaced, not left running the old module


def test_kicad_bom_script_launches_grace_on_the_netlist(tmp_path, monkeypatch):
    import importlib.util
    import subprocess
    spec = importlib.util.spec_from_file_location(
        "grace_bom", os.path.join(os.path.dirname(__file__), "..", "kicad_plugin", "grace_bom.py"))
    bom = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bom)
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: launched.append(cmd))
    monkeypatch.setenv("GRACE_CMD", "/venv/python -m grace")
    xml = tmp_path / "board.xml"
    xml.write_text("<export/>")
    assert bom.main(["grace_bom.py", str(xml), str(tmp_path / "out")]) == 0
    assert launched == [["/venv/python", "-m", "grace", str(xml)]]
    assert bom.main(["grace_bom.py"]) == 2


# ------------------------------------------------------------------------------ web API
@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import grace.library as library
    from grace.server.app import create_app
    monkeypatch.setattr(library, "library_dir", lambda base=None: base or str(tmp_path / "library"))
    return TestClient(create_app(web_dist=None))


def test_api_schema_and_example(api):
    s = api.get("/api/schema").json()
    assert s["kinds"] == ["source", "regulator", "switch", "load"]
    assert any(f["key"] == "severity" for f in s["reliability_fields"])
    assert s["defaults"]["regulator"]["ports"][0]["name"] == "VOUT"
    assert len(api.get("/api/example").json()["blocks"]) > 3


def test_api_analyze_matches_the_engine(api):
    from grace.example import build_example
    proj = build_example()
    out = api.post("/api/analyze", json=proj.to_dict()).json()
    a = analyze(proj)
    rel = compute(proj, a)
    assert out["analysis"]["summary"]["p_source"] == pytest.approx(a.summary.p_source)
    assert set(out["analysis"]["blocks"]) == set(proj.blocks)
    assert out["reliability"]["loss_of_mission"]["fit"] == pytest.approx(rel.fit)
    assert len(out["reliability"]["loss_of_mission"]["curve"]) == 161
    assert len(out["reliability"]["fmeca"]) == len(rel.fmeca)
    assert api.post("/api/analyze", json={"blocks": [{"kind": "nope"}]}).status_code == 422


def test_api_library_round_trip(api):
    n0 = len(api.get("/api/library").json())
    r = api.post("/api/library", json={"label": "LT3045 1V8", "kind": "regulator", "name": "LDO",
                                         "params": {"mpn": "LT3045"}, "ports": []}).json()
    assert r == {"key": "user_lt3045_1v8", "replaced": False}
    lib = api.get("/api/library").json()
    assert len(lib) == n0 + 1 and lib[-1]["scope"] == "global"
    r = api.post("/api/library?project_id=" + "a" * 32, json={"label": "Local", "kind": "load", "name": "L",
                                                               "scope": "project"}).json()
    assert r["key"] == "proj_local"
    assert any(t["key"] == "proj_local" for t in api.get("/api/library?project_id=" + "a" * 32).json())
    assert api.delete("/api/library/user_lt3045_1v8").json() == {"deleted": "user_lt3045_1v8"}
    assert api.delete("/api/library/user_lt3045_1v8").status_code == 404


def test_api_kicad_import_from_files_and_zip(api):
    import io
    import zipfile
    folder = os.path.dirname(KICAD_MINI)
    names = ["mini.kicad_pro", "mini.kicad_sch", "load.kicad_sch"]
    files = [("files", (n, open(os.path.join(folder, n), "rb").read())) for n in names]
    out = api.post("/api/kicad/import", files=files).json()
    assert sorted(b["name"] for b in out["project"]["blocks"]) == ["+12V", "U2 CIS125", "VDD_TX"]
    assert out["report"]["merged"] == ["R1 20mR"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names[1:]:  # no .kicad_pro: the root is the sheet nothing else includes
            z.write(os.path.join(folder, n), f"mini/{n}")
    out = api.post("/api/kicad/import", files=[("files", ("mini.zip", buf.getvalue()))]).json()
    assert len(out["project"]["connections"]) == 2
    assert api.post("/api/kicad/import", files=[("files", ("a.txt", b"x"))]).status_code == 422


def test_api_part_lookup_can_be_turned_off(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from grace.server.app import create_app
    off = TestClient(create_app(web_dist=None, lookup_enabled=False))
    assert off.get("/api/health").json()["lookup"] is False
    r = off.post("/api/parts/lookup", json={"query": "LT3045"})
    assert r.status_code == 403 and "turned off" in r.json()["detail"]



def test_api_selection_metrics(api):
    from grace.example import build_example
    proj = build_example()
    names = {b.name: b.id for b in proj.blocks.values()}
    sel = [names["PMIC"], names["FPGA"]]
    out = api.post("/api/selection", json={"project": proj.to_dict(), "block_ids": sel}).json()
    a = analyze(proj)
    s = subset_summary(a, proj, set(sel))
    assert out["power"]["p_in_external"] == pytest.approx(s.p_in_external)
    assert out["power"]["p_heat"] == pytest.approx(a.blocks[names["PMIC"]].pdiss + a.blocks[names["FPGA"]].pdiss)
    assert out["kinds"] == {"source": 0, "regulator": 1, "switch": 0, "load": 1}
    assert [i["from"] for i in out["inputs"]] == ["BUCK"]  # what feeds the section
    assert {o["to"] for o in out["outputs"]} >= {"LOAD_SW"}  # what it hands on (PMIC's LDO1 rail)
    sub_rel = compute(proj, a, block_ids=set(sel))
    assert out["reliability"]["loss_of_mission"]["fit"] == pytest.approx(sub_rel.fit)
    assert out["share_of_system_fit"] == pytest.approx(sub_rel.fit / compute(proj, a).fit)
    assert out["thermal"]["hottest"]["name"] == "FPGA"
    assert [r["name"] for r in out["blocks"]] == ["PMIC", "FPGA"]


# ---------------------------------------------- redundancy groups (parallel branches)
def _two_chains(fit_n=1000.0, fit_s=2000.0, fit_up=100.0):
    """UP (5 V) -> {SW_N -> MOT_N, SW_S -> MOT_S}: two drive chains on one supply."""
    p = Project()
    s = p.add_block("source", "BUS", ports=[{"name": "V", "v": 12.0}])
    rel = lambda f: {"rel_unit": "FIT", "rel_value": f, "ea": 0.0}
    up = p.add_block("regulator", "UP", rel(fit_up), [{"name": "5V", "vout": 5.0, "mode": "switching", "eta": 0.9}])
    sw = {k: p.add_block("switch", f"SW_{k}", rel(f / 2)) for k, f in (("N", fit_n), ("S", fit_s))}
    mot = {k: p.add_block("load", f"MOT_{k}", rel(f / 2), [{"name": "VIN", "vnom": 5.0, "tol": 10, "typ": 0.1, "max": 0.1}])
           for k, f in (("N", fit_n), ("S", fit_s))}
    p.connect(s.id, 0, up.id, 0)
    for k in ("N", "S"):
        p.connect(up.id, 0, sw[k].id, 0)
        p.connect(sw[k].id, 0, mot[k].id, 0)
    return p, up, sw, mot


def test_one_of_two_active_branches_with_a_shared_supply():
    p, up, sw, mot = _two_chains()
    t = 8760.0
    series = compute(p, analyze(p))
    assert series.r_mission == pytest.approx(math.exp(-(100 + 1000 + 2000) * 1e-9 * t))
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]], "Motor drive")
    rel = compute(p, analyze(p))
    rn, rs, rup = (math.exp(-f * 1e-9 * t) for f in (1000, 2000, 100))
    assert rel.r_mission == pytest.approx(rup * (1 - (1 - rn) * (1 - rs)))  # UP stays in series
    rows = {b.name: b for b in rel.blocks}
    assert rows["MOT_N"].severity_label == "2R" and not rows["MOT_N"].single_point
    assert rows["UP"].severity_label == "2SP" and rows["UP"].critical_item  # the common supply stays a SPOF
    assert "branch 1 of Motor drive (1-of-2 active)" in rows["SW_N"].note
    assert rel.branch_groups[0].k == 1 and len(rel.branch_groups[0].branches) == 2
    assert sum(b.share for b in rel.blocks) == pytest.approx(1.0)


def test_mtbf_of_two_identical_active_branches_is_one_and_a_half_times_one():
    p, up, sw, mot = _two_chains(fit_n=1000.0, fit_s=1000.0, fit_up=0.0)
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]])
    lam = 1000e-9
    assert compute(p, analyze(p)).mtbf == pytest.approx(1.5 / lam, rel=1e-3)


def test_standby_branches_use_the_standby_formula():
    p, up, sw, mot = _two_chains(fit_up=0.0)
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]], mode="standby")
    p.settings["dormant_ratio"] = 0.0  # spares that can't fail while they wait
    t = 8760.0
    assert compute(p, analyze(p)).r_mission == pytest.approx(hypoexp_survival([1000e-9, 2000e-9], t))


def test_two_of_three_branches_matches_k_of_n():
    from grace.reliability import at_least_k
    assert at_least_k([0.9, 0.9, 0.9], 2) == pytest.approx(k_of_n_reliability(0.9, 3, 2))
    assert at_least_k([0.9, 0.8], 1) == pytest.approx(1 - 0.1 * 0.2)
    assert at_least_k([0.9, 0.8], 2) == pytest.approx(0.72)


def test_a_short_inside_a_branch_still_defeats_the_redundancy():
    p, up, sw, mot = _two_chains(fit_up=0.0)
    mot["N"].params["failure_modes"] = [{"mode": "Winding short", "share": 0.1, "effect": "short on input rail"}]
    sw["N"].params["contains_faults"] = False  # passes the short to the shared 5 V rail
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]])
    t = 8760.0
    lam_short = 0.1 * 500e-9
    rn = math.exp(-(1000e-9 - lam_short) * t)
    rs = math.exp(-2000e-9 * t)
    assert compute(p, analyze(p)).r_mission == pytest.approx((1 - (1 - rn) * (1 - rs)) * math.exp(-lam_short * t))


def test_partly_selected_group_falls_back_to_series():
    p, up, sw, mot = _two_chains()
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]], "Motor drive")
    sub = compute(p, analyze(p), block_ids={sw["N"].id, mot["N"].id})
    assert sub.fit == pytest.approx(1000.0) and not sub.branch_groups
    assert any("only part of the redundancy group" in n for n in sub.notes)
    whole = compute(p, analyze(p), block_ids={b for br in p.redundancy_groups[0]["branches"] for b in br})
    assert whole.branch_groups and whole.r_mission > sub.r_mission * math.exp(-2000e-9 * 8760)


def test_redundancy_groups_are_saved_and_kept_consistent(tmp_path):
    p, up, sw, mot = _two_chains()
    g = p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]], "Motor drive", k=5)
    assert g["k"] == 2  # clamped to the number of branches
    with pytest.raises(ValueError, match="only one redundancy group"):
        p.add_redundancy_group([[sw["N"].id], [up.id]])
    f = tmp_path / "p.json"
    p.save(str(f))
    q = Project.load(str(f))
    assert q.redundancy_groups == p.redundancy_groups
    q.remove_block(mot["N"].id)
    assert q.redundancy_groups[0]["branches"][0] == [sw["N"].id]
    q.remove_block(sw["N"].id)  # a branch emptied - one branch left is no longer a group
    assert q.redundancy_groups == []



def test_api_reports_redundancy_groups(api):
    p, up, sw, mot = _two_chains()
    p.add_redundancy_group([[sw["N"].id, mot["N"].id], [sw["S"].id, mot["S"].id]], "Motor drive")
    out = api.post("/api/analyze", json=p.to_dict()).json()["reliability"]
    (g,) = out["redundancy_groups"]
    t = 8760.0
    rn, rs = math.exp(-1000e-9 * t), math.exp(-2000e-9 * t)
    assert (g["name"], g["mode"], g["k"], g["n"]) == ("Motor drive", "active", 1, 2)
    assert g["branches"] == [["SW_N", "MOT_N"], ["SW_S", "MOT_S"]]
    assert g["r_mission"] == pytest.approx(1 - (1 - rn) * (1 - rs))
    assert g["r_branches"] == pytest.approx([rn, rs])
    assert {b["name"]: b["in_branch"] for b in out["blocks"]}["MOT_S"] == "Motor drive"



def test_api_about_lists_the_python_packages_with_licences(api):
    out = api.get("/api/about").json()
    assert out["version"] == "0.2.0" and out["license"] == "Apache-2.0" and out["python"].count(".") == 2
    by = {p["name"].lower(): p for p in out["packages"]}
    assert {"fastapi", "anthropic", "openpyxl", "uvicorn"} <= set(by)
    assert by["fastapi"]["license"] == "MIT" and by["fastapi"]["url"].startswith("https://")
    assert all(p["used_for"] == "engine / server" for p in out["packages"])
    assert all(p["version"] for p in out["packages"])


# ------------------------------------------------------------- results export, hand-off and launcher
def test_export_csv_and_xlsx_hold_every_results_table(tmp_path):
    import io as _io
    from openpyxl import load_workbook
    from grace import export
    from grace.example import build_example
    p = build_example()
    text = export.to_csv(p)
    for title in ("# Power", "# Connections", "# Reliability", "# FMECA", "# Issues"):
        assert title in text
    assert "LOSS_OF_MISSION" in text and "BUCK" in text
    wb = load_workbook(_io.BytesIO(export.to_xlsx(p)))
    assert wb.sheetnames == ["Power", "Connections", "Reliability", "FMECA", "Issues"]
    assert [c.value for c in wb["Power"][1]][:3] == ["block", "kind", "vin_V"]
    assert wb["Power"].max_row == len(p.blocks) + 1
    out = tmp_path / "r.xlsx"
    export.write(p, str(out))
    assert out.read_bytes()[:2] == b"PK"


def test_api_export_and_cli_export(api, tmp_path, capsys):
    from grace.cli import main as cli_main
    from grace.example import build_example
    proj = build_example().to_dict()
    r = api.post("/api/export?format=csv", json=proj)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "# FMECA" in r.text
    r = api.post("/api/export?format=xlsx", json=proj)
    assert r.status_code == 200 and r.content[:2] == b"PK" and "results.xlsx" in r.headers["content-disposition"]
    assert api.post("/api/export?format=pdf", json=proj).status_code == 422
    path = tmp_path / "p.json"
    build_example().save(str(path))
    assert cli_main([str(path), "--export", str(tmp_path / "out.csv")]) == 0
    assert (tmp_path / "out.csv").read_text().startswith("# Power")


def test_api_handoff_opens_once(api):
    from grace.example import build_example
    body = {"project": build_example().to_dict(), "name": "board.json", "note": "Opened board.json"}
    token = api.post("/api/handoff", json=body).json()["token"]
    got = api.get(f"/api/handoff/{token}")
    assert got.status_code == 200 and got.json()["name"] == "board.json" and got.json()["project"]["blocks"]
    assert api.get(f"/api/handoff/{token}").status_code == 404  # one time only
    assert api.post("/api/handoff", json={"project": {"blocks": "nope"}}).status_code == 422


def test_launcher_loads_projects_and_kicad_schematics(tmp_path):
    from grace.example import build_example
    from grace.launcher import load
    path = tmp_path / "board.json"
    build_example().save(str(path))
    proj, name, note = load(str(path))
    assert name == "board.json" and proj["blocks"] and note == "Opened board.json"
    proj, name, note = load(KICAD_MINI)
    assert name == "mini.json" and note.startswith("Imported ") and proj["blocks"]


# ------------------------------------------------------------- signal links (non-power dependencies)
def _with_oscillator():
    """The sensor tree plus an oscillator OSC (100 FIT) powered from MAIN that clocks SENSOR."""
    p, main, tx, pre, labg, sensor = _sensor_tree()
    osc = p.add_block("load", "OSC", {"rel_unit": "FIT", "rel_value": 100.0, "ea": 0.0},
                      [{"name": "VDD", "vnom": 5.0, "tol": 5, "typ": 0.001, "max": 0.001}])
    p.connect(main.id, 0, osc.id, 0)
    return p, sensor, osc


def test_signal_link_gives_the_provider_its_dependents_severity():
    p, sensor, osc = _with_oscillator()
    sensor.params["severity"] = MAJOR  # a non-essential sensor channel
    by = {b.name: b for b in compute(p, analyze(p)).blocks}
    assert by["OSC"].severity == 2  # without the link: feeds nothing, so loss of mission (pessimistic)
    p.add_signal_link(osc.id, sensor.id, "CLK")
    rel = compute(p, analyze(p))
    by = {b.name: b for b in rel.blocks}
    assert by["OSC"].severity == 3 and "level 3 from SENSOR" in by["OSC"].note
    assert by["OSC"].share == 0.0  # out of the loss-of-mission figure, like the sensor


def test_signal_link_raises_an_explicit_lower_severity():
    p, sensor, osc = _with_oscillator()
    osc.params["severity"] = MINOR  # set too low by mistake: losing the clock loses the (level 2) sensor
    p.add_signal_link(osc.id, sensor.id, "CLK")
    by = {b.name: b for b in compute(p, analyze(p)).blocks}
    assert by["OSC"].severity == 2 and "takes out SENSOR" in by["OSC"].note


def test_signal_link_names_the_dependent_in_the_fmeca_without_propagating():
    p, sensor, osc = _with_oscillator()
    p.add_signal_link(osc.id, sensor.id, "CLK")
    rel = compute(p, analyze(p))
    m = next(m for m in rel.fmeca if m.block_name == "OSC")
    assert m.end_effect == "loss of OSC; takes out SENSOR"
    assert not m.propagates  # a lost signal doesn't defeat redundancy the way a short does


def test_signal_links_persist_and_follow_block_removal():
    p, sensor, osc = _with_oscillator()
    p.add_signal_link(osc.id, sensor.id, " CLK ")
    with pytest.raises(ValueError):
        p.add_signal_link(osc.id, sensor.id)
    with pytest.raises(ValueError):
        p.add_signal_link(osc.id, osc.id)
    q = Project.from_dict(p.to_dict())
    assert [(l["provider"], l["dependent"], l["label"]) for l in q.signal_links] == [(osc.id, sensor.id, "CLK")]
    q.remove_block(osc.id)
    assert q.signal_links == []
    d = p.to_dict()
    d["signal_links"].append({"provider": "nope", "dependent": sensor.id})
    assert len(Project.from_dict(d).signal_links) == 1  # unknown blocks dropped
    old = p.to_dict()
    del old["signal_links"]  # a file from before signal links
    assert Project.from_dict(old).signal_links == []


# ---- push-pull outputs (op-amp / VTT buffer): source and sink
def _vtt(vtt_a=-0.4, mode="push-pull", isink=0.0):
    """1.2 V VDDQ supply and a VTT buffer on it at 0.6 V; a termination network draws 0.4 A from VDDQ and
    ``vtt_a`` from VTT (negative: it pushes the current into VTT)."""
    p = Project()
    s = p.add_block("source", "VDDQ", ports=[{"name": "VDDQ", "v": 1.2}])
    r = p.add_block("regulator", "VTT", {"iq": 0.0}, [{"name": "VTT", "vout": 0.6, "mode": mode, "dropout": 0.2,
                                                      "isink_max": isink}])
    t = p.add_block("load", "RTT", ports=[{"name": "VDDQ", "vnom": 1.2, "typ": 0.4, "max": 0.4},
                                          {"name": "VTT", "vnom": 0.6, "typ": vtt_a, "max": vtt_a}])
    p.connect(s.id, 0, r.id, 0)
    p.connect(s.id, 0, t.id, 0)
    p.connect(r.id, 0, t.id, 1)
    return p, s, r, t


def test_push_pull_sinks_to_ground_as_heat():
    p, s, r, t = _vtt()
    a = analyze(p)
    br, bt = a.blocks[r.id], a.blocks[t.id]
    assert br.outputs[0].i == pytest.approx(-0.4)
    assert br.iin == pytest.approx(0.0)  # a sunk current goes to ground, nothing drawn from VDDQ
    assert br.pdiss == pytest.approx(0.6 * 0.4)  # all of it heat in the buffer
    assert br.eff is None
    assert bt.pin == pytest.approx(1.2 * 0.4 - 0.6 * 0.4)  # the resistors take the difference
    assert a.blocks[s.id].pout == pytest.approx(0.48)
    assert sum(b.pdiss for b in a.blocks.values()) == pytest.approx(a.summary.p_source)
    assert not [i for i in a.issues if i.severity != "info"]


def test_push_pull_sources_like_linear():
    p, s, r, t = _vtt(vtt_a=0.3)
    br = analyze(p).blocks[r.id]
    assert br.iin == pytest.approx(0.3)
    assert br.pdiss == pytest.approx((1.2 - 0.6) * 0.3)


def test_sink_limit_and_source_only_outputs():
    a = analyze(_vtt(isink=0.25)[0])
    assert any("sink limit" in i.message and i.severity == "error" for i in a.issues)
    for mode in ("linear", "switching"):
        a = analyze(_vtt(mode=mode)[0])
        assert any("can only source" in i.message for i in a.issues), mode


def test_current_back_into_a_source_warns():
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 3.3}])
    l = p.add_block("load", "L", ports=[{"name": "V", "vnom": 3.3, "typ": -0.1, "max": -0.1}])
    p.connect(s.id, 0, l.id, 0)
    msgs = " ".join(i.message for i in analyze(p).issues)
    assert "flows back into the source" in msgs and "returns more power" in msgs


def test_opamp_library_parts():
    from grace.library import BUILTIN
    keys = {t.key: t for t in BUILTIN}
    for k in ("opamp", "rail_splitter", "vtt"):
        assert keys[k].ports[0]["mode"] == "push-pull" and keys[k].ports[0]["isink_max"] > 0
    assert keys["termination"].ports[1]["typ"] < 0


# ---- redundant supplies feeding several inputs
def _two_bucks(wired=True, group=True, modes=("hot_shared", "hot_shared")):
    """The example with a second 12 V source and buck (BUCK_2); wired: BUCK_2 also feeds BUCK's consumers (PMIC
    and LDO) with the given input redundancy modes; group: the two source -> buck chains are a 1-of-2 group."""
    import copy
    from grace.example import build_example
    p = build_example()
    n = {b.name: b for b in p.blocks.values()}
    src, buck = n["12V_IN"], n["BUCK"]
    s2 = p.add_block("source", "12V_IN_2", dict(src.params), copy.deepcopy(src.ports))
    b2 = p.add_block("regulator", "BUCK_2", dict(buck.params), copy.deepcopy(buck.ports))
    p.connect(s2.id, 0, b2.id, 0)
    if wired:
        for c, mode in zip([c for c in p.connections if c.src == buck.id], modes):
            p.blocks[c.dst].params["vin_redundancy"] = mode
            p.connect(b2.id, 0, c.dst, c.dst_port, priority=1)
    if group:
        p.add_redundancy_group([[s2.id, b2.id], [src.id, buck.id]], "G", 1, "active")
    return p


def test_supplies_feeding_several_inputs_count_once():
    from grace.reliability import SourceGroup
    r = compute(_two_bucks(group=False))
    sg = [g for g in r._groups if isinstance(g, SourceGroup)]
    assert len(sg) == 1 and sg[0].rail == "PMIC, LDO"  # not one pair per input
    assert sorted(m.name for m in sg[0].members) == ["BUCK", "BUCK_2"]
    # the same two bucks as a 1-of-2 active group give the same figure, and the group is kept
    g = compute(_two_bucks(group=True))
    assert g.r_mission == pytest.approx(r.r_mission, rel=1e-12)
    assert [type(x).__name__ for x in g._groups] == ["BranchGroup"] and not g.notes


def test_supply_set_with_mixed_input_modes_is_computed_hot():
    r = compute(_two_bucks(group=False, modes=("hot_shared", "cold_standby")))
    assert any("set different redundancy modes - computed as hot shared" in n for n in r.notes)


def test_group_branch_that_powers_nothing_is_flagged():
    r = compute(_two_bucks(wired=False))
    assert any("branch 1 (12V_IN_2, BUCK_2) powers nothing outside the group" in n for n in r.notes)
    assert not any("powers nothing" in n for n in compute(_two_bucks()).notes)


# ---- what is lost with a block: power and signal, step by step
def _mcu_chain(nand_level=None, data_link=False):
    """The example with the MCU enabling LOAD_SW (which powers NAND's VCC); optionally NAND -> FPGA as data."""
    from grace.example import build_example
    p = build_example()
    n = {b.name: b for b in p.blocks.values()}
    p.add_signal_link(n["MCU"].id, n["LOAD_SW"].id, "EN")
    if data_link:
        p.add_signal_link(n["NAND"].id, n["FPGA"].id, "DATA")
    n["FPGA"].params["severity"] = CRITICAL
    if nand_level:
        n["NAND"].params["severity"] = nand_level
    return p, n


def test_loss_chain_follows_power_and_signal_links():
    p, n = _mcu_chain(data_link=True)
    r = compute(p)
    by = {b.name: b for b in r.blocks}
    assert by["MCU"].takes_out == [["LOAD_SW"], ["NAND (VCC)"], ["FPGA"]]  # NAND loses one of its two rails
    assert by["LOAD_SW"].takes_out == [["NAND (VCC)"], ["FPGA"]]
    assert by["NAND"].takes_out == [["FPGA"]]
    mcu = next(m for m in r.fmeca if m.block_name == "MCU" and m.effect == "loss of output")
    assert mcu.end_effect == "loss of MCU; takes out LOAD_SW → NAND (VCC) → FPGA"
    assert [by[x].severity for x in ("MCU", "LOAD_SW", "NAND")] == [2, 2, 2]


def test_loss_chain_stops_at_data_storage_that_only_degrades():
    p, n = _mcu_chain(nand_level=MAJOR)  # no NAND -> FPGA link: the FPGA keeps working without its storage
    by = {b.name: b for b in compute(p).blocks}
    assert by["MCU"].takes_out == [["LOAD_SW"], ["NAND (VCC)"]]
    assert [by[x].severity for x in ("MCU", "LOAD_SW", "NAND")] == [3, 3, 3]
    assert "level 3 from LOAD_SW" in by["MCU"].note


def test_loss_chain_stops_where_a_redundant_supply_takes_over():
    by = {b.name: b for b in compute(_two_bucks()).blocks}
    assert by["BUCK"].takes_out == [] and by["BUCK_2"].takes_out == []  # the other buck keeps PMIC and LDO up


def test_explicit_level_on_one_rail_of_a_multi_rail_load_is_kept_with_a_note():
    p, n = _mcu_chain()
    n["LOAD_SW"].params["severity"] = MINOR
    by = {b.name: b for b in compute(p).blocks}
    assert by["LOAD_SW"].severity == 4
    assert "it powers one rail of NAND (level 2) - check that losing that rail only degrades it" in by["LOAD_SW"].note


# ---- imperfect switch-over, derating, FMECA worksheet, requirement
def test_standby_switch_over_success_closed_form():
    from grace.reliability import hot_standby_survival, standby_survival
    lam, t, p = 1e-5, 8760.0, 0.9
    # two identical cold-standby units: R = e^-lt (1 + p l t)
    assert standby_survival([lam, lam], t, p) == pytest.approx(math.exp(-lam * t) * (1 + p * lam * t), rel=1e-6)
    assert standby_survival([lam, lam], t, 1.0) == pytest.approx(math.exp(-lam * t) * (1 + lam * t), rel=1e-6)
    assert standby_survival([lam, lam], t, 0.0) == pytest.approx(math.exp(-lam * t))  # never switches
    r1, r2 = 0.9, 0.8  # hot standby: R1 + p (1 - R1) R2
    assert hot_standby_survival([r1, r2], p) == pytest.approx(r1 + p * (1 - r1) * r2)
    assert hot_standby_survival([r1, r2], 1.0) == pytest.approx(1 - (1 - r1) * (1 - r2))


def test_switch_over_success_lowers_standby_groups():
    base = compute(_two_bucks(group=False, modes=("cold_standby", "cold_standby")))
    p = _two_bucks(group=False, modes=("cold_standby", "cold_standby"))
    p.settings["switch_p"] = 0.9
    assert compute(p).r_mission < base.r_mission
    g = _two_bucks()  # a 1-of-2 group, made standby with its own figure
    g.redundancy_groups[0].update(mode="standby", switch_p=0.0)
    lone = compute(g)
    g.redundancy_groups[0]["switch_p"] = 1.0
    assert compute(g).r_mission > lone.r_mission


def test_derating_warns_on_temperature_and_current_margins():
    p, s, r, l = chain(vin=12, vout=3.3, load_a=0.9)
    r.ports[0]["imax"] = 1.0
    r.params["theta_ja"] = 30.0
    p.settings.update(derate_tj_c=25.5, derate_i=0.75)  # every bit of heat crosses 25.5 C
    msgs = [i.message for i in analyze(p).issues if "derating" in i.message]
    assert any("R/O: derating - 0.9 A is 90% of its 1 A rating (limit 75%)" in m for m in msgs)
    assert any("R: derating - Tj" in m and "above the 25.5 C derating limit" in m for m in msgs)
    p.settings.update(derate_tj_c=0, derate_i=0)  # off
    assert not [i for i in analyze(p).issues if "derating" in i.message]


def test_fmeca_worksheet_fields_reach_the_rows_and_the_export():
    from grace.export import FMECA_HEADER, tables
    p, s, r, l = chain()
    r.params.update(rel_unit="FIT", rel_value=100.0, function="3.3 V rail for the sensor",
                    failure_modes=[{"mode": "Output open", "share": 0.6, "effect": "loss of output",
                                    "cause": "bond wire lift", "local_effect": "no 3V3", "provisions": "spare rail",
                                    "remarks": "screen lot", "detection": "telemetry"}])
    p.settings["target_r"] = 0.999999
    a = analyze(p)
    rel = compute(p, a)
    m = next(x for x in rel.fmeca if x.mode == "Output open")
    assert (m.function, m.cause, m.local_effect, m.provisions, m.remarks, m.detection) == (
        "3.3 V rail for the sensor", "bond wire lift", "no 3V3", "spare rail", "screen lot", "telemetry")
    t = {name: (head, rows) for name, head, rows in tables(p, a, rel)}
    head, rows = t["FMECA"]
    assert head == FMECA_HEADER and rows[0][head.index("failure_cause")] == "bond wire lift"
    req = [r_ for r_ in t["Reliability"][1] if r_[0] == "REQUIREMENT"]
    assert req and req[0][-1].endswith("NOT met")  # 100 FIT for a year is well below 0.999999


# ---- mission profile: time in each system state, dormant while off
def _payload_profile(shares=None, dormant=0.1):
    """A 12 V source feeding a payload load (100 FIT at 25 C, Ea 0.7) that is off in STANDBY and on in IMAGING."""
    p = Project()
    s = p.add_block("source", "S", ports=[{"name": "V", "v": 12.0}])
    load = p.add_block("load", "PAYLOAD", {"rel_unit": "FIT", "rel_value": 100.0, "ea": 0.7, "t_ref": 25.0,
                                            "theta_ja": 20.0},
                       [{"name": "V", "vnom": 12.0, "typ": 0.5, "max": 0.5}])
    p.connect(s.id, 0, load.id, 0)
    p.system_states = ["STANDBY", "IMAGING"]
    load.state_overrides = {"STANDBY": "off", "IMAGING": "on"}
    if shares is not None:
        p.settings["state_shares"] = shares
    p.settings["dormant_ratio"] = dormant
    return p, load


def test_no_mission_profile_changes_nothing():
    p, load = _payload_profile()
    r = compute(p, analyze(p))
    assert r.blocks[1].duty == 1.0 and not any("Mission profile" in n for n in r.notes)
    assert r.fit == pytest.approx(100.0 * arrhenius_af(0.7, 25.0, 25.0 + 6.0 * 20.0))  # on, at 145 C


def test_mission_profile_mixes_operating_and_dormant_rates():
    p, load = _payload_profile({"STANDBY": 3, "IMAGING": 1})  # normalised: 75 % off, 25 % on
    r = compute(p, analyze(p))
    hot = arrhenius_af(0.7, 25.0, 25.0 + 6.0 * 20.0)  # 6 W x 20 C/W above 25 C when imaging
    assert r.fit == pytest.approx(100.0 * (0.25 * hot + 0.75 * 0.1))
    row = next(b for b in r.blocks if b.name == "PAYLOAD")
    assert row.duty == pytest.approx(0.25) and "on 25% of the mission, dormant otherwise" in row.note
    assert any("Mission profile: STANDBY 75%, IMAGING 25%" in n for n in r.notes)
    p.settings["dormant_ratio"] = 0.0  # a part that can't fail unpowered
    assert compute(p, analyze(p)).fit == pytest.approx(100.0 * 0.25 * hot)


def test_mission_profile_includes_the_base_state():
    p, load = _payload_profile({"": 1, "STANDBY": 1})  # Base (on, its own State) half the time
    r = compute(p, analyze(p))
    hot = arrhenius_af(0.7, 25.0, 145.0)
    assert r.fit == pytest.approx(100.0 * (0.5 * hot + 0.5 * 0.1))


def test_cold_spares_fail_at_the_dormant_rate_while_they_wait():
    from grace.reliability import ColdStandby, standby_survival
    l1, l2, d2, t, p = 2e-5, 3e-5, 4e-6, 20_000.0, 0.95
    # unit 1 survives, or fails at tau with the spare still alive (dormant) and the switch working, and the
    # spare then survives to t: e^-l1 t + p l1 e^-l2 t (1 - e^-(l1+d2-l2) t) / (l1 + d2 - l2)
    k = l1 + d2 - l2
    expected = math.exp(-l1 * t) + p * l1 * math.exp(-l2 * t) * (1 - math.exp(-k * t)) / k
    assert ColdStandby([l1, l2], [0.0, d2], p).survival(t) == pytest.approx(expected, rel=1e-9)
    assert ColdStandby([l1, l2], [0.0, 0.0], p).survival(t) == pytest.approx(standby_survival([l1, l2], t, p))
    # three units, spare 2 failing early: never better than without dormant failures
    three = ColdStandby([l1, l2, l1], [0.0, d2, d2], 1.0).survival(t)
    assert three < standby_survival([l1, l2, l1], t) and three > ColdStandby([l1, l2], [0.0, d2], 1.0).survival(t)


def test_project_cold_standby_counts_spares_failing_while_they_wait():
    lam, t = 100e-9, 10_000.0
    p, a, b, reg, ld = two_sources_into("cold_standby")
    p.settings["dormant_ratio"] = 0.1
    expected = math.exp(-lam * t) + lam * math.exp(-lam * t) * (1 - math.exp(-0.1 * lam * t)) / (0.1 * lam)
    assert compute(p).reliability(t) == pytest.approx(expected, rel=1e-6)
