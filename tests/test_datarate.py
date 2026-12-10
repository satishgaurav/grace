"""Data-rate budget checks against the CIS125 sizing workbook (New_Calcs, NAND, FPGA_RAM sheets)."""

import math

import pytest

from powertree import datacalc, datarate, export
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
    # the sensor sends 416-pixel segments with 5 dummy pixels (Readout_Calcs), so the link carries 416/411 of the
    # workbook's 1937.1 MB/s (New_Calcs C157 + D157, counted on usable pixels): 49.0 % instead of 48.4 % busy
    assert sensor.rate_out / 8e6 == pytest.approx(1937.105 * 416 / 411, abs=1e-3)
    assert links(d)[("CIS125", "FPGA")].util == pytest.approx(0.48428 * 416 / 411, abs=1e-4)
    # after the FPGA drops the dummies: the workbook's figures (C157/D157: PAN 1408.8, MS 528.3 MB/s)
    drop, ramc, comp, nandc, eth, *_control = fpga.stages
    assert drop["rate_out"] / 8e6 == pytest.approx(1937.105, abs=1e-3) and drop["cores"] == 0
    # 1.5:1 compression into the NAND (E59); while imaging nothing is played back
    assert fpga.rate_out / 8e6 == pytest.approx(1291.403, abs=1e-3)
    assert comp["cores"] == 4 and comp["needed"] == 4  # FPGA_RAM D56
    assert nandc["fitted"] == 6 and nandc["util"] == pytest.approx(1291.403 / (6 * 258), abs=1e-4)
    assert [(c["what"], c["count"]) for c in fpga.controllers if "controller" in c["what"]] == [
        ("DDR4 controller", 1), ("NAND controller", 6)]  # NAND: 2 interfaces x 3 devices, written and read
    assert eth["rate_in"] == 0 and nandc["rate_read"] == 0  # nothing played back while imaging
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
    assert nand.mission_bytes == pytest.approx(0.02 * fpga.rate_out / 8 * 5 * 8760 * 3600, rel=1e-3)
    # played back by the NAND controllers (a two-way link), through the Ethernet MAC, the PHY and the OBC to a Ka-band (600 Msym/s x 4 bit (16APSK) x 3/4 x
    # 0.95 framing, 16 passes x 12 min a day) and an X-band transmitter (100 Msym/s x 3 bit x 3/4 x 0.95, 10 x 10)
    tx = r["Ka-band TX"]
    assert tx.dl_info_rate == pytest.approx(1.8e9) and tx.contact_s == pytest.approx(16 * 12 * 60)
    assert nand.day_out == pytest.approx(1.71e9 / 8 * 16 * 12 * 60 + 213.75e6 / 8 * 10 * 10 * 60)
    assert {v["name"] for v in nand.playback_via} == {"Ka-band TX", "X-band TX"}
    assert nand.days_to_full is None  # played back faster than written
    assert d.day_downlinked == pytest.approx(nand.day_in)  # all of it goes down, no more
    names = [[h["name"] for h in path] for path in d.paths]
    assert names[0] == ["CIS125", "FPGA · Drop dummy pixels", "FPGA · RAM controller", "DDR4",
                        "FPGA · Lossless compression", "FPGA · NAND controller", "NAND",
                        "FPGA · NAND controller (read back)", "FPGA · 10G Ethernet MAC", "Ethernet PHY A", "OBC",
                        "Ka-band TX"]
    assert names[1][-1] == "X-band TX"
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
    assert titles[-4:] == ["Data links", "Data blocks", "Data calculations", "Issues"]
    assert "Data links" not in [t for t, _h, _r in export.results(Project())]


def test_api_serves_the_data_example_schema_and_budget():
    from fastapi.testclient import TestClient

    from powertree.server.app import create_app
    c = TestClient(create_app(web_dist=None))
    proj = c.get("/api/example", params={"name": "data"}).json()
    assert c.get("/api/example", params={"name": "nope"}).status_code == 404
    res = c.post("/api/analyze", json=proj).json()
    assert {l["standard"] for l in res["data"]["links"]} >= {"SERDES 8b/10b", "Memory / NAND bus"}
    assert res["data"]["state"] == "IMAGING"
    schema = c.get("/api/schema").json()["data"]
    assert {"SpaceWire", "CAN 2.0", "UART", "SPI"} <= set(schema["link_standards"])
    assert schema["memory_standards"]["QDR-IV"]["mem_access"] == 1.0


def _sections():
    from powertree import datacalc
    p = build_data_example()
    return {s["id"].split("-")[0] + ":" + s["title"].split(" - ")[-1]: s for s in datacalc.sheet(p, compute(p))}


def _value(section, label):
    return next(it["value"] for it in section["items"] if it.get("label") == label)


def test_calculation_sheet_follows_the_workbook():
    s = _sections()
    orbit = s["orbit:CIS125"]
    assert _value(orbit, "Ground speed") == pytest.approx(7141.137, abs=1e-3)  # New_Calcs C13
    assert _value(orbit, "Swath") == pytest.approx(8.32)  # C14 8.22 km on usable pixels; 16640 incl. dummies
    assert _value(orbit, "Imaging time per day") == pytest.approx(28.8)  # C28
    mem = s["block:DDR4"]
    assert _value(mem, "Pixel speed") == pytest.approx(3000)  # E107
    assert _value(mem, "per pixel stored") == pytest.approx(1350)  # E110
    assert mem["status"] == "warn"  # 96 % busy; the alternatives table doesn't count
    nand = s["block:NAND"]
    timing = next(it for it in nand["items"] if "columns" in it)
    assert [r[-1] for r in timing["rows"]] == pytest.approx([516.0, 168.5], abs=0.1)  # NAND C76 / C88
    alt = next(it for it in nand["items"] if "columns" in it and it["columns"][0] == "Storage")
    assert [r[4] for r in alt["rows"]] == [3, 7, 1]  # NAND, eMMC (E175: 10 before compression), SSD
    fpga = s["block:FPGA"]
    cands = next(it for it in fpga["items"] if "columns" in it and it["columns"][1] == "Device")
    fits = {r[1]: r[-1] for r in cands["rows"]}
    assert fits["XQKU15P"] == "yes" and fits["MPF500T"] == "no"
    assert _value(fpga, "Transceivers needed") == 22 and _value(fpga, "I/O pins needed") == 170 + 38 + 4 + 16 + 4  # links + control + sensor SPI + 2 SpaceWire
    # + HK SPI to the level shifter; 2 x 10G Ethernet: a transceiver each; the configuration pins are dedicated
    assert _value(s["link:CIS125 → FPGA (pixels)"], "Pixel capacity") == pytest.approx(2666.667, abs=1e-3)  # E49


