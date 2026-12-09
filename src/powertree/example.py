"""Example architecture: 12 V -> buck -> (PMIC | LDO) -> FPGA + NAND + MCU.  Placeholder part data."""
from __future__ import annotations

from .library import by_key, instantiate, load_library
from .model import Project


def build_example() -> Project:
    lib = by_key(load_library())
    p = Project()
    src = instantiate(p, lib["src_12v"], 0, 160)
    buck = instantiate(p, lib["buck"], 260, 160)
    pmic = instantiate(p, lib["pmic"], 540, 40)
    ldo = instantiate(p, lib["ldo"], 540, 330)
    fpga = instantiate(p, lib["fpga"], 840, 20)
    nand = instantiate(p, lib["nand"], 840, 260)
    mcu = instantiate(p, lib["mcu"], 840, 430)
    nand_sw = instantiate(p, lib["lsw"], 700, 260)

    buck.ports[0]["vout"] = 3.6    # intermediate rail; headroom for the 3.3 V LDO outputs
    pmic.ports[0]["vout"] = 0.85   # BUCK1 -> FPGA VCCINT
    pmic.ports[1]["vout"] = 1.8    # BUCK2 -> FPGA VCCAUX + NAND VCCQ
    pmic.ports[2]["vout"] = 3.3    # LDO1  -> FPGA VCCO + NAND VCC (via load switch)
    ldo.ports[0]["vout"] = 3.3     # MCU rail

    p.connect(src.id, 0, buck.id, 0)
    p.connect(buck.id, 0, pmic.id, 0)
    p.connect(buck.id, 0, ldo.id, 0)
    p.connect(pmic.id, 0, fpga.id, 0)
    p.connect(pmic.id, 1, fpga.id, 1)
    p.connect(pmic.id, 2, fpga.id, 2)
    p.connect(pmic.id, 1, nand.id, 1)
    p.connect(ldo.id, 0, mcu.id, 0)
    p.connect(pmic.id, 2, nand_sw.id, 0)
    p.connect(nand_sw.id, 0, nand.id, 0)
    return p


