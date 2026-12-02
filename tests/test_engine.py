"""Hand-calculated checks for the analysis and reliability engines."""

import math

import pytest

from powertree.analysis import analyze, status_label, subset_summary
from powertree.model import Project
from powertree.reliability import (arrhenius_af, base_rate, compute, fmt_fit, fmt_mission, hypoexp_survival,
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
    from powertree.library import (BUILTIN, copy_to_scope, delete_part, instantiate, load_library, save_part,
                                   template_from_block)
    home = str(tmp_path / "powertree")  # stands in for the library/ folder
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
    assert (tmp_path / "powertree" / "projects" / f"{src.id}.json").is_file()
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