def test_processor_io_and_datapath_checks():
    p = build_data_example()
    fpga = next(b for b in p.blocks.values() if b.name == "FPGA")
    fpga.params.update({"xcvr_avail": 16, "io_avail": 100, "proc_clock": 100e6, "proc_width": 120})
    d = compute(p)
    msgs = " ".join(i.message for i in d.issues)
    assert "22 transceivers, 16 available" in msgs and "232 I/O pins, 100 available" in msgs
    assert rows(d)["FPGA"].proc_util == pytest.approx(15496.84e6 * 416 / 411 / 12e9, rel=1e-4)
    assert "datapath" in msgs  # 129 % of 100 MHz x 120 bit


def test_fpga_catalogue_fills_the_processor():
    f = datarate.fpga_defaults("XQKU15P")
    assert f["ram_int"] / MBIT == pytest.approx(70.6) and f["ram_block"] == 288 * KBIT and f["xcvr_avail"] == 76
    assert datarate.fpga_defaults("MPF500T")["ram_block"] == 20 * KBIT


def test_sheet_endpoint():
    from fastapi.testclient import TestClient

    from powertree.server.app import create_app
    c = TestClient(create_app(web_dist=None))
    sh = c.post("/api/data/sheet", json=build_data_example().to_dict()).json()
    assert sh[0]["id"] == "summary" and any(s["kind"] == "storage" for s in sh)


def test_unknown_api_call_says_so():
    from fastapi.testclient import TestClient

    from powertree.server.app import create_app
    r = TestClient(create_app(web_dist=None)).post("/api/no/such/thing", json={})
    assert r.status_code == 404 and "restart" in r.json()["detail"]


# -- general cases, not tied to one instrument -------------------------------------------------------------
def _project(*blocks, links=()):
    """blocks: (name, params); links: (provider, dependent, link overrides)."""
    p = Project()
    ids = {name: p.add_block("load", name, params).id for name, params in blocks}
    for a, b, kw in links:
        l = p.add_signal_link(ids[a], ids[b])
        l.update({"data": True, **link_defaults(kw.pop("standard", "Custom")), **kw})
    return p


def test_frame_camera_and_adc_channels_with_overhead():
    from powertree.datarate import channel
    cam = channel({"type": "frame", "pixels": 2048, "rows": 1536, "bits": 10, "fps": 5, "overhead": 0.1}, 0)
    assert cam["raw"] == 2048 * 1536 * 10 * 5 and cam["rate"] == pytest.approx(cam["raw"] * 1.1)
    assert cam["stream"].frame_lines == 1536 and cam["line_rate"] == 1536 * 5
    adc = channel({"type": "samples", "adc_ch": 2, "sps": 50e6, "bits": 16}, 0)
    assert adc["rate"] == 2 * 50e6 * 16 and adc["pixel_rate"] == 0


def test_buffers_in_frames_and_milliseconds():
    p = _project(
        ("CAM", {"data_role": "producer", "data_channels": [
            {"name": "F", "type": "frame", "pixels": 100, "rows": 50, "bits": 8, "fps": 10}]}),
        ("ADC", {"data_role": "producer", "data_channels": [
            {"name": "S", "type": "samples", "adc_ch": 1, "sps": 1e6, "bits": 16}]}),
        ("P", {"data_role": "processor", "data_buffers": [
            {"name": "two frames", "size": 2, "unit": "frames", "channel": "F"},
            {"name": "10 ms of samples", "size": 10, "unit": "ms", "channel": "S"}]}),
        links=[("CAM", "P", {}), ("ADC", "P", {})])
    buf = {x.name: x.bits for x in rows(compute(p))["P"].buffers}
    assert buf["two frames"] == 2 * 100 * 50 * 8
    assert buf["10 ms of samples"] == pytest.approx(0.010 * 16e6)