def build_data_example() -> Project:
    """A push-broom imager's data path, after the CIS125 sizing workbook: a TDI sensor (PAN 16440 px x 4 rows,
    MS 8220 px x 6 rows at half the line rate, 12 bit, 450 km orbit, 0.5 m GSD) over 20 x 2 Gbit/s 8b/10b lanes
    into an FPGA (line buffers, 1.5:1 lossless compression), raw pixels buffered in a x16 DDR4-2400, three NV-DDR3
    SLC NAND devices, and an MCU sending housekeeping over CAN. Imaging takes 2 % of a 5-year mission.
    Placeholder power and reliability data."""
    from .datarate import BLOCK_CHECKED, GBYTE, KBIT, fpga_defaults, link_defaults
    lib = by_key(load_library())
    p = Project()
    p.settings.update({"mission_h": 5 * 8760.0, "mission_unit": "y", "data_run_s": 360.0,
                       "state_shares": {"": 98.0, "IMAGING": 2.0}, "active_system_state": "IMAGING"})
    p.add_system_state("IMAGING")
    src = instantiate(p, lib["src_12v"], 0, 260)
    buck = instantiate(p, lib["buck"], 220, 260)
    pmic = instantiate(p, lib["pmic"], 460, 120)
    ldo = instantiate(p, lib["ldo"], 460, 400)
    sensor = instantiate(p, lib["sensor"], 740, 0)
    fpga = instantiate(p, lib["fpga"], 740, 170)
    mcu = instantiate(p, lib["mcu"], 740, 430)
    ddr = instantiate(p, lib["ddr4"], 1040, 80)
    nand = instantiate(p, lib["nand"], 1040, 300)

    buck.ports[0]["vout"] = 3.6
    pmic.ports[0].update(vout=0.85, imax=4.0)  # FPGA VCCINT
    pmic.ports[1]["vout"] = 1.8  # FPGA VCCAUX, NAND VCCQ, sensor
    pmic.ports[2].update(name="BUCK3", vout=1.2, mode="switching", eta=0.88, imax=1.0)  # DDR4 VDD
    ldo.ports[0].update(vout=3.3, imax=1.0)  # FPGA VCCO, NAND VCC, MCU
    ddr.ports = ddr.ports[:1]
    sensor.name, fpga.name, ddr.name, nand.name = "CIS125", "FPGA", "DDR4", "NAND"
    sensor.params.update({
        "mpn": "CIS125", "state": "idle", "line_rate_mode": "orbit", "orbit_alt": 450e3, "gsd": 0.5,
        "data_channels": [
            {"name": "PAN", "type": "image", "pixels": 16440, "rows": 4, "bits": 12, "line_div": 1.0},
            {"name": "MS", "type": "image", "pixels": 8220, "rows": 6, "bits": 12, "line_div": 2.0}]})
    sensor.state_overrides["IMAGING"] = "on"
    fpga.params.update({
        "mpn": "XQKU15P", **fpga_defaults("XQKU15P"), "compression": 1.5, "comp_rate": 600e6,
        "comp_ram": 288 * KBIT,
        # sensor control (reset, 7 LVDS pairs: trigger, clocks, SPI), power sequencing 6, monitoring 6, PWM DACs 11
        "io_other": 1 + 14 + 6 + 6 + 11,
        "data_buffers": [
            {"name": "PAN A-B delay", "size": 72, "unit": "lines", "channel": "PAN", "copies": 1,
             "place": "internal"},
            {"name": "PAN output", "size": 2, "unit": "lines", "channel": "PAN", "copies": 1, "place": "internal"},
            {"name": "MS output", "size": 2, "unit": "lines", "channel": "MS", "copies": 1, "place": "internal"},
            {"name": "NAND page buffers", "size": 4 * 4 * 18592 * 8 / 1024, "unit": "kbit", "channel": "",
             "copies": 1, "place": "internal"},
            {"name": "Ethernet", "size": 224, "unit": "kbit", "channel": "", "copies": 1, "place": "internal"},
            {"name": "Frame store", "size": 1024, "unit": "lines", "channel": "", "copies": 2,
             "place": "external"}]})
    nand.params.update({
        "mpn": "UT81NDQ512G8T", "quantity": 3, "sto_type": "NAND", "sto_size": 189 * GBYTE,
        "sto_endurance": 40000, "nand_if": "NV-DDR3", "nand_mts": 666.0, "nand_tprog": 226e-6,
        "nand_tprog_eol": 750e-6})
    mcu.params.update({"data_role": "producer",
                       "data_channels": [{"name": "HK", "type": "fixed", "rate": 0.05e6}]})

    p.connect(src.id, 0, buck.id, 0)
    p.connect(buck.id, 0, pmic.id, 0)
    p.connect(buck.id, 0, ldo.id, 0)
    p.connect(pmic.id, 0, fpga.id, 0)
    p.connect(pmic.id, 1, fpga.id, 1)
    p.connect(ldo.id, 0, fpga.id, 2)
    p.connect(pmic.id, 1, sensor.id, 0)
    p.connect(pmic.id, 2, ddr.id, 0)
    p.connect(ldo.id, 0, nand.id, 0)
    p.connect(pmic.id, 1, nand.id, 1)
    p.connect(ldo.id, 0, mcu.id, 0)

    def data_link(a, b, label, standard, **kw):
        link = p.add_signal_link(a.id, b.id, label)
        link.update({"data": True, **link_defaults(standard), **kw})

    data_link(sensor, fpga, "pixels", "SERDES 8b/10b", lanes=20)
    data_link(fpga, ddr, "frame store", BLOCK_CHECKED, payload="raw")
    data_link(fpga, nand, "compressed", BLOCK_CHECKED)
    data_link(mcu, fpga, "HK", "CAN 2.0")
    return p
