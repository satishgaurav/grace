"""Example architecture: 12 V -> buck -> (PMIC | LDO) -> FPGA + NAND + MCU.  Placeholder part data."""
from __future__ import annotations

from .library import by_key, instantiate, load_library
from .model import Project


def build_example() -> Project:
    lib = by_key(load_library())
    p = Project()
    # one column per stage, 224 px blocks 56 px apart; the load switch has its own, before the NAND
    src = instantiate(p, lib["src_12v"], 0, 180)
    buck = instantiate(p, lib["buck"], 280, 180)
    pmic = instantiate(p, lib["pmic"], 560, 40)
    ldo = instantiate(p, lib["ldo"], 560, 360)
    nand_sw = instantiate(p, lib["lsw"], 840, 250)
    fpga = instantiate(p, lib["fpga"], 1120, 0)
    nand = instantiate(p, lib["nand"], 1120, 230)
    mcu = instantiate(p, lib["mcu"], 1120, 420)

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
    """A push-broom imager's payload data path, after the CIS125 sizing workbook: a TDI sensor (PAN 40 segments x
    416 px - 5 of them dummy - x 4 rows, MS 20 x 416 px x 6 rows at half the line rate, 12 bit, 450 km orbit,
    0.5 m GSD) over 20 x 2 Gbit/s 8b/10b lanes into an FPGA that drops the dummy pixels, buffers the pixels in a
    x16 DDR4-2400 and compresses 1.5:1 into three NV-DDR3 SLC NAND devices. Between imaging runs the NAND
    controllers read it back and the FPGA's Ethernet MAC sends it through a 10G PHY to the OBC, which downlinks it on a Ka-band (600 Msym/s 16APSK
    3/4, 16 passes x 12 min a day) and an X-band transmitter (100 Msym/s 8PSK 3/4, 10 passes x 10 min), shared
    by capacity. Imaging takes 2 % of a 5-year mission. Placeholder power and reliability data."""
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
            {"name": "PAN", "type": "image", "pixels": 40 * 416, "rows": 4, "bits": 12, "line_div": 1.0},
            {"name": "MS", "type": "image", "pixels": 20 * 416, "rows": 6, "bits": 12, "line_div": 2.0}]})
    sensor.state_overrides["IMAGING"] = "on"
    fpga.params.update({
        "mpn": "XQKU15P", **fpga_defaults("XQKU15P"),
        # the functions inside: pixels arrive, lose their dummies, go to the DDR4 through the RAM controller and
        # come back to be compressed, then the NAND controllers (one per NAND interface) write them away
        "data_stages": [
            # Readout_Calcs: each 416-pixel segment starts with 5 dummy pixels, not stored
            {"id": "drop", "name": "Drop dummy pixels", "kind": "discard", "pct": 5 / 416, "lut": 2000, "ff": 3000},
            {"id": "ramc", "name": "RAM controller", "kind": "pass", "lut": 12000, "ff": 15000},
            # the compressor IP: 600 MB/s and 8 x 36 kbit BRAM per core (FPGA_RAM sheet)
            {"id": "comp", "name": "Lossless compression", "kind": "reduce", "ratio": 1.5, "core_rate": 600e6,
             "core_ram": 288 * KBIT, "lut": 25000, "ff": 30000, "dsp": 8},
            # NAND sheet: one controller per interface, 258 MB/s each at the typical program time
            # they also read the NAND back between runs (a two-way link), on to the Ethernet MAC
            {"id": "nandc", "name": "NAND controller", "kind": "pass", "count": 6, "core_rate": 258e6, "lut": 4000,
             "ff": 5000},
            # OBC communication: playback over two 10G Ethernet ports working in parallel, telecommands and
            # housekeeping over a main + redundant SpaceWire
            {"id": "eth", "name": "10G Ethernet MAC", "kind": "pass", "area": "OBC communication", "count": 2,
             "lut": 6000, "ff": 9000},
            {"id": "spw", "name": "SpaceWire codec (TC/HK)", "kind": "control", "area": "OBC communication",
             "count": 2, "core_rate": 25e6, "lut": 1500, "ff": 1800},
            # control & housekeeping: one SPI master configures the sensor, another reads two housekeeping ADCs
            # on one bus
            {"id": "spi", "name": "Sensor SPI master", "kind": "control", "lut": 300, "ff": 400},
            {"id": "spihk", "name": "HK SPI master", "kind": "control", "lut": 300, "ff": 400}],
        "data_routes": [{"from": "drop", "to": "ramc"}, {"from": "ramc", "to": "comp"},
                        {"from": "comp", "to": "nandc"}, {"from": "nandc", "to": "eth"}],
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
    mcu.name = "OBC"  # passes the playback on to the transmitters
    phy = instantiate(p, lib["eth_phy"], 1040, 520)
    phy.name = "Ethernet PHY"
    phy.ports = [{"name": "VDD18", "vnom": 1.8, "tol": 5, "model": "current", "typ": 0.45, "max": 0.6},
                 {"name": "VDDIO", "vnom": 3.3, "tol": 5, "model": "current", "typ": 0.02, "max": 0.04}]
    phy.params["mpn"] = "10GBASE-T PHY"
    phy.name = "Ethernet PHY A"
    phy_b = instantiate(p, lib["eth_phy"], 1040, 640)
    phy_b.name, phy_b.ports, phy_b.params["mpn"] = "Ethernet PHY B", [dict(x) for x in phy.ports], "10GBASE-T PHY"
    hk = []
    for k, y in ((1, 600), (2, 700)):
        a = instantiate(p, lib["adc"], 460, y)
        a.name = f"HK ADC {k}"
        # housekeeping ADCs (temperatures, voltages): their samples come back over the SPI bus, as its own
        # traffic - not on the data path
        a.params.update({"data_role": "none", "mpn": "8-ch 12-bit HK ADC", "data_channels": []})
        a.ports[0]["typ"], a.ports[1]["typ"] = 0.005, 0.002
        hk.append(a)
    lvl = instantiate(p, lib["level_shifter"], 460, 520)
    lvl.name = "Level shifter"  # the FPGA's 1.8 V SPI to the 3.3 V housekeeping ADCs
    cfg = instantiate(p, lib["cfg_flash"], 460, 800)
    cfg.name = "Config flash"
    cfg.params.update({"mpn": "1 Gbit QSPI NOR", "cfg_size": 1024.0 * 1024**2, "cfg_images": 2, "cfg_max_s": 1.0})
    tx = instantiate(p, lib["generic_load"], 1520, 260)
    tx.name = "Ka-band TX"
    tx.ports[0].update(name="VIN", vnom=12.0, typ=25.0, max=30.0, idle=2.0)
    tx.params.update({"data_role": "downlink", "mpn": "Ka-band TX", "dl_mode": "modcod", "dl_symrate": 600e6,
                      "dl_mod": "16APSK", "dl_code": 0.75, "dl_eff": 0.95, "dl_contacts": "passes",
                      "dl_passes": 16, "dl_pass_min": 12,
                      "theta_ja": 1.0})  # on a cooled baseplate
    tx.state_overrides["IMAGING"] = "off"  # plays back between imaging runs; passes set its daily volume
    xtx = instantiate(p, lib["generic_load"], 1520, 480)
    xtx.name = "X-band TX"
    xtx.ports[0].update(name="VIN", vnom=12.0, typ=12.0, max=15.0, idle=1.0)
    xtx.params.update({"data_role": "downlink", "mpn": "X-band TX", "dl_mode": "modcod", "dl_symrate": 100e6,
                       "dl_mod": "8PSK", "dl_code": 0.75, "dl_eff": 0.95, "dl_contacts": "passes",
                       "dl_passes": 10, "dl_pass_min": 10, "theta_ja": 1.0})
    xtx.state_overrides["IMAGING"] = "off"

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
    p.connect(src.id, 0, tx.id, 0)
    p.connect(src.id, 0, xtx.id, 0)
    p.connect(pmic.id, 1, phy.id, 0)
    p.connect(ldo.id, 0, phy.id, 1)
    p.connect(pmic.id, 1, phy_b.id, 0)
    p.connect(ldo.id, 0, phy_b.id, 1)
    for a in hk:
        p.connect(pmic.id, 1, a.id, 0)
        p.connect(pmic.id, 2, a.id, 1)
    p.connect(ldo.id, 0, cfg.id, 0)
    p.connect(pmic.id, 1, lvl.id, 0)
    p.connect(ldo.id, 0, lvl.id, 1)

    def data_link(a, b, label, standard, **kw):
        link = p.add_signal_link(a.id, b.id, label, data=True)
        link.update({"data": True, **link_defaults(standard), **kw})

    data_link(sensor, fpga, "pixels", "SERDES 8b/10b", lanes=20, dst_fn="drop")
    # one bus both ways: the RAM controller writes the pixels to the DDR4 and passes on what it reads back
    data_link(fpga, ddr, "frame store", BLOCK_CHECKED, src_fn="ramc", read_back=True)
    # one bus both ways: the NAND controllers write it while imaging and play it back between runs, on to the
    # Ethernet MAC, through the PHY to the OBC (its commands back and the payload's housekeeping ride along),
    # then to both transmitters in proportion to what each can send
    data_link(fpga, nand, "compressed ⇄ playback", BLOCK_CHECKED, src_fn="nandc", read_back=True)
    # two Ethernet ports in parallel: the playback is shared between them by capacity
    for x in (phy, phy_b):
        data_link(fpga, x, "XFI", "Ethernet 10G", src_fn="eth", fill=True)
        data_link(x, mcu, "playback", "Ethernet 10G")
    # telecommands and housekeeping: SpaceWire, main and redundant (cold standby)
    data_link(fpga, mcu, "TC/HK main", "SpaceWire", src_fn="spw", payload="none", own_fwd=200e3, own_back=50e3)
    data_link(fpga, mcu, "TC/HK redundant", "SpaceWire", src_fn="spw", payload="none", standby=True)
    # the HK SPI master through a level shifter to the two housekeeping ADCs on one bus
    data_link(fpga, lvl, "HK SPI", "SPI", lane_rate=10e6, src_fn="spihk", payload="none", own_fwd=20e3,
              own_back=192e3)
    for a in hk:
        data_link(lvl, a, "HK", "SPI", lane_rate=10e6, payload="none", bus="SPI HK", own_fwd=10e3, own_back=96e3)
    data_link(cfg, fpga, "bitstream", "Quad SPI")
    data_link(mcu, tx, "Ka playback", "SERDES 8b/10b", lanes=4, lane_rate=2500e6, fill=True)
    data_link(mcu, xtx, "X playback", "LVDS (raw)", lanes=2, lane_rate=400e6, fill=True)
    # a control line, not on the data path: the FPGA sets the sensor's registers over SPI and reads its status
    data_link(fpga, sensor, "sensor config", "SPI", lane_rate=10e6, src_fn="spi", own_fwd=100e3, own_back=20e3)
    return p


def build_smallsat_data_example() -> Project:
    """A small Earth-observation and RF-monitoring satellite's data path - a different shape from the imager
    example: a frame camera (4096 x 3072, 12 bit, 2 frames/s) over Camera Link and a two-channel SDR (20 MS/s,
    14-bit samples in 16-bit words) over JESD204B into a Zynq UltraScale+ that buffers frames in LPDDR4,
    compresses 2:1 and packetises, writes to two eMMC devices, and an X-band transmitter that plays the
    storage back during ground contacts (100 Msym/s QPSK 3/4); the OBC talks to the payload over Ethernet. Imaging takes 1.5 % of the
    mission, ground contacts 6 % (about 86 min a day). Placeholder power and reliability data."""
    from .datarate import BLOCK_CHECKED, GBYTE, KBIT, fpga_defaults, link_defaults, memory_defaults
    lib = by_key(load_library())
    p = Project()
    p.settings.update({"mission_h": 5 * 8760.0, "mission_unit": "y", "data_run_s": 600.0,
                       "state_shares": {"": 92.5, "IMAGING": 1.5, "DOWNLINK": 6.0},
                       "active_system_state": "IMAGING"})
    p.add_system_state("IMAGING")
    p.add_system_state("DOWNLINK")
    src = instantiate(p, lib["src_12v"], 0, 300)
    buck = instantiate(p, lib["buck"], 220, 300)
    pmic = instantiate(p, lib["pmic"], 460, 160)
    ldo = instantiate(p, lib["ldo"], 460, 440)
    cam = instantiate(p, lib["sensor"], 740, -40)
    sdr = instantiate(p, lib["sensor"], 1000, -40)
    fpga = instantiate(p, lib["fpga"], 860, 150)
    obc = instantiate(p, lib["mcu"], 740, 470)
    ddr = instantiate(p, lib["ddr4"], 1180, 120)
    emmc = instantiate(p, lib["nand"], 1180, 330)
    tx = instantiate(p, lib["generic_load"], 1180, 520)

    buck.ports[0]["vout"] = 3.6
    pmic.ports[0].update(vout=0.85, imax=4.0)
    pmic.ports[1]["vout"] = 1.8
    pmic.ports[2].update(name="BUCK3", vout=1.1, mode="switching", eta=0.88, imax=1.0)  # LPDDR4 VDD2
    ldo.ports[0].update(vout=3.3, imax=1.0)
    ddr.ports = [{**ddr.ports[0], "name": "VDD2", "vnom": 1.1}]
    tx.ports[0].update(name="VIN", vnom=12.0, typ=15.0, max=18.0, idle=0.0)
    cam.name, sdr.name, fpga.name, obc.name, ddr.name, emmc.name, tx.name = (
        "Camera", "SDR", "Payload FPGA", "OBC", "LPDDR4", "eMMC", "X-band TX")

    cam.params.update({"mpn": "CMV12000-class", "state": "idle", "data_channels": [
        {"name": "Frames", "type": "frame", "pixels": 4096, "rows": 3072, "fps": 2.0, "bits": 12,
         "overhead": 0.02}]})
    sdr.params.update({"mpn": "AD9361-class", "state": "idle", "data_channels": [
        {"name": "IQ", "type": "samples", "adc_ch": 2, "sps": 20e6, "bits": 16, "overhead": 0.03}]})
    for b in (cam, sdr):
        b.state_overrides["IMAGING"] = "on"
    fpga.params.update({
        "mpn": "XQZU9EG", **fpga_defaults("XQZU9EG"), "proc_clock": 200e6, "proc_width": 64, "io_other": 24,
        # two paths in parallel: camera frames through the LPDDR4 frame buffer and compression; SDR samples
        # decimated on the fly; both packetised and written by the eMMC hosts
        "data_stages": [
            {"id": "grab", "name": "Frame grabber", "kind": "pass"},
            {"id": "comp", "name": "Compression", "kind": "reduce", "ratio": 2.0, "core_rate": 100e6,
             "core_ram": 288 * KBIT},
            {"id": "ddc", "name": "Decimation (DDC)", "kind": "reduce", "ratio": 4.0},
            {"id": "pkt", "name": "CCSDS packets", "kind": "add", "pct": 0.05},
            {"id": "host", "name": "eMMC host", "kind": "pass", "count": 2, "core_rate": 150e6}],
        "data_routes": [{"from": "grab", "to": "comp"}, {"from": "comp", "to": "pkt"}, {"from": "ddc", "to": "pkt"},
                        {"from": "pkt", "to": "host"}],
        "data_buffers": [
            {"name": "Frame buffer", "size": 2, "unit": "frames", "channel": "Frames", "copies": 1,
             "place": "external"},
            {"name": "Line buffers", "size": 16, "unit": "lines", "channel": "Frames", "copies": 1,
             "place": "internal"},
            {"name": "SDR FIFO", "size": 5, "unit": "ms", "channel": "IQ", "copies": 1, "place": "internal"},
            {"name": "Packet buffers", "size": 512, "unit": "kbit", "channel": "", "copies": 2,
             "place": "internal"}]})
    ddr.params.update({**memory_defaults("LPDDR4"), "mpn": "LPDDR4 x32"})
    emmc.params.update({
        "mpn": "eMMC 128 GB (pSLC)", "quantity": 2, "sto_type": "eMMC", "sto_size": 128 * GBYTE,
        "sto_write": 150e6, "sto_read": 250e6, "sto_endurance": 3000})
    obc.params.update({"data_role": "producer",
                       "data_channels": [{"name": "HK", "type": "fixed", "rate": 0.1e6, "overhead": 0.1}]})
    tx.params.update({"data_role": "downlink", "mpn": "X-band TX", "dl_mode": "modcod", "dl_symrate": 100e6,
                      "dl_mod": "QPSK", "dl_code": 0.75, "dl_eff": 0.95, "state": "off", "theta_ja": 5.0})
    tx.state_overrides["DOWNLINK"] = "on"

    p.connect(src.id, 0, buck.id, 0)
    p.connect(src.id, 0, tx.id, 0)
    p.connect(buck.id, 0, pmic.id, 0)
    p.connect(buck.id, 0, ldo.id, 0)
    p.connect(pmic.id, 0, fpga.id, 0)
    p.connect(pmic.id, 1, fpga.id, 1)
    p.connect(ldo.id, 0, fpga.id, 2)
    p.connect(pmic.id, 1, cam.id, 0)
    p.connect(pmic.id, 1, sdr.id, 0)
    p.connect(pmic.id, 2, ddr.id, 0)
    p.connect(ldo.id, 0, emmc.id, 0)
    p.connect(pmic.id, 1, emmc.id, 1)
    p.connect(ldo.id, 0, obc.id, 0)

    def data_link(a, b, label, standard, **kw):
        link = p.add_signal_link(a.id, b.id, label, data=True)
        link.update({"data": True, **link_defaults(standard), **kw})

    data_link(cam, fpga, "frames", "Camera Link", dst_fn="grab")
    data_link(sdr, fpga, "IQ", "JESD204B", lane_rate=6250e6, dst_fn="ddc")
    # the OBC's housekeeping goes into the packets (stored, downlinked); its commands to the FPGA and the FPGA's
    # status back are the link's own traffic
    data_link(obc, fpga, "TC/HK", "Ethernet 100M", dst_fn="pkt", own_fwd=20e3, own_back=200e3)
    data_link(fpga, ddr, "frame buffer", BLOCK_CHECKED, src_fn="grab", read_back=True)
    data_link(fpga, emmc, "packets", BLOCK_CHECKED, src_fn="host")
    data_link(emmc, tx, "playback", "LVDS (raw)", lanes=4, lane_rate=200e6)
    # control lines beside the data path: the OBC commands the transmitter and the SDR on one CAN bus and
    # collects their housekeeping; the FPGA configures the camera over UART
    can = {"payload": "none", "bus": "Platform CAN"}
    data_link(obc, tx, "TX control", "CAN 2.0", own_fwd=5e3, own_back=20e3, **can)
    data_link(obc, sdr, "SDR control", "CAN 2.0", own_fwd=10e3, own_back=40e3, **can)
    data_link(fpga, cam, "camera config", "UART", payload="none", own_fwd=9.6e3, own_back=9.6e3)
    return p