def test_processor_overhead_after_compression():
    p = _project(("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 100e6}]}),
                 ("P", {"data_role": "processor", "compression": 4, "proc_overhead": 0.05}),
                 links=[("S", "P", {})])
    assert rows(compute(p))["P"].rate_out == pytest.approx(100e6 / 4 * 1.05)


def _downlink_project(dl_rate, share_imaging=10, share_contact=10, live=False):
    p = _project(
        ("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 80e6}], "state": "off"}),
        ("M", {"data_role": "storage", "sto_type": "SSD", "sto_write": 100e6, "sto_read": 50e6,
               "sto_size": 100 * GBYTE, "quantity": 1}),
        ("TX", {"data_role": "downlink", "dl_rate": dl_rate, "dl_eff": 1.0, "state": "off"}),
        links=[("S", "M", {}), ("M", "TX", {})] + ([("S", "TX", {"share": 0.25})] if live else []))
    p.add_system_state("IMAGING")
    p.add_system_state("CONTACT")
    b = {x.name: x for x in p.blocks.values()}
    b["S"].state_overrides["IMAGING"] = "on"
    b["TX"].state_overrides["CONTACT"] = "on"
    if live:
        b["TX"].state_overrides["IMAGING"] = "on"
    p.settings["state_shares"] = {"": 100 - share_imaging - share_contact, "IMAGING": share_imaging,
                                  "CONTACT": share_contact}
    return p


def test_downlink_plays_back_storage_and_balances_the_day():
    p = _downlink_project(dl_rate=100e6)  # 10 % imaging at 80, 10 % contact at 100 Mbit/s: it keeps up
    p.settings["active_system_state"] = "CONTACT"
    d = compute(p)
    st, tx = rows(d)["M"], rows(d)["TX"]
    assert tx.dl_playback == pytest.approx(100e6) and tx.dl_live == 0 and tx.severity == "ok"
    assert st.rate_out == pytest.approx(100e6)
    assert st.read_util == pytest.approx(12.5e6 / 50e6)  # 12.5 MB/s of 50 MB/s read
    assert st.day_in == pytest.approx(0.1 * 80e6 / 8 * 86400)
    assert st.day_out == pytest.approx(0.1 * 100e6 / 8 * 86400)
    assert st.days_to_full is None
    assert d.day_downlinked == pytest.approx(st.day_in)  # no more than was written


def test_too_slow_downlink_fills_the_storage():
    d = compute(_downlink_project(dl_rate=40e6))
    st = rows(d)["M"]
    gain = 0.1 * (80e6 - 40e6) / 8 * 86400
    assert st.days_to_full == pytest.approx(100 * GBYTE / gain)
    assert any("downlink can't keep up" in i.message and i.severity == "error" for i in d.issues)


def test_live_data_goes_first_and_storage_takes_the_rest():
    p = _downlink_project(dl_rate=100e6, live=True)
    p.settings["active_system_state"] = "IMAGING"
    tx = rows(compute(p))["TX"]
    assert tx.dl_live == pytest.approx(20e6) and tx.dl_playback == pytest.approx(80e6)


def test_smallsat_example_is_a_clean_design():
    from powertree.example import build_smallsat_data_example
    d = compute(build_smallsat_data_example())
    assert not [i for i in d.issues if i.severity in ("warn", "error")]
    r = rows(d)
    assert r["Camera"].rate_out == pytest.approx(4096 * 3072 * 12 * 2 * 1.02)
    assert r["SDR"].rate_out == pytest.approx(2 * 20e6 * 16 * 1.03)
    assert r["eMMC"].days_to_full is None and r["eMMC"].day_out > r["eMMC"].day_in


def test_ethernet_efficiency_from_protocol_and_mtu():
    from powertree.datarate import ethernet_efficiency
    assert ethernet_efficiency({"eth_proto": "UDP/IPv4", "eth_mtu": 1500}) == pytest.approx(1472 / 1538)
    assert ethernet_efficiency({"eth_proto": "TCP/IPv4", "eth_mtu": 1500}) == pytest.approx(1460 / 1538)
    assert ethernet_efficiency({"eth_proto": "UDP/IPv4", "eth_mtu": 9000}) == pytest.approx(8972 / 9038)
    p = _project(("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 900e6}]}),
                 ("R", {}), links=[("S", "R", {"standard": "Ethernet 1G", "eth_mtu": 9000})])
    l = compute(p).links[0]
    assert l.capacity == pytest.approx(1e9 * 8972 / 9038) and l.util == pytest.approx(0.9 / (8972 / 9038))


def test_rate_fields_offer_other_units():
    from powertree.datarate import BIT_RATE_UNITS, BYTE_RATE_UNITS, LINK_FIELDS, STORAGE_FIELDS
    lane = next(f for f in LINK_FIELDS if f.key == "lane_rate")
    assert dict(lane.units)["Gbit/s"] == 1e9 and dict(lane.units)["MB/s"] == 8e6 and lane.units == BIT_RATE_UNITS
    write = next(f for f in STORAGE_FIELDS if f.key == "sto_write")
    assert dict(write.units)["MB/s"] == 1e6 and dict(write.units)["Gbit/s"] == 1e9 / 8 and write.units == BYTE_RATE_UNITS


def test_pipeline_stages_and_taps():
    p = _project(
        ("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 1000e6}]}),
        ("P", {"data_role": "processor", "data_stages": [
            {"name": "drop fill", "kind": "discard", "pct": 0.2},
            {"name": "bin 2x2", "kind": "reduce", "ratio": 4, "core_rate": 50e6},
            {"name": "packets", "kind": "add", "pct": 0.1}]}),
        ("A", {}), ("B", {}), ("C", {}),
        links=[("S", "P", {}), ("P", "A", {"payload": "raw"}), ("P", "B", {"payload": "stage:1"}),
               ("P", "C", {})])
    d = compute(p)
    proc = rows(d)["P"]
    assert [s_["rate_out"] for s_ in proc.stages] == pytest.approx([800e6, 200e6, 220e6])
    assert proc.stages[1]["cores"] == 2  # 100 MB/s into 50 MB/s cores
    rate = {l.dst_name: l.rate for l in d.links}
    assert rate["A"] == pytest.approx(1000e6) and rate["B"] == pytest.approx(800e6) and rate["C"] == pytest.approx(220e6)


def test_old_files_with_compression_fields_still_work():
    from powertree.datarate import stages
    st = stages({"compression": 2.0, "proc_overhead": 0.05, "comp_rate": 100e6})
    assert [x["kind"] for x in st] == ["reduce", "add"] and st[0]["ratio"] == 2.0


def test_blocks_outside_the_budget_are_left_out_but_their_pins_count():
    p = _project(
        ("OBC", {"data_role": "producer", "data_budget": False,
                 "data_channels": [{"type": "fixed", "rate": 50e6}]}),
        ("P", {"data_role": "processor"}),
        links=[("OBC", "P", {"standard": "Ethernet 1G"})])
    d = compute(p)
    assert not d.links and "OBC" not in rows(d)
    assert rows(d)["P"].io_need == 12  # RGMII to the PHY is still on the FPGA


def test_downlink_from_modulation_and_passes():
    from powertree.datarate import downlink_info_rate
    assert downlink_info_rate({"dl_mode": "modcod", "dl_symrate": 100e6, "dl_mod": "8PSK", "dl_code": 0.5}) == 150e6
    p = _downlink_project(dl_rate=100e6)
    tx = next(b for b in p.blocks.values() if b.name == "TX")
    tx.params.update({"dl_contacts": "passes", "dl_passes": 6, "dl_pass_min": 10})
    st = rows(compute(p))["M"]
    assert st.day_out == pytest.approx(100e6 / 8 * 6 * 600)


def _fpga_flow(routes=None, extra_links=()):
    """sensor -> FPGA[ram ctrl, preproc, compress, nand ctrl] with a DDR round trip and two NANDs."""
    p = _project(
        ("S", {"data_role": "producer", "data_channels": [{"name": "D", "type": "fixed", "rate": 8000e6}]}),
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "ram", "name": "RAM controller", "kind": "pass"},
            {"id": "pre", "name": "Preprocessing", "kind": "discard", "pct": 0.25},
            {"id": "cmp", "name": "Compression", "kind": "reduce", "ratio": 2},
            {"id": "nc", "name": "NAND controller", "kind": "pass", "core_rate": 200e6, "count": 4}],
            "data_routes": routes if routes is not None else [
                {"from": "pre", "to": "cmp"}, {"from": "cmp", "to": "nc"}]}),
        ("DDR", {"data_role": "memory", "mem_mts": 3200, "mem_width": 64, "mem_burst": 8, "mem_eff": 1.0}),
        ("N1", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_size": GBYTE}),
        ("N2", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_size": GBYTE}),
        links=[("S", "F", {"dst_fn": "ram"}),
               ("F", "DDR", {"standard": "Memory / NAND bus", "src_fn": "ram"}),
               ("DDR", "F", {"standard": "Memory / NAND bus", "dst_fn": "pre"}),
               ("F", "N1", {"standard": "Memory / NAND bus", "src_fn": "nc", "share": 0.5}),
               ("F", "N2", {"standard": "Memory / NAND bus", "src_fn": "nc", "share": 0.5}),
               *extra_links])
    return p


def test_flow_through_fpga_functions_with_a_ram_round_trip_and_split_storage():
    d = compute(_fpga_flow())
    r = rows(d)
    assert not [i for i in d.issues if "loop" in i.message]  # FPGA -> DDR -> FPGA is not a loop: different functions
    ddr = r["DDR"]
    assert ddr.rate_in == pytest.approx(8000e6) and ddr.mem_read == pytest.approx(8000e6)
    assert ddr.mem_demand == pytest.approx(16000e6 / 8)  # written once, read once
    st = {x["id"]: x for x in r["F"].stages}
    assert st["pre"]["rate_out"] == pytest.approx(6000e6) and st["cmp"]["rate_out"] == pytest.approx(3000e6)
    assert r["N1"].rate_in == pytest.approx(1500e6) and r["N2"].rate_in == pytest.approx(1500e6)
    assert st["nc"]["util"] == pytest.approx(375e6 / 800e6)  # 4 controllers x 200 MB/s for 375 MB/s
    names = [[h["name"] for h in path] for path in d.paths]
    assert ["S", "F · RAM controller", "DDR", "F · Preprocessing", "F · Compression", "F · NAND controller",
            "N1"] in names
    assert r["F"].routes[0] == {"from": "pre", "to": "cmp", "share": 1.0, "rate": pytest.approx(6000e6)}


def test_parallel_paths_inside_the_fpga():
    # preprocessing feeds both compression (to the NANDs) and, raw, a second NAND controller path
    p = _fpga_flow(routes=[{"from": "pre", "to": "cmp"}, {"from": "cmp", "to": "nc"},
                           {"from": "pre", "to": "nc", "share": 0.1}])
    st = {x["id"]: x for x in rows(compute(p))["F"].stages}
    assert st["nc"]["rate_in"] == pytest.approx(3000e6 + 600e6)


# -- a memory as a buffer: two-way links, read back no faster than what follows takes ----------------------
def _buffered(nand_write=1000e6, run_s=10.0, mem_gbit=8.0, mode="what follows", ratio=2.0):
    p = _project(
        ("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 8 * 3000e6}]}),  # 3 GB/s
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "ram", "name": "RAM controller", "kind": "pass"},
            {"id": "cmp", "name": "Compression", "kind": "reduce", "ratio": ratio}],
            "data_routes": [{"from": "ram", "to": "cmp"}]}),
        ("DDR", {"data_role": "memory", "mem_mts": 3200, "mem_width": 64, "mem_burst": 8, "mem_eff": 1.0,
                 "mem_size": mem_gbit * 1024**3, "mem_drain_mode": mode}),
        ("N", {"data_role": "storage", "sto_type": "SSD", "sto_write": nand_write, "sto_size": 100 * GBYTE}),
        links=[("S", "F", {"dst_fn": "ram"}),
               ("F", "DDR", {"standard": "Memory / NAND bus", "src_fn": "ram", "read_back": True}),
               ("F", "N", {"standard": "Memory / NAND bus", "src_fn": "cmp"})])
    p.settings["data_run_s"] = run_s
    return p


