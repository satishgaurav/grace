"""Data-rate budget checks against the CIS125 sizing workbook (New_Calcs, NAND, FPGA_RAM sheets)."""

import math

import pytest

from powertree import datarate, export
from powertree.datarate import GBYTE, KBIT, MBIT, compute, ground_speed, link_defaults, nand_write_speed
from powertree.example import build_data_example
from powertree.model import Project


def rows(d):
    return {b.name: b for b in d.blocks}


def links(d):
    return {(l.src_name, l.dst_name): l for l in d.links}


def test_ground_speed_and_line_rate():
    assert ground_speed(450e3) == pytest.approx(7141.137, abs=1e-3)
    assert datarate.line_rate_of({"line_rate_mode": "orbit", "orbit_alt": 450e3, "gsd": 0.5}) == pytest.approx(
        14282.273, abs=1e-3)
    assert datarate.line_rate_of({"line_rate_mode": "fixed", "line_rate": 5000}) == 5000


def test_nand_write_speed_matches_workbook():
    p = {"nand_mts": 666.6666667, "nand_width": 8, "nand_page": 16384, "nand_spare": 2208, "nand_cmd": 80,
         "nand_luns": 4, "nand_ifs": 2}
    assert nand_write_speed(p, 226e-6) / 1e6 == pytest.approx(516.015, abs=0.01)  # NAND!C76
    assert nand_write_speed(p, 750e-6) / 1e6 == pytest.approx(168.471, abs=0.01)  # NAND!C88
    # NV-DDR2 at 400 MT/s and one controller across 8 LUNs: the interface, not tPROG, is the limit (NAND!AC76)
    slow = {**p, "nand_mts": 400.0, "nand_luns": 8}
    t_if = 18672 / 400e6
    assert nand_write_speed(slow, 226e-6) == pytest.approx(16384 / ((t_if + 7 * t_if) / 8) * 2)


def test_cis125_example():
    d = compute(build_data_example())
    r = rows(d)
    sensor, fpga, ddr, nand = r["CIS125"], r["FPGA"], r["DDR4"], r["NAND"]
    # New_Calcs C157/D157: PAN 1408.8 MB/s, MS 528.3 MB/s
    assert [c["rate"] / 8e6 for c in sensor.produced] == pytest.approx([1408.803, 528.301], abs=1e-3)
    assert sensor.rate_out / 8e6 == pytest.approx(1937.105, abs=1e-3)
    # 20 outputs x 2 Gbit/s, 8b/10b: 48.4 % busy (New_Calcs E56)
    assert links(d)[("CIS125", "FPGA")].util == pytest.approx(0.48428, abs=1e-4)
    # 1.5:1 compression into the NAND (E59), plus the MCU's 0.05 Mbit/s housekeeping
    assert fpga.rate_out / 8e6 == pytest.approx(1291.403 + 0.05 / 8 / 1.5, abs=1e-3)
    assert fpga.comp_cores == 4  # FPGA_RAM D56
    # PAN delay buffer 54.18 Mbit (FPGA_RAM D25), output buffers 1.505 / 1.129 Mbit
    buf = {b.name: b for b in fpga.buffers}
    assert buf["PAN A-B delay"].bits / MBIT == pytest.approx(54.1846, abs=1e-4)
    assert buf["PAN output"].bits / MBIT == pytest.approx(1.50513, abs=1e-5)
    assert buf["MS output"].bits / MBIT == pytest.approx(1.12885, abs=1e-5)
    assert buf["PAN A-B delay"].blocks == math.ceil(54.1845703125 * MBIT / (288 * KBIT))
    # DDR4-2400 x16, 0.9 efficiency, 10 of 12-bit pixels per 128-bit burst, write + read: 95.66 % (E111)
    assert ddr.mem_packing == pytest.approx(120 / 128)
    assert ddr.util == pytest.approx(0.95659, abs=1e-4)
    assert ddr.severity == "warn"
    # NAND: devices needed typ / end of life (E163 / E164)
    assert nand.devices_typ == pytest.approx(2.5026, abs=1e-3)
    assert nand.devices_eol == pytest.approx(7.757, abs=0.1)
    assert nand.util_eol > 1
    # imaging 2 % of a 5-year mission
    assert sensor.mission_avg_out == pytest.approx(0.02 * sensor.rate_out)
    assert nand.mission_bytes == pytest.approx(0.02 * fpga.rate_out / 8 * 5 * 8760 * 3600, rel=1e-3)  # + HK
    assert nand.mission_writes == pytest.approx(nand.mission_bytes / (3 * 189 * GBYTE))
    msgs = " ".join(i.message for i in d.issues)
    assert "end of life" in msgs and "DDR4 bandwidth" in msgs