def test_two_way_link_sends_the_data_through_the_memory():
    d = compute(_buffered(nand_write=5000e6))  # the NAND keeps up: nothing builds up
    r = rows(d)
    link = next(l for l in d.links if l.dst_name == "DDR")
    assert link.rate == pytest.approx(24e9) and link.back_rate == pytest.approx(24e9)  # written and read back
    assert r["DDR"].mem_demand == pytest.approx(6000e6)  # 3 GB/s each way
    assert r["N"].rate_in == pytest.approx(24e9 / 2)  # what was read back, compressed - not read twice
    assert r["DDR"].fill_rate == 0 and r["DDR"].overflow_s is None
    names = [[h["name"] for h in path] for path in d.paths]
    assert ["S", "F · RAM controller", "DDR", "F · Compression", "N"] in names


def test_memory_fills_when_what_follows_is_slower():
    # the NAND takes 1 GB/s of compressed data = 2 GB/s through the 2:1 compression, but 3 GB/s comes in
    d = compute(_buffered(nand_write=1000e6, run_s=10, mem_gbit=64))
    ddr = rows(d)["DDR"]
    assert ddr.drain == pytest.approx(2000e6 * 8)
    assert ddr.fill_rate == pytest.approx(1000e6 * 8)  # 1 GB/s builds up
    assert ddr.run_fill == pytest.approx(10 * 1000e6)  # 10 GB after the 10 s run
    assert ddr.mem_free == pytest.approx(64 * 1024**3 / 8)
    assert ddr.overflow_s == pytest.approx(64 * 1024**3 / 8 / 1000e6)
    assert ddr.empty_s == pytest.approx(10 * 1000e6 / 2000e6)  # read empty at 2 GB/s afterwards
    assert rows(d)["N"].rate_in == pytest.approx(1000e6 * 8)  # the NAND writes as fast as it can
    assert any("fills at 1 GB/s" in i.message for i in d.issues)


def test_rates_in_messages_follow_the_rate_unit_setting():
    p = _buffered(nand_write=1000e6, run_s=10, mem_gbit=64)
    p.settings["rate_unit"] = "bit"  # all in bit/s, as networks quote them
    assert any("fills at 8 Gbit/s" in i.message for i in compute(p).issues)
    p.settings["rate_unit"] = "byte"  # all in B/s, links too
    msgs = [i.message for i in compute(p).issues]
    assert any("fills at 1 GB/s" in m for m in msgs) and not any("bit/s" in m for m in msgs)
    p.settings["rate_unit"] = "auto"
    assert any("fills at 1 GB/s" in i.message for i in compute(p).issues)


def test_memory_overflowing_in_a_run_is_an_error():
    d = compute(_buffered(nand_write=1000e6, run_s=60, mem_gbit=8))  # 60 GB to hold, 1 GB fits
    assert rows(d)["DDR"].severity == "error"
    assert any("overflows after" in i.message for i in d.issues)


def test_fitted_controllers_also_limit_the_read_back():
    p = _buffered(nand_write=5000e6, ratio=1.0)
    f = next(b for b in p.blocks.values() if b.name == "F")
    f.params["data_stages"][1].update({"kind": "pass", "count": 2, "core_rate": 1000e6})  # 2 x 1 GB/s
    ddr = rows(compute(p))["DDR"]
    assert ddr.drain == pytest.approx(2000e6 * 8) and ddr.fill_rate == pytest.approx(1000e6 * 8)


def test_memory_read_back_as_fast_as_written_never_fills():
    ddr = rows(compute(_buffered(nand_write=1000e6, mode="it is written")))["DDR"]
    assert ddr.fill_rate == 0 and ddr.drain is None


# -- control lines: SPI / UART / CAN / SpaceWire with traffic of their own, beside the data path --------------
def test_control_line_with_own_traffic_is_checked_but_stays_off_the_data_path():
    p = _fpga_flow(extra_links=[("F", "S", {"standard": "SPI", "lane_rate": 10e6, "payload": "none",
                                            "own_fwd": 200e3, "own_back": 50e3})])
    d = compute(p)
    assert not [i for i in d.issues if "loop" in i.message]  # F -> S doesn't feed the data back to the sensor
    r = rows(d)
    assert r["S"].rate_out == pytest.approx(8000e6) and r["N1"].rate_in == pytest.approx(1500e6)
    spi = links(d)[("F", "S")]
    assert spi.rate == pytest.approx(200e3) and spi.own_back == pytest.approx(50e3) and not spi.half_duplex
    assert spi.util == pytest.approx(200e3 / (10e6 * 0.95))  # full duplex: the busier direction
    assert r["F"].rate_out == pytest.approx(3000e6)  # the commands aren't the FPGA's data output
    assert any(c["what"] == "SPI transmitter" and c["to"] == "S" for c in r["F"].controllers)
    assert ["S", "F · RAM controller", "DDR", "F · Preprocessing", "F · Compression", "F · NAND controller",
            "N1"] in [[h["name"] for h in path] for path in d.paths]