def _chain(state_sensor="on", **link):
    p = Project()
    s = p.add_block("load", "S", {"data_role": "producer", "state": state_sensor,
                                  "data_channels": [{"name": "TM", "type": "fixed", "rate": 8e6}]})
    m = p.add_block("load", "M", {"data_role": "storage", "sto_type": "SSD", "sto_write": 2e6, "sto_size": GBYTE,
                                  "quantity": 1, "sto_endurance": 1000})
    l = p.add_signal_link(s.id, m.id, "tm")
    l.update({"data": True, **link_defaults("SpaceWire"), **link})
    return p, s, m


def test_link_and_storage_limits():
    p, s, m = _chain(lane_rate=10e6)  # 8 Mbit/s over 10 Mbit/s x 0.75
    d = compute(p)
    lk = d.links[0]
    assert lk.capacity == pytest.approx(7.5e6)
    assert lk.severity == "error" and lk.util == pytest.approx(8 / 7.5)
    st = rows(d)["M"]
    assert st.util == pytest.approx(0.5)  # 1 MB/s into 2 MB/s
    assert st.fill_s == pytest.approx(GBYTE / 1e6)
    p.settings["data_run_s"] = 2000.0  # 2 GB > 1 GiB
    assert any("longest run" in i.message for i in compute(p).issues)


def test_off_blocks_make_no_data_and_profile_averages():
    p, s, m = _chain()
    p.add_system_state("SAFE")
    s.state_overrides["SAFE"] = "off"
    p.settings["state_shares"] = {"": 25, "SAFE": 75}
    d = compute(p)
    assert d.links[0].rate == pytest.approx(8e6)
    assert d.links[0].mission_avg == pytest.approx(2e6)
    p.settings["active_system_state"] = "SAFE"
    assert compute(p).links[0].rate == 0


def test_signal_links_are_not_data_links():
    p, s, m = _chain()
    p.signal_links[0]["data"] = False
    d = compute(p)
    assert not d.links and rows(d)["M"].rate_in == 0


def test_data_link_survives_save_and_load():
    p, s, m = _chain(lanes=2)
    q = Project.from_dict(p.to_dict())
    assert q.signal_links[0]["data"] is True and q.signal_links[0]["lanes"] == 2


def test_export_has_data_tables():
    titles = [t for t, _h, _r in export.results(build_data_example())]
    assert titles[-3:] == ["Data links", "Data blocks", "Issues"]
    assert "Data links" not in [t for t, _h, _r in export.results(Project())]


def test_api_serves_the_data_example_schema_and_budget():
    from fastapi.testclient import TestClient

    from powertree.server.app import create_app
    c = TestClient(create_app(web_dist=None))
    proj = c.get("/api/example", params={"name": "data"}).json()
    assert c.get("/api/example", params={"name": "nope"}).status_code == 404
    res = c.post("/api/analyze", json=proj).json()
    assert {l["standard"] for l in res["data"]["links"]} >= {"SERDES 8b/10b", "CAN 2.0"}
    assert res["data"]["state"] == "IMAGING"
    schema = c.get("/api/schema").json()["data"]
    assert {"SpaceWire", "CAN 2.0", "UART", "SPI"} <= set(schema["link_standards"])
    assert schema["memory_standards"]["QDR-IV"]["mem_access"] == 1.0