def test_own_traffic_kept_joins_the_data_and_half_duplex_adds_both_ways():
    p = _project(
        ("HK", {"data_role": "none"}),
        ("M", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_size": GBYTE}),
        links=[("HK", "M", {"standard": "CAN 2.0", "payload": "none", "own_fwd": 300e3, "own_back": 200e3,
                            "own_join": True})])
    d = compute(p)
    can = links(d)[("HK", "M")]
    assert can.half_duplex and can.util == pytest.approx(500e3 / 450e3) and can.severity == "error"
    assert rows(d)["M"].rate_in == pytest.approx(300e3)  # housekeeping kept: it is stored


def test_links_on_a_shared_bus_share_its_capacity():
    p = _project(
        ("OBC", {"data_role": "none"}), ("A", {"data_role": "none"}), ("B", {"data_role": "none"}),
        links=[("OBC", "A", {"standard": "CAN 2.0", "payload": "none", "own_fwd": 100e3, "own_back": 100e3,
                             "bus": "CAN-A"}),
               ("OBC", "B", {"standard": "CAN 2.0", "payload": "none", "own_fwd": 50e3, "own_back": 50e3,
                             "bus": "can-a"})])
    d = compute(p)
    for l in d.links:
        assert l.bus_links == 2 and l.bus_rate == pytest.approx(300e3) and l.util == pytest.approx(300e3 / 450e3)
    assert sum("Bus CAN-A" in i.message for i in d.issues) == 0  # 67 %: under the 80 % margin
    sheet = datacalc.sheet(p, d)
    assert any("columns" in it and "Own →" in it["columns"] for it in sheet[0]["items"])


def test_own_traffic_only_while_both_ends_are_on():
    p = _project(("OBC", {"data_role": "none"}), ("TX", {"data_role": "downlink", "dl_rate": 1e6}),
                 links=[("OBC", "TX", {"standard": "UART", "payload": "none", "own_fwd": 10e3})])
    next(b for b in p.blocks.values() if b.name == "TX").params["state"] = "off"
    assert links(compute(p))[("OBC", "TX")].rate == 0


# -- playback: storage read back through the FPGA, over Ethernet to an OBC, out on several bands -------------
def _playback(eth="Ethernet 10G", ka_state="on", fill=True):
    p = _project(
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "rd", "name": "NAND read-out", "kind": "pass"},
            {"id": "eth", "name": "Ethernet MAC", "kind": "pass"}], "data_routes": [{"from": "rd", "to": "eth"}]}),
        ("N", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_read": 1e9, "sto_size": GBYTE}),
        ("OBC", {"data_role": "none"}),
        ("KA", {"data_role": "downlink", "dl_rate": 1000e6, "dl_eff": 1.0, "state": ka_state}),
        ("X", {"data_role": "downlink", "dl_rate": 250e6, "dl_eff": 1.0}),
        links=[("N", "F", {"standard": "Memory / NAND bus", "dst_fn": "rd"}),
               ("F", "OBC", {"standard": eth, "src_fn": "eth"}),
               ("OBC", "KA", {"standard": "Custom", "lane_rate": 10e9, "fill": fill}),
               ("OBC", "X", {"standard": "Custom", "lane_rate": 10e9, "fill": fill})])
    return p


def test_playback_goes_back_through_the_fpga_and_obc_to_both_bands():
    d = compute(_playback())
    r = rows(d)
    assert r["N"].rate_out == pytest.approx(1250e6)  # what both bands can send
    assert r["KA"].dl_playback == pytest.approx(1000e6) and r["X"].dl_playback == pytest.approx(250e6)
    assert r["KA"].dl_live == 0 and r["KA"].severity == "ok"  # playback isn't live data overloading it
    assert links(d)[("F", "OBC")].rate == pytest.approx(1250e6)
    assert {v["name"]: v["rate"] for v in r["N"].playback_via} == {"KA": pytest.approx(1000e6),
                                                                  "X": pytest.approx(250e6)}


def test_ethernet_limits_the_playback_and_an_off_band_takes_none():
    eth1g = 1000e6 * (1500 - 28) / (1500 + 38)
    r = rows(compute(_playback(eth="Ethernet 1G")))
    assert r["N"].rate_out == pytest.approx(eth1g)  # the Ethernet, not the bands, sets the pace
    assert r["KA"].rate_in + r["X"].rate_in == pytest.approx(eth1g)
    assert r["KA"].rate_in / r["X"].rate_in == pytest.approx(4)  # shared by capacity
    r = rows(compute(_playback(ka_state="off")))
    assert r["KA"].rate_in == 0 and r["X"].rate_in == pytest.approx(250e6)


def test_two_way_storage_link_plays_back_through_the_controller_that_writes_it():
    p = _project(
        ("S", {"data_role": "producer", "state": "off", "data_channels": [{"type": "fixed", "rate": 800e6}]}),
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "nc", "name": "NAND controller", "kind": "pass", "count": 2, "core_rate": 100e6},
            {"id": "eth", "name": "Ethernet MAC", "kind": "pass"}], "data_routes": [{"from": "nc", "to": "eth"}]}),
        ("N", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_read": 1e9, "sto_size": GBYTE}),
        ("TX", {"data_role": "downlink", "dl_rate": 2000e6, "dl_eff": 1.0}),
        links=[("S", "F", {"dst_fn": "nc"}),
               ("F", "N", {"standard": "Memory / NAND bus", "src_fn": "nc", "read_back": True}),
               ("F", "TX", {"standard": "Custom", "lane_rate": 10e9, "src_fn": "eth"})])
    d = compute(p)
    r = rows(d)
    # the controllers (2 x 100 MB/s) set the playback pace, below the transmitter's 2 Gbit/s
    assert r["N"].rate_out == pytest.approx(1600e6) and r["TX"].dl_playback == pytest.approx(1600e6)
    assert links(d)[("F", "N")].back_rate == pytest.approx(1600e6)
    nc = next(x for x in r["F"].stages if x["id"] == "nc")
    assert nc["rate_read"] == pytest.approx(1600e6) and nc["util"] == pytest.approx(1.0)
    assert [h["name"] for h in d.paths[0]][-3:] == ["F · NAND controller (read back)", "F · Ethernet MAC", "TX"]


def test_two_rams_each_with_its_own_controller_and_an_unwired_copy_gets_nothing():
    p = _project(
        ("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 8000e6}]}),
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "split", "name": "Splitter", "kind": "pass"},
            {"id": "r1", "name": "RAM controller", "kind": "pass"},
            {"id": "r2", "name": "RAM controller (copy)", "kind": "pass"},
            {"id": "spare", "name": "RAM controller (copy 2)", "kind": "pass"},
            {"id": "out", "name": "Merge", "kind": "pass"}],
            "data_routes": [{"from": "split", "to": "r1", "share": 0.5}, {"from": "split", "to": "r2", "share": 0.5},
                            {"from": "r1", "to": "out"}, {"from": "r2", "to": "out"}]}),
        ("D1", {"data_role": "memory", "mem_mts": 3200, "mem_width": 64, "mem_burst": 8, "mem_eff": 1.0}),
        ("D2", {"data_role": "memory", "mem_mts": 3200, "mem_width": 64, "mem_burst": 8, "mem_eff": 1.0}),
        ("N", {"data_role": "storage", "sto_type": "SSD", "sto_write": 2e9, "sto_size": GBYTE}),
        links=[("S", "F", {}),
               ("F", "D1", {"standard": "Memory / NAND bus", "src_fn": "r1", "read_back": True}),
               ("F", "D2", {"standard": "Memory / NAND bus", "src_fn": "r2", "read_back": True}),
               ("F", "N", {"standard": "Memory / NAND bus", "src_fn": "out"})])
    d = compute(p)
    r = rows(d)
    assert r["D1"].rate_in == pytest.approx(4000e6) and r["D2"].rate_in == pytest.approx(4000e6)
    assert r["N"].rate_in == pytest.approx(8000e6)
    st = {x["id"]: x for x in r["F"].stages}
    assert st["spare"]["rate_in"] == 0  # unwired: no data until it is connected
    assert [c["to"] for c in r["F"].controllers if c["what"].endswith("controller")][:2] == ["D1", "D2"]


# -- control IPs, redundant links, FPGA resources, configuration memory ------------------------------------
def _payload_fpga(**extra_links):
    p = _project(
        ("ADC", {"data_role": "producer", "data_channels": [{"type": "samples", "adc_ch": 1, "sps": 10e6,
                                                             "bits": 16}]}),
        ("ADC2", {"data_role": "producer", "data_channels": [{"type": "samples", "adc_ch": 1, "sps": 10e6,
                                                              "bits": 16}]}),
        ("F", {"data_role": "processor", "lut_avail": 10_000, "ff_avail": 20_000, "dsp_avail": 10,
               "data_stages": [
                   {"id": "rx", "name": "ADC receiver", "kind": "pass", "lut": 500, "ff": 800},
                   {"id": "cmp", "name": "Compression", "kind": "reduce", "ratio": 2, "lut": 6000, "ff": 9000,
                    "dsp": 4, "core_rate": 100e6, "count": 1},
                   {"id": "spi", "name": "SPI master", "kind": "control", "lut": 300, "ff": 400,
                    "core_rate": 1e6, "count": 1},
                   {"id": "eth", "name": "Ethernet MAC", "kind": "pass", "area": "OBC communication",
                    "lut": 4000, "ff": 6000}],
               "data_routes": [{"from": "rx", "to": "cmp"}, {"from": "cmp", "to": "eth"}]}),
        ("OBC", {"data_role": "none"}),
        links=[("ADC", "F", {"standard": "LVDS (raw)", "dst_fn": "rx"}),
               ("F", "ADC", {"standard": "SPI", "src_fn": "spi", "own_fwd": 1e6, "own_back": 1e6, "bus": "SPI0"}),
               ("F", "ADC2", {"standard": "SPI", "src_fn": "spi", "own_fwd": 1e6, "own_back": 1e6, "bus": "SPI0"}),
               ("F", "OBC", {"standard": "Ethernet 100M", "src_fn": "eth"}),
               *extra_links.get("links", [])])
    return p


def test_an_spi_ip_to_adcs_is_a_control_line_not_the_data():
    d = compute(_payload_fpga())
    r = rows(d)
    assert not [i for i in d.issues if "loop" in i.message]
    spi = links(d)[("F", "ADC")]
    assert spi.payload == "none" and spi.rate == pytest.approx(1e6)  # its own traffic, not 80 Mbit/s of data
    assert spi.bus_links == 2 and spi.bus_rate == pytest.approx(4e6)  # one SPI bus to both ADCs
    assert r["OBC"].rate_in == pytest.approx(80e6)  # the data path doesn't fork into the SPI
    st = {x["id"]: x for x in r["F"].stages}
    assert st["spi"]["rate_in"] == pytest.approx(2e6) and st["spi"]["rate_out"] == pytest.approx(2e6)
    assert st["spi"]["area"] == "Control & housekeeping"
    # a link drawn from the processor's output into an ADC is a control line by default too
    p = _payload_fpga()
    l = next(x for x in p.signal_links if x["dependent"] == next(b for b in p.blocks if p.blocks[b].name == "ADC2"))
    l.pop("src_fn")
    assert links(compute(p))[("F", "ADC2")].rate == pytest.approx(1e6)


def test_fpga_resources_and_areas():
    r = rows(compute(_payload_fpga()))["F"]
    res = {x["what"]: x for x in r.resources}
    assert res["LUTs"]["need"] == 500 + 6000 + 300 + 4000 and res["LUTs"]["util"] == pytest.approx(1.08)
    assert r.severity == "error"  # more LUTs than the part has
    areas = {a["name"]: a for a in r.areas}
    assert set(areas) == {"Data path", "Control & housekeeping", "OBC communication"}
    assert areas["OBC communication"]["lut"] == 4000 and areas["OBC communication"]["rate_out"] == pytest.approx(80e6)
    assert areas["Control & housekeeping"]["links"] == 2


def test_main_and_redundant_links_and_parallel_ones():
    p = _payload_fpga()
    f = next(b for b in p.blocks if p.blocks[b].name == "F")
    obc = next(b for b in p.blocks if p.blocks[b].name == "OBC")
    red = p.add_signal_link(f, obc, "Ethernet B", data=True)
    red.update({**link_defaults("Ethernet 10M (T1S)"), "src_fn": "eth", "standby": True})
    d = compute(p)
    b = next(l for l in d.links if l.label == "Ethernet B")
    assert b.rate == 0 and b.standby
    assert b.failover_util == pytest.approx(80e6 / b.capacity) and b.severity == "error"  # 10M can't take over
    assert rows(d)["OBC"].rate_in == pytest.approx(80e6)
    # both working in parallel: they share the data by capacity, the OBC gets it once
    red.update({**link_defaults("Ethernet 100M"), "standby": False})
    d = compute(p)
    assert rows(d)["OBC"].rate_in == pytest.approx(80e6)
    assert [round(l.rate) for l in d.links if l.dst_name == "OBC"] == [40e6, 40e6]
    assert sum(1 for path in d.paths if path[-1]["name"] == "OBC") == 1  # one path, not two


def test_configuration_memory():
    p = _project(
        ("F", {"data_role": "processor", "cfg_bits": 128 * MBIT}),
        ("CFG", {"data_role": "config", "cfg_size": 256 * MBIT, "cfg_images": 2, "cfg_max_s": 0.2}),
        links=[("CFG", "F", {"standard": "Quad SPI"})])
    d = compute(p)
    cfg = rows(d)["CFG"]
    assert cfg.cfg_need == 256 * MBIT and cfg.util == pytest.approx(1.0) and cfg.severity == "error"  # too slow
    assert cfg.cfg_time == pytest.approx(128 * MBIT / (4 * 100e6 * 0.98))
    assert any("configuration takes" in i.message for i in d.issues)  # 0.34 s > 0.2 s
    assert links(d)[("CFG", "F")].payload == "none"
    assert [c["what"] for c in rows(d)["F"].controllers] == ["Configuration interface"]


def test_one_spi_master_drives_a_bus_and_two_ports_dont_double_the_playback():
    r = rows(compute(_payload_fpga()))["F"]
    spi = [c for c in r.controllers if c["what"].startswith("SPI master")]
    assert len(spi) == 1 and spi[0]["to"] == "ADC, ADC2" and spi[0]["detail"] == "bus SPI0: 2 devices"
    on_bus = [x for x in r.io_detail if x["standard"] == "SPI"]
    assert [x["pins"] for x in on_bus] == [4, 1]  # SCLK, MOSI, MISO, CS - then a chip select
    # the imager plays back over two Ethernet PHYs to the same two transmitters: no more than they can send
    p = build_data_example()
    p.settings["active_system_state"] = None
    d = compute(p)
    tx = {b.name: b for b in d.blocks if b.role == "downlink"}
    assert tx["Ka-band TX"].dl_playback == pytest.approx(1.71e9) and tx["X-band TX"].dl_playback == pytest.approx(
        213.75e6)
    eth = [l for l in d.links if l.label == "XFI"]
    assert [l.rate for l in eth] == [pytest.approx((1.71e9 + 213.75e6) / 2)] * 2  # shared by the two ports


# -- splitting a function's output, control lines through relays, wiring checks ------------------------------
def _two_controllers(split):
    return _project(
        ("S", {"data_role": "producer", "data_channels": [{"type": "fixed", "rate": 800e6}]}),
        ("F", {"data_role": "processor", "data_stages": [
            {"id": "cmp", "name": "Compression", "kind": "reduce", "ratio": 2, "split": split},
            {"id": "n1", "name": "NAND controller", "kind": "pass", "count": 2, "core_rate": 100e6},
            {"id": "n2", "name": "NAND controller (copy)", "kind": "pass", "count": 1, "core_rate": 100e6}],
            "data_routes": [{"from": "cmp", "to": "n1"}, {"from": "cmp", "to": "n2"}]}),
        ("N1", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_size": GBYTE}),
        ("N2", {"data_role": "storage", "sto_type": "SSD", "sto_write": 1e9, "sto_size": GBYTE}),
        links=[("S", "F", {"dst_fn": "cmp"}),
               ("F", "N1", {"standard": "Memory / NAND bus", "src_fn": "n1"}),
               ("F", "N2", {"standard": "Memory / NAND bus", "src_fn": "n2"})])


def test_a_function_copies_or_splits_its_output():
    r = rows(compute(_two_controllers("copy to each")))
    assert r["N1"].rate_in == pytest.approx(400e6) and r["N2"].rate_in == pytest.approx(400e6)  # a copy each
    r = rows(compute(_two_controllers("split evenly")))
    assert r["N1"].rate_in == pytest.approx(200e6) and r["N2"].rate_in == pytest.approx(200e6)
    r = rows(compute(_two_controllers("split by capacity")))  # 2 x 100 MB/s vs 1 x 100 MB/s
    assert r["N1"].rate_in == pytest.approx(400e6 * 2 / 3) and r["N2"].rate_in == pytest.approx(400e6 / 3)


def test_a_relay_fed_by_control_lines_passes_a_control_line_on():
    p = _project(
        ("F", {"data_role": "processor", "data_stages": [{"id": "spi", "name": "SPI master", "kind": "control"}]}),
        ("LS", {"data_role": "none"}), ("ADC", {"data_role": "none"}),
        links=[("F", "LS", {"standard": "SPI", "src_fn": "spi"}), ("LS", "ADC", {"standard": "SPI"})])
    assert links(compute(p))[("LS", "ADC")].payload == "none"


def test_wiring_checks():
    p = _two_controllers("copy to each")
    ids = {b.name: b.id for b in p.blocks.values()}
    # NAND 2 linked the wrong way round: read, never written
    l = next(x for x in p.signal_links if x["dependent"] == ids["N2"])
    l.update({"provider": ids["N2"], "dependent": ids["F"], "dst_fn": "n2", "src_fn": None})
    f = p.blocks[ids["F"]]
    f.params["data_stages"].append({"id": "spare", "name": "Spare MAC", "kind": "pass"})
    f.params["data_stages"].append({"id": "spi", "name": "SPI master", "kind": "control"})
    f.params["data_routes"].append({"from": "spi", "to": "spare"})
    msgs = [i.message for i in compute(p).issues]
    assert any(m.startswith("Nothing is written to N2") for m in msgs)
    assert any("the route from SPI master to Spare MAC carries nothing" in m for m in msgs)
    f.params["data_routes"].pop()
    assert any("Spare MAC gets no data" in m for m in [i.message for i in compute(p).issues])
