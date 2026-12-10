"""Data-rate budget: how much data each block makes, moves, buffers and stores, and whether the links, RAM,
external memory and storage keep up.

A block takes a data role (``data_role`` param):

producer   - a sensor / instrument: image channels (pixels x rows x bits at a line rate, the line rate fixed or
             from the orbit: ground speed / GSD) and fixed-rate channels (telemetry, housekeeping).
processor  - an FPGA / MCU: passes on what it receives, compressed by ``compression``; sizes its buffers
             against its internal RAM (rounded up to whole RAM blocks) and counts the compressor cores needed.
memory     - external RAM (DDR3/4/5, LPDDR4/5, QDR-II+/IV, ...): % of its bandwidth busy with the data written to
             it (each byte written and read back on a shared bus), with burst packing of the pixels.
storage    - NAND / eMMC / SSD: write speed (NAND: from the NV-DDR interface and page program timing, typical and
             end of life), devices needed, time to fill, the longest run, and writes over the mission vs.
             endurance. ``quantity`` (a load's field) is the number of devices the data is striped over.
downlink   - a transmitter (X/S/Ka-band, optical): what it sends while On (its system states) is pulled from the
             storage feeding it; data per day in vs. out of each storage gives the backlog.
none       - passes on what it receives unchanged (a relay, a router, an OBC passing data through).

Data moves along signal links marked as data links (``data`` true on the link): the link carries the provider's
output (``payload`` processed, or raw = before compression; auto = raw into a memory, processed otherwise),
times ``share``. Its capacity is lanes x lane rate x efficiency (line coding, framing, protocol); the standards
below fill in typical values.

Units: rates are decimal (Mbit/s = 1e6 bit/s, MB/s = 1e6 B/s); RAM and storage sizes are binary (kbit = 1024
bit, Mbit = 1024^2 bit, GB = 1024^3 B), as FPGA, DRAM and NAND datasheets quote them.
"""
from __future__ import annotations

import math
from contextvars import ContextVar
from dataclasses import dataclass, field

from .model import FieldSpec, Project

KBIT = 1024.0
MBIT = 1024.0**2
GBIT = 1024.0**3
GBYTE = 1024.0**3

# display units a value can be entered in: (label, scale) with display value = stored / scale
BIT_RATE_UNITS = tuple((u, f) for u, f in (("bit/s", 1), ("kbit/s", 1e3), ("Mbit/s", 1e6), ("Gbit/s", 1e9),
                                            ("Tbit/s", 1e12), ("B/s", 8), ("kB/s", 8e3), ("MB/s", 8e6),
                                            ("GB/s", 8e9), ("TB/s", 8e12)))  # stored in bit/s
BYTE_RATE_UNITS = tuple((u, f / 8) for u, f in BIT_RATE_UNITS)  # stored in B/s
SAMPLE_RATE_UNITS = (("S/s", 1), ("kS/s", 1e3), ("MS/s", 1e6), ("GS/s", 1e9))
BYTE_SIZE_UNITS = (("kB", 1024.0), ("MB", 1024.0**2), ("GB", 1024.0**3), ("TB", 1024.0**4),
                   ("Mbit", 1024.0**2 / 8), ("Gbit", 1024.0**3 / 8), ("Tbit", 1024.0**4 / 8))  # stored in bytes
BIT_SIZE_UNITS = (("kbit", 1024.0), ("Mbit", 1024.0**2), ("Gbit", 1024.0**3), ("Tbit", 1024.0**4),
                  ("kB", 8 * 1024.0), ("MB", 8 * 1024.0**2), ("GB", 8 * 1024.0**3))  # stored in bits
FREQ_UNITS = (("Hz", 1), ("kHz", 1e3), ("MHz", 1e6), ("GHz", 1e9))

G = 9.81  # m/s^2
R_EARTH = 6378100.0  # m

ROLES = ("none", "producer", "processor", "memory", "storage", "downlink", "config")
# channel types: "image" = line scan (push-broom / TDI), "frame" = frame camera, "samples" = ADC / SDR / radar
CHANNEL_TYPES = ("image", "frame", "samples", "fixed")

# interface standard -> (lane rate Mbit/s, lanes, efficiency, note). Efficiency = payload share of the line
# rate: line code (8b/10b 0.8, 64b/66b 0.97, 128b/130b 0.985), framing and protocol overhead.
LINK_STANDARDS: dict[str, tuple[float, int, float, str]] = {
    "SpaceWire": (200.0, 1, 0.75, "ECSS-E-ST-50-12C, 2-400 Mbit/s; 10-bit data characters, packet headers/EOP"),
    "SpaceFibre": (6250.0, 1, 0.76, "ECSS-E-ST-50-11C; 8b/10b, frame and flow-control overhead"),
    "CAN 2.0": (1.0, 1, 0.45, "1 Mbit/s max; 8 data bytes in a ~130-bit frame with stuffing"),
    "CAN FD": (5.0, 1, 0.7, "data phase up to 5-8 Mbit/s; 64-byte payloads"),
    "UART": (0.1152, 1, 0.8, "8N1: 8 data bits per 10; 115.2 kbit/s default, set the baud rate"),
    "RS-422/485": (10.0, 1, 0.8, "UART framing over a differential pair"),
    "SPI": (50.0, 1, 0.95, "clock rate x data lines (1, 2 Dual, 4 Quad); small command overhead"),
    "I2C": (0.4, 1, 0.8, "Fast mode 400 kbit/s; 9 clocks per byte plus addressing"),
    "Quad SPI": (100.0, 4, 0.98, "configuration / NOR flash: clock x 4 data lines; command and address overhead"),
    "Octal SPI": (200.0, 8, 0.98, "xSPI NOR flash: clock (DDR: 2 transfers per clock) x 8 data lines"),
    "Parallel NOR (BPI)": (50.0, 16, 0.95, "BPI x16 configuration flash: read cycles per second x 16 data lines"),
    "SelectMAP": (100.0, 16, 1.0, "FPGA parallel configuration port: CCLK x 8 / 16 / 32 data lines"),
    "MIL-STD-1553B": (1.0, 1, 0.5, "20-bit words for 16 data bits, command/status words and gaps"),
    "Ethernet 10M (T1S)": (10.0, 1, 0.957, "10BASE-T1S single pair; efficiency from protocol and MTU"),
    "Ethernet 100M": (100.0, 1, 0.957, "efficiency from protocol and MTU"),
    "Ethernet 1G": (1000.0, 1, 0.957, "efficiency from protocol and MTU"),
    "Ethernet 2.5G": (2500.0, 1, 0.957, "2.5GBASE (SGMII+ / 2500BASE-X); efficiency from protocol and MTU"),
    "LVDS (raw)": (1000.0, 1, 1.0, "source-synchronous LVDS, no line code"),
    "SERDES 8b/10b": (2000.0, 1, 0.8, "e.g. a sensor's 1 GHz DDR outputs: 2 Gbit/s per lane, 8 data bits per 10"),
    "SERDES 64b/66b": (10312.5, 1, 0.97, "e.g. Aurora 64b/66b"),
    "PCIe Gen3": (8000.0, 1, 0.9, "128b/130b and TLP overhead"),
    "Camera Link": (2380.0, 1, 0.857, "85 MHz x 28 bits per Channel Link; 24 of 28 carry pixels; lanes = 1 base, "
                                      "2 medium, 3 full"),
    "CoaXPress": (6250.0, 1, 0.78, "CXP-6 per coax: 8b/10b and packet overhead"),
    "JESD204B": (12500.0, 1, 0.8, "ADC/DAC link, 8b/10b"),
    "JESD204C": (32000.0, 1, 0.96, "ADC/DAC link, 64b/66b"),
    "MIPI CSI-2 (D-PHY)": (2500.0, 4, 0.9, "per data lane; packet headers and line blanking"),
    "WizardLink / TLK2711": (2500.0, 1, 0.8, "space-grade 8b/10b SERDES (TLK2711-SP)"),
    "USB 2.0": (480.0, 1, 0.7, "high speed, bulk transfers"),
    "USB 3.x": (5000.0, 1, 0.75, "SuperSpeed: 8b/10b and protocol overhead"),
    "Ethernet 10G": (10000.0, 1, 0.957, "MAC rate (64b/66b line coding below it); efficiency from protocol and MTU"),
    "Ethernet 25G": (25000.0, 1, 0.957, "MAC rate; efficiency from protocol and MTU"),
    "Ethernet 100G": (100000.0, 1, 0.957, "MAC rate over 4 x 25G lanes; efficiency from protocol and MTU"),
    "Parallel bus": (100.0, 8, 1.0, "lane rate = transfers/s per line, lanes = data lines"),
    "Memory / NAND bus": (0.0, 1, 1.0, "the FPGA's own DDR or NAND interface: its bandwidth is checked on the "
                                       "memory or storage block, not on the link"),
    "Custom": (100.0, 1, 1.0, ""),
}

# memory standard -> (MT/s, data width bits, burst length, efficiency, accesses per byte, capacity Gbit)
MEMORY_STANDARDS: dict[str, tuple[float, int, int, float, float, float]] = {
    "DDR3": (1600.0, 16, 8, 0.85, 2.0, 4.0),
    "DDR4": (2400.0, 16, 8, 0.9, 2.0, 8.0),
    "DDR5": (4800.0, 32, 16, 0.9, 2.0, 16.0),
    "LPDDR4": (3200.0, 32, 16, 0.85, 2.0, 8.0),
    "LPDDR4X": (4266.0, 32, 16, 0.85, 2.0, 8.0),
    "LPDDR5": (6400.0, 32, 16, 0.85, 2.0, 16.0),
    "QDR-II+": (1266.0, 36, 4, 1.0, 1.0, 0.0703125),
    "QDR-IV": (1866.0, 36, 2, 1.0, 1.0, 0.140625),
    "SDR SDRAM": (166.0, 16, 1, 0.8, 2.0, 0.5),
    "Async SRAM": (100.0, 16, 1, 1.0, 2.0, 0.03125),
    "HyperRAM": (400.0, 8, 1, 0.8, 2.0, 0.125),
    "MRAM": (100.0, 16, 1, 1.0, 2.0, 0.03125),
    "Custom": (1000.0, 16, 1, 1.0, 2.0, 1.0),
}

# NAND interface -> default transfer rate per pin (MT/s)
NAND_INTERFACES = {"SDR (async)": 50.0, "NV-DDR": 200.0, "NV-DDR2": 533.0, "NV-DDR3": 666.0, "Toggle": 800.0}

STORAGE_TYPES = ("NAND", "eMMC", "SSD", "other")

# storage alternatives compared on a storage block (New_Calcs: eMMC STORAGE, M.2 SSD STORAGE): sustained write
# B/s per device, capacity bytes per device, note
STORAGE_REFERENCE = {
    "eMMC": (200e6, 256 * 1024**3, "Samsung eMMC, max sequential write"),
    "M.2 SSD": (2000e6, 1024 * 1024**3, "PCIe M.2 SSD sequential write (needs a PCIe/NVMe host)"),
}


@dataclass(frozen=True)
class Fpga:
    """An FPGA candidate (FPGA_Option sheet): block RAM / LSRAM in Mbit, UltraRAM blocks (288 kbit each),
    transceivers, single-ended HP + HD I/O (0 = not listed), configuration bits (0 = not listed)."""
    family: str
    name: str
    bram_mbit: float
    uram: int
    xcvr: int
    hp_io: int = 0
    hd_io: int = 0
    config_bits: float = 0.0

    @property
    def ram_bits(self) -> float:
        return self.bram_mbit * MBIT + self.uram * URAM_BITS

    @property
    def io(self) -> int:
        return self.hp_io + self.hd_io


URAM_BITS = 4096 * 72  # one UltraRAM block: 4k deep x 72 bit = 288 kbit
# single-event upset rates, GEO solar minimum behind 100 mil Al (Lee et al., 16 nm UltraScale+ heavy ion and
# neutron data, as used in the FPGA_Option sheet): per configuration bit and per UltraRAM bit, per day
SEU_CONFIG_PER_BIT_DAY = 9.18e-12
SEU_URAM_PER_BIT_DAY = 5.29e-9


def _bram36(n: int) -> float:
    return n * 36 / 1024


FPGA_CATALOG: tuple[Fpga, ...] = (
    Fpga("PolarFire", "MPF050T", 3.125, 0, 4),
    Fpga("PolarFire", "MPF100T", 6.875, 0, 8),
    Fpga("PolarFire", "MPF200T", 12.03125, 0, 16, 13, 232),
    Fpga("PolarFire", "MPF300T", 18.59375, 0, 16, 276, 236),
    Fpga("PolarFire", "MPF500T", 29.6875, 0, 24, 324, 260),
    Fpga("RT PolarFire", "RTPF500T", 29.6875, 0, 24, 324, 260),
    Fpga("PolarFire SoC", "MPFS025T", 1.640625, 0, 4, 60, 48),
    Fpga("PolarFire SoC", "MPFS095T", 6.015625, 0, 4, 144, 132),
    Fpga("PolarFire SoC", "MPFS160T", 10.15625, 0, 8, 144, 168),
    Fpga("PolarFire SoC", "MPFS250T", 15.859375, 0, 16, 144, 228),
    Fpga("PolarFire SoC", "MPFS460T", 28.515625, 0, 20, 180, 288),
    Fpga("Kintex UltraScale", "XQKU040", _bram36(600), 0, 20),
    Fpga("Kintex UltraScale", "XQKU060", _bram36(1080), 0, 32),
    Fpga("Kintex UltraScale", "XQRKU060", _bram36(1080), 0, 32),
    Fpga("Kintex UltraScale", "XQKU095", _bram36(1680), 0, 64),
    Fpga("Kintex UltraScale", "XCKU115", _bram36(2160), 0, 64),
    Fpga("Kintex UltraScale+", "KU3P", 12.7, 48, 16, 208, 96, 123449056),
    Fpga("Kintex UltraScale+", "KU5P", 16.9, 64, 16, 208, 96, 123449056),
    Fpga("Kintex UltraScale+", "KU9P", 32.1, 0, 28, 208, 96, 212086240),
    Fpga("Kintex UltraScale+", "KU11P", 21.1, 80, 52, 418, 96, 188647264),
    Fpga("Kintex UltraScale+", "KU13P", 26.2, 112, 28, 208, 96, 229605952),
    Fpga("Kintex UltraScale+", "XQKU15P", 34.6, 128, 76, 572, 96, 290744896),
    Fpga("Kintex UltraScale+", "KU19P", 60.8, 288, 32, 468, 72, 521959264),
    Fpga("Virtex UltraScale+", "XQVU3P", 25.3, 320, 40, 520, 0, 213752800),
    Fpga("Virtex UltraScale+", "VU5P", 36.0, 470, 80, 832, 0, 427519232),
    Fpga("Virtex UltraScale+", "XQVU7P", 50.6, 640, 80, 832, 0, 427519232),
    Fpga("Virtex UltraScale+", "VU9P", 75.9, 960, 120, 832, 0, 641272864),
    Fpga("Virtex UltraScale+", "XQVU11P", 70.9, 960, 96, 624, 0, 679913248),
    Fpga("Virtex UltraScale+", "VU13P", 94.5, 1280, 128, 832, 0, 906547008),
    Fpga("Zynq UltraScale+", "ZU3EG", 7.6, 0, 0, 0, 0, 44549344),
    Fpga("Zynq UltraScale+", "ZU4EG", 4.5, 48, 16, 0, 0, 61269472),
    Fpga("Zynq UltraScale+", "ZU5EG", 5.1, 64, 16, 0, 0, 61269472),
    Fpga("Zynq UltraScale+", "ZU6EG", 25.1, 0, 24, 0, 0, 212086240),
    Fpga("Zynq UltraScale+", "ZU7EG", 11.0, 96, 24, 0, 0, 154488448),
    Fpga("Zynq UltraScale+", "XQZU9EG", 32.1, 0, 24, 0, 0, 212086240),
    Fpga("Zynq UltraScale+", "XQZU11EG", 21.1, 80, 48, 416, 96, 188647264),
    Fpga("Zynq UltraScale+", "XQZU15EG", 26.2, 112, 24, 0, 0, 229605952),
    Fpga("Zynq UltraScale+", "ZU17EG", 28.0, 102, 72, 0, 0, 290744896),
    Fpga("Zynq UltraScale+", "XQZU19EG", 34.6, 128, 72, 572, 96, 290744896),
)
FPGA_BY_NAME = {f.name: f for f in FPGA_CATALOG}

# logic resources: name -> (LUTs, flip-flops, DSP blocks), from the vendors' product tables (PolarFire: 4-input
# LUTs / logic elements; UltraScale(+): 6-input LUTs) - check the exact device datasheet
FPGA_LOGIC: dict[str, tuple[int, int, int]] = {
    "MPF050T": (48_000, 48_000, 150), "MPF100T": (109_000, 109_000, 336), "MPF200T": (192_000, 192_000, 588),
    "MPF300T": (300_000, 300_000, 924), "MPF500T": (481_000, 481_000, 1480), "RTPF500T": (481_000, 481_000, 1480),
    "MPFS025T": (23_000, 23_000, 68), "MPFS095T": (93_000, 93_000, 292), "MPFS160T": (161_000, 161_000, 498),
    "MPFS250T": (254_000, 254_000, 784), "MPFS460T": (461_000, 461_000, 1420),
    "XQKU040": (242_400, 484_800, 1920), "XQKU060": (331_680, 663_360, 2760), "XQRKU060": (331_680, 663_360, 2760),
    "XQKU095": (537_600, 1_075_200, 768), "XCKU115": (663_360, 1_326_720, 5520),
    "KU3P": (162_720, 325_440, 1368), "KU5P": (216_960, 433_920, 1824), "KU9P": (274_080, 548_160, 2520),
    "KU11P": (298_560, 597_120, 2928), "KU13P": (341_280, 682_560, 3528), "XQKU15P": (522_720, 1_045_440, 1968),
    "KU19P": (842_880, 1_685_760, 1080),
    "XQVU3P": (394_080, 788_160, 2280), "VU5P": (600_577, 1_201_154, 3474), "XQVU7P": (788_160, 1_576_320, 4560),
    "VU9P": (1_182_240, 2_364_480, 6840), "XQVU11P": (1_296_000, 2_592_000, 9216),
    "VU13P": (1_728_000, 3_456_000, 12288),
    "ZU3EG": (70_560, 141_120, 360), "ZU4EG": (87_840, 175_680, 728), "ZU5EG": (117_120, 234_240, 1248),
    "ZU6EG": (214_604, 429_208, 1973), "ZU7EG": (230_400, 460_800, 1728), "XQZU9EG": (274_080, 548_160, 2520),
    "XQZU11EG": (298_560, 597_120, 2928), "XQZU15EG": (341_280, 682_560, 3528), "ZU17EG": (425_280, 850_560, 1590),
    "XQZU19EG": (522_720, 1_045_440, 1968),
}


def fpga_defaults(name: str) -> dict:
    """The processor fields a catalogue FPGA fills in: its RAM, block size, transceivers and I/O."""
    f = FPGA_BY_NAME.get(name)
    if f is None:
        return {"fpga_part": "custom"}
    block = 288 * KBIT if f.uram else (20 * KBIT if f.family.startswith("PolarFire") else 36 * KBIT)
    lut, ff, dsp = FPGA_LOGIC.get(name, (0, 0, 0))
    return {"fpga_part": name, "ram_int": f.ram_bits, "ram_block": block, "xcvr_avail": f.xcvr, "io_avail": f.io,
            "lut_avail": lut, "ff_avail": ff, "dsp_avail": dsp,
            # flash-based PolarFire keeps its configuration on chip: no bitstream to load from a memory
            "cfg_bits": 0.0 if f.family.startswith(("PolarFire", "RT PolarFire")) else f.config_bits}


# FPGA pins a data link uses at a processor (FPGA_Connection sheet): standard -> (pins per lane, fixed pins,
# transceivers per lane, note)
LINK_PINS: dict[str, tuple[int, int, int, str]] = {
    "SpaceWire": (0, 8, 0, "LVDS Data + Strobe, in and out: 4 pairs"),
    "SpaceFibre": (0, 0, 1, "one transceiver per lane"),
    "CAN 2.0": (0, 3, 0, "TX, RX, standby to a 1.8 V-IO transceiver (e.g. TCAN1044AV)"),
    "CAN FD": (0, 3, 0, "TX, RX, standby to a transceiver"),
    "UART": (0, 2, 0, "TX, RX"),
    "RS-422/485": (0, 4, 0, "TX and RX pairs (LVDS-capable IO)"),
    "SPI": (1, 2, 0, "SCLK, CS + data lines (2 for standard SPI: MOSI, MISO)"),
    "I2C": (0, 2, 0, "SCL, SDA"),
    "Quad SPI": (1, 2, 0, "CLK, CS + 4 data lines"),
    "Octal SPI": (1, 3, 0, "CLK, CS, DQS + 8 data lines"),
    "Parallel NOR (BPI)": (1, 30, 0, "16 data + ~26 address + CE, OE, WE, ADV"),
    "SelectMAP": (1, 6, 0, "data lines + CCLK, CSI, RDWR, PROGRAM, INIT, DONE"),
    "MIL-STD-1553B": (0, 4, 0, "TX/RX and inhibit to the bus transceiver"),
    "Ethernet 10M (T1S)": (0, 4, 0, "MII-lite / SPI to a 10BASE-T1S PHY"),
    "Ethernet 100M": (0, 8, 0, "RMII to a PHY"),
    "Ethernet 1G": (0, 12, 0, "RGMII to a PHY (or 1 transceiver for SGMII)"),
    "Ethernet 2.5G": (0, 0, 1, "one transceiver (SGMII+ / 2500BASE-X)"),
    "LVDS (raw)": (2, 2, 0, "a pair per lane + a clock pair"),
    "SERDES 8b/10b": (0, 0, 1, "one transceiver (Rx or Tx) per lane"),
    "SERDES 64b/66b": (0, 0, 1, "one transceiver per lane"),
    "PCIe Gen3": (0, 0, 1, "one transceiver per lane"),
    "Camera Link": (10, 8, 0, "per Channel Link: 4 data + clock LVDS pairs; + camera control and serial pairs"),
    "CoaXPress": (0, 0, 1, "one transceiver per coax (via an equaliser / driver)"),
    "JESD204B": (0, 4, 1, "one transceiver per lane + SYSREF and SYNC pairs"),
    "JESD204C": (0, 2, 1, "one transceiver per lane + SYSREF pair"),
    "MIPI CSI-2 (D-PHY)": (2, 2, 0, "a pair per data lane + a clock pair (D-PHY-capable I/O)"),
    "WizardLink / TLK2711": (0, 0, 1, "one transceiver per lane (or ~20 I/O to an external TLK2711)"),
    "USB 2.0": (0, 12, 0, "ULPI to a PHY"),
    "USB 3.x": (0, 0, 1, "one transceiver (Tx + Rx pair)"),
    "Ethernet 10G": (0, 0, 1, "one transceiver (XFI/SFI)"),
    "Ethernet 25G": (0, 0, 1, "one transceiver (25GBASE-R)"),
    "Ethernet 100G": (0, 0, 4, "four transceivers (CAUI-4)"),
    "Parallel bus": (1, 2, 0, "a pin per data line + clock and valid"),
    "Custom": (1, 0, 0, "a pin per lane"),
}
NAND_PINS_PER_INTERFACE = 20  # ALE, CE# x2, CLE, DQ[7:0], DQS, DQS_c, RE#, RE_c, WE#, WP#, R/B# x2
DDR_CMD_PINS = 28  # address, bank, command, clock pair, CKE, ODT, CS, reset
EMMC_PINS = 10  # CLK, CMD, DAT[7:0]

DATA_FIELDS = [
    FieldSpec("data_role", "Data role", "choice", "none", choices=ROLES,
              tip="producer: makes data (camera, line scanner, ADC/SDR/radar, housekeeping). processor: FPGA/MCU - "
                  "buffers, compresses, packetises. memory: external RAM. storage: NAND/eMMC/SSD/mass memory. "
                  "downlink: a transmitter, emptying the storage while On. config: the FPGA's configuration memory "
                  "(QSPI / BPI NOR flash). none: passes data on unchanged (PHY, level shifter) or takes it (DAC). "
                  "Data moves along signal links ticked as data links."),
    FieldSpec("data_budget", "In the data budget", "bool", True,
              tip="Untick to keep the block on the diagram (e.g. the OBC at the end of an Ethernet link) but leave "
                  "it and its data links out of the numbers - a payload-only study."),
]

PRODUCER_FIELDS = [
    FieldSpec("line_rate_mode", "Line rate from", "choice", "fixed", choices=("fixed", "orbit"),
              tip="fixed: enter the line rate. orbit: ground speed at the altitude / GSD (push-broom imager)."),
    FieldSpec("line_rate", "Line rate", "float", 1000.0, "lines/s", 1.0, 0, 1e9, 1,
              tip="Lines read out per second (fixed). For a frame camera: frames/s x lines per frame."),
    FieldSpec("orbit_alt", "Orbit altitude", "float", 500e3, "km", 1e3, 0, 1e8, 1,
              tip="Orbit only. Ground speed = sqrt(g Re^4 / (Re + h)^3)."),
    FieldSpec("gsd", "Ground sample distance", "float", 0.5, "m", 1.0, 1e-6, 1e6, 3,
              tip="Orbit only. Line rate = ground speed / GSD."),
]

CHANNEL_FIELDS = [
    FieldSpec("name", "Channel", "str", "PAN"),
    FieldSpec("type", "Type", "choice", "image", choices=CHANNEL_TYPES,
              tip="image: a line scanner (push-broom/TDI) - pixels x rows x bits each line, at the line rate. "
                  "frame: a frame camera - pixels x rows x bits each frame, at the frame rate. samples: an ADC, "
                  "SDR or radar - channels x bits at the sample rate. fixed: a constant rate (telemetry)."),
    FieldSpec("pixels", "Pixels per row", "int", 4096, "", 1.0, 0, 1e9, 0, tip="Across-track pixels / frame width."),
    FieldSpec("rows", "Rows", "int", 1, "", 1.0, 0, 1e6, 0,
              tip="image: rows (TDI sections, bands) read out each line. frame: rows per frame (height)."),
    FieldSpec("fps", "Frame rate", "float", 1.0, "frames/s", 1.0, 0, 1e7, 3, tip="frame only."),
    FieldSpec("adc_ch", "Channels", "int", 1, "", 1.0, 1, 1e6, 0,
              tip="samples only: channels sampled together (I and Q count as 2)."),
    FieldSpec("sps", "Sample rate", "float", 1e6, "MS/s", 1e6, 0, 1e13, 4, tip="samples only: per channel.",
              units=SAMPLE_RATE_UNITS),
    FieldSpec("bits", "Bits per pixel / sample", "int", 12, "bit", 1.0, 1, 64, 0,
              tip="As stored or sent (e.g. a 14-bit ADC sent in 16-bit words: 16)."),
    FieldSpec("line_div", "Line rate ÷", "float", 1.0, "", 1.0, 1e-6, 1e6, 3,
              tip="This channel reads out at the line rate divided by this (e.g. 2 for a multispectral "
                  "channel with twice the pixel size)."),
    FieldSpec("rate", "Fixed rate", "float", 1e6, "Mbit/s", 1e6, 0, 1e15, 4, tip="fixed only.",
              units=BIT_RATE_UNITS),
    FieldSpec("overhead", "Packet overhead", "float", 0.0, "%", 0.01, 0, 10, 2,
              tip="Headers, framing, auxiliary data added to the raw data (e.g. CCSDS space packets, line "
                  "headers, timestamps)."),
]

PROCESSOR_FIELDS = [
    FieldSpec("fpga_part", "FPGA (catalogue)", "choice", "custom", choices=("custom",) + tuple(FPGA_BY_NAME),
              tip="Picking one fills in its RAM, block size, transceivers and I/O from the FPGA_Option catalogue. "
                  "custom: enter them yourself."),
    FieldSpec("ram_int", "Internal RAM", "float", 0.0, "Mbit", MBIT, 0, 1e15, 3,
              tip="Block RAM + UltraRAM / LSRAM available for buffers (0 = no check). 1 Mbit = 1024^2 bit.",
              units=BIT_SIZE_UNITS),
    FieldSpec("ram_block", "RAM block size", "float", 0.0, "kbit", KBIT, 0, 1e12, 1,
              tip="Each buffer is rounded up to whole blocks (UltraRAM 288, BRAM 36, PolarFire LSRAM 20). "
                  "0 = no rounding.",
              units=BIT_SIZE_UNITS),
    FieldSpec("proc_clock", "Processing clock", "float", 0.0, "MHz", 1e6, 0, 1e11, 1,
              tip="Clock of the pixel datapath (0 = no check). Throughput = clock x datapath width.",
              units=FREQ_UNITS),
    FieldSpec("proc_width", "Datapath width", "int", 0, "bit/clock", 1.0, 0, 1e6, 0,
              tip="Bits handled per clock across all parallel datapaths (e.g. 10 pixels x 12 bit = 120)."),
    FieldSpec("mem_ctrl", "Memory controllers", "int", 0, "", 1.0, 0, 64, 0,
              tip="0 = one per memory it writes to. More when a wide memory is split over several controllers."),
    FieldSpec("nand_ctrl", "NAND controllers", "int", 0, "", 1.0, 0, 1024, 0,
              tip="0 = one per NAND interface it drives (interfaces per device x devices), as with one controller "
                  "per interface; set fewer if a controller serves several interfaces."),
    FieldSpec("xcvr_avail", "Transceivers available", "int", 0, "", 1.0, 0, 1e4, 0,
              tip="GTH/GTY/SERDES lanes on the part (0 = no check). Each SERDES/SpaceFibre/PCIe lane uses one."),
    FieldSpec("io_avail", "I/O pins available", "int", 0, "", 1.0, 0, 1e5, 0,
              tip="Single-ended HP + HD I/O in the chosen package (0 = no check)."),
    FieldSpec("io_other", "Other I/O used", "int", 0, "", 1.0, 0, 1e5, 0,
              tip="Pins not on a data link: sensor control (clocks, SPI, reset), power sequencing and monitoring, "
                  "DAC PWMs..."),
    FieldSpec("lut_avail", "LUTs available", "int", 0, "", 1.0, 0, 1e8, 0,
              tip="Logic the functions' LUTs are checked against (0 = no check). Filled in from the catalogue."),
    FieldSpec("ff_avail", "Flip-flops available", "int", 0, "", 1.0, 0, 1e8, 0, tip="0 = no check."),
    FieldSpec("dsp_avail", "DSP blocks available", "int", 0, "", 1.0, 0, 1e6, 0, tip="0 = no check."),
    FieldSpec("cfg_bits", "Bitstream size", "float", 0.0, "Mbit", MBIT, 0, 1e13, 2,
              tip="Configuration bits loaded at power-up from its configuration memory (0 = none: a flash-based "
                  "FPGA such as PolarFire). Checked against the configuration memory linked to it.",
              units=BIT_SIZE_UNITS),
]

STAGE_KINDS = ("pass", "discard", "reduce", "add", "control")
# the area a function belongs to when none is set
DEFAULT_AREA = {"control": "Control & housekeeping"}

STAGE_FIELDS = [
    FieldSpec("name", "Stage", "str", "Compression"),
    FieldSpec("kind", "Does", "choice", "reduce", choices=STAGE_KINDS,
              tip="pass: hands the data on unchanged (a RAM or NAND controller, an interface, a router). discard: "
                  "drops a share (dummy / filler pixels, overscan, line headers, unused channels). reduce: divides it "
                  "by a ratio (compression, binning, decimation, products). add: adds a share (packetisation, CCSDS "
                  "headers, ECC, encryption, time tags). control: an interface or housekeeping IP off the data path "
                  "(SPI / I2C master to ADCs and sensors, UART, CAN, a SpaceWire codec for telecommands, the "
                  "configuration interface) - its links carry their own traffic, not the data."),
    FieldSpec("split", "Out", "choice", "copy to each", choices=("copy to each", "split evenly", "split by capacity"),
              tip="Where it sends its data to several places (routes and links out): copy to each - every one gets "
                  "all of it (a tap for monitoring); split evenly - they share it equally (two NAND controllers, two "
                  "Ethernet ports); split by capacity - in proportion to what each can take (instances x throughput, "
                  "storage write speed, link capacity). A share set on a route or link counts only with copy."),
    FieldSpec("area", "Area", "str", "",
              tip="What part of the design it belongs to - data path, housekeeping, OBC communication, "
                  "configuration... Functions in one area are drawn in one row and their resources and traffic "
                  "are added up together. Blank: data path (control functions: control & housekeeping)."),
    FieldSpec("pct", "Share", "float", 0.0, "%", 0.01, 0, 10, 3, tip="discard / add: the share dropped or added."),
    FieldSpec("ratio", "Ratio", "float", 1.0, ":1", 1.0, 1.0, 1e6, 3, tip="reduce: output = input / ratio."),
    FieldSpec("core_rate", "Throughput per core", "float", 0.0, "MB/s", 1e6, 0, 1e14, 2,
              tip="Input one engine / core / controller handles (0 = no limit). Needed = stage input / this, "
                  "rounded up.", units=BYTE_RATE_UNITS),
    FieldSpec("count", "Instances fitted", "int", 0, "", 1.0, 0, 1e5, 0,
              tip="How many of these the design has (e.g. 6 NAND controllers). 0 = as many as needed. With a "
                  "throughput per core, the load is checked against them."),
    FieldSpec("core_ram", "RAM per core", "float", 0.0, "kbit", KBIT, 0, 1e13, 1,
              tip="Internal RAM each core uses; added to the buffers.", units=BIT_SIZE_UNITS),
    FieldSpec("lut", "LUTs per core", "int", 0, "", 1.0, 0, 1e8, 0,
              tip="Logic one instance takes (from the IP's resource report); x instances, against the FPGA's LUTs."),
    FieldSpec("ff", "Flip-flops per core", "int", 0, "", 1.0, 0, 1e8, 0),
    FieldSpec("dsp", "DSP blocks per core", "int", 0, "", 1.0, 0, 1e6, 0),
]

BUFFER_FIELDS = [
    FieldSpec("name", "Buffer", "str", "Line buffer"),
    FieldSpec("size", "Size", "float", 2.0, "", 1.0, 0, 1e15, 3, tip="In the unit beside it."),
    FieldSpec("unit", "Unit", "choice", "lines", choices=("lines", "frames", "ms", "kbit", "Mbit"),
              tip="lines: lines (line scan) or rows (frame camera) of the incoming data; frames: whole frames; "
                  "ms: milliseconds of the incoming data (any kind, e.g. an ADC FIFO); kbit / Mbit: a fixed size."),
    FieldSpec("channel", "Of channel", "str", "",
              tip="lines / frames / ms: the incoming channel it holds (blank = all channels)."),
    FieldSpec("copies", "Copies", "int", 1, "", 1.0, 1, 1e6, 0,
              tip="How many of these (e.g. ping-pong 2, one per sensor section). Each is rounded to RAM blocks."),
    FieldSpec("place", "Where", "choice", "internal", choices=("internal", "external"),
              tip="internal: FPGA RAM. external: in the memory this block sends raw data to."),
]

MEMORY_FIELDS = [
    FieldSpec("mem_standard", "Standard", "choice", "DDR4", choices=tuple(MEMORY_STANDARDS),
              tip="Picking one fills in typical values below."),
    FieldSpec("mem_mts", "Transfer rate", "float", 2400.0, "MT/s", 1.0, 0, 1e6, 1,
              tip="Data rate per pin (DDR4-2400 = 2400 MT/s). Use the controller's/IP's limit if lower."),
    FieldSpec("mem_width", "Data width (all devices)", "int", 16, "bit", 1.0, 1, 4096, 0,
              tip="e.g. two x16 devices side by side = 32. ECC bits not counted."),
    FieldSpec("mem_burst", "Burst length", "int", 8, "", 1.0, 1, 256, 0,
              tip="Pixels are packed whole into width x burst bits (DDR4 x16 BL8: 128 bit = 10 x 12-bit pixels)."),
    FieldSpec("mem_eff", "Efficiency", "float", 0.9, "", 1.0, 0.01, 1.0, 2,
              tip="Share of the peak rate usable: refresh, bank conflicts, read/write turnaround."),
    FieldSpec("mem_access", "Accesses per byte", "float", 2.0, "", 1.0, 0.1, 100, 2,
              tip="2 = every byte written and read back over one bus (DDR). 1 = separate read and write ports "
                  "(QDR)."),
    FieldSpec("mem_drain_mode", "Read back as fast as", "choice", "what follows",
              choices=("what follows", "it is written", "a set rate"),
              tip="what follows: as fast as the path behind it can take - the NAND / eMMC write speed, a link, a "
                  "downlink, through the functions on the way (a 2:1 compression lets twice as much through). When "
                  "that is slower than the data coming in, the memory fills during a run. it is written: never "
                  "builds up. a set rate: the rate below."),
    FieldSpec("mem_drain", "Read-back rate", "float", 0.0, "MB/s", 1e6, 0, 1e14, 2,
              tip="a set rate only.", units=BYTE_RATE_UNITS),
    FieldSpec("mem_size", "Capacity (all devices)", "float", 8.0 * GBIT, "Gbit", GBIT, 0, 1e18, 3,
              tip="Checked against the external buffers sent to it. 1 Gbit = 1024^3 bit.",
              units=BIT_SIZE_UNITS),
]

STORAGE_FIELDS = [
    FieldSpec("sto_type", "Storage type", "choice", "NAND", choices=STORAGE_TYPES,
              tip="NAND: the write speed is worked out from the interface and page timing below. eMMC/SSD/other: "
                  "enter the sustained write speed. Number of devices = the block's Quantity."),
    FieldSpec("sto_size", "Capacity per device", "float", 189 * GBYTE, "GB", GBYTE, 0, 1e18, 2,
              tip="Usable capacity in the mode used (e.g. SLC = TLC / 3). 1 GB = 1024^3 B.",
              units=BYTE_SIZE_UNITS),
    FieldSpec("sto_write", "Write speed per device", "float", 200e6, "MB/s", 1e6, 0, 1e13, 1,
              tip="Sustained write speed (eMMC, SSD, other). For NAND it is worked out from the timing below.",
              units=BYTE_RATE_UNITS),
    FieldSpec("sto_read", "Read speed per device", "float", 0.0, "MB/s", 1e6, 0, 1e13, 1,
              tip="Sustained read speed for playback to a downlink. 0: NAND - its interface rate; others - "
                  "reads not counted.",
              units=BYTE_RATE_UNITS),
    FieldSpec("sto_endurance", "Endurance (P/E cycles)", "float", 0.0, "cycles", 1.0, 0, 1e9, 0,
              tip="Program/erase cycles (SLC ~ 50k-100k, MLC ~ 3k-10k, TLC ~ 1k-3k). 0 = no check."),
    FieldSpec("nand_if", "NAND interface", "choice", "NV-DDR3", choices=tuple(NAND_INTERFACES)),
    FieldSpec("nand_mts", "Interface rate", "float", 666.0, "MT/s", 1.0, 0, 1e5, 1,
              tip="Transfers per second per pin (NV-DDR3 at 3 ns clock = 666 MT/s). Lower it to the FPGA's limit."),
    FieldSpec("nand_width", "Bus width", "int", 8, "bit", 1.0, 1, 64, 0),
    FieldSpec("nand_page", "Page size (data)", "int", 16384, "B", 1.0, 1, 1e7, 0),
    FieldSpec("nand_spare", "Spare / ECC bytes", "int", 2208, "B", 1.0, 0, 1e7, 0,
              tip="Spare area transferred with each page."),
    FieldSpec("nand_cmd", "Command overhead", "int", 80, "B", 1.0, 0, 1e6, 0,
              tip="Command and address cycles per page program."),
    FieldSpec("nand_tprog", "Page program time (typ)", "float", 226e-6, "us", 1e-6, 0, 1, 1,
              tip="tPROG typical, from the datasheet."),
    FieldSpec("nand_tprog_eol", "Page program time (max/end of life)", "float", 750e-6, "us", 1e-6, 0, 1, 1,
              tip="tPROG max: programming slows down as the device wears."),
    FieldSpec("nand_luns", "LUNs per interface", "int", 4, "", 1.0, 1, 64, 0,
              tip="Dies interleaved on one interface: data goes to the next LUN while the others program."),
    FieldSpec("nand_ifs", "Interfaces per device", "int", 2, "", 1.0, 1, 16, 0),
]

MODULATIONS = {"BPSK": 1, "QPSK": 2, "OQPSK": 2, "8PSK": 3, "16APSK": 4, "32APSK": 5, "64APSK": 6}

DOWNLINK_FIELDS = [
    FieldSpec("dl_mode", "Rate from", "choice", "rate", choices=("rate", "modcod"),
              tip="rate: enter the information rate. modcod: symbol rate x bits per symbol (modulation) x code rate."),
    FieldSpec("dl_rate", "Information rate", "float", 100e6, "Mbit/s", 1e6, 0, 1e13, 3,
              tip="User data rate after channel coding (e.g. X-band 150 Mbit/s, S-band 2 Mbit/s).",
              units=BIT_RATE_UNITS),
    FieldSpec("dl_symrate", "Symbol rate", "float", 100e6, "Msym/s", 1e6, 0, 1e13, 3, tip="modcod only."),
    FieldSpec("dl_mod", "Modulation", "choice", "QPSK", choices=tuple(MODULATIONS), tip="modcod only."),
    FieldSpec("dl_code", "Code rate", "float", 0.75, "", 1.0, 0.01, 1.0, 4,
              tip="modcod only: information bits per coded bit (e.g. LDPC 7/8 = 0.875, DVB-S2 QPSK 3/4 = 0.75)."),
    FieldSpec("dl_eff", "Efficiency", "float", 0.95, "", 1.0, 0.01, 1.0, 3,
              tip="Share left for data: transfer frame headers, idle frames, retransmissions."),
    FieldSpec("dl_contacts", "Contact time from", "choice", "profile", choices=("profile", "passes"),
              tip="profile: the share of the mission profile in states where this block is On. passes: ground "
                  "passes per day x usable minutes per pass."),
    FieldSpec("dl_passes", "Passes per day", "float", 4.0, "", 1.0, 0, 1e4, 2,
              tip="passes only: over all ground stations."),
    FieldSpec("dl_pass_min", "Usable minutes per pass", "float", 8.0, "min", 1.0, 0, 1440, 2,
              tip="passes only: above the minimum elevation, after acquisition."),
]

CONFIG_FIELDS = [
    FieldSpec("cfg_size", "Flash size", "float", 512 * MBIT, "Mbit", MBIT, 0, 1e13, 1,
              tip="Capacity of the configuration memory (all devices).", units=BIT_SIZE_UNITS),
    FieldSpec("cfg_images", "Images stored", "int", 2, "", 1.0, 1, 64, 0,
              tip="Bitstreams kept: e.g. 2 = golden + update image, 3 with a spare (triple-image for SEU scrubbing)."),
    FieldSpec("cfg_max_s", "Configuration time allowed", "float", 0.0, "s", 1.0, 0, 1e5, 2,
              tip="Longest the FPGA may take to configure at power-up / reload (0 = no check)."),
]

LINK_FIELDS = [
    FieldSpec("standard", "Standard", "choice", "SpaceWire", choices=tuple(LINK_STANDARDS),
              tip="Picking one fills in its typical lane rate and efficiency."),
    FieldSpec("lane_rate", "Lane rate", "float", 200e6, "Mbit/s", 1e6, 0, 1e15, 4,
              tip="Line rate of one lane (SPI: the clock rate; UART: the baud rate).",
              units=BIT_RATE_UNITS),
    FieldSpec("lanes", "Lanes", "int", 1, "", 1.0, 1, 1024, 0,
              tip="Lanes / data lines used in parallel (SPI Quad = 4, a sensor's 20 outputs = 20)."),
    FieldSpec("efficiency", "Efficiency", "float", 0.75, "", 1.0, 0.01, 1.0, 3,
              tip="Payload share of the line rate: line coding (8b/10b = 0.8), framing, protocol overhead."),
    FieldSpec("eth_proto", "Protocol", "choice", "UDP/IPv4", choices=("UDP/IPv4", "TCP/IPv4", "raw Ethernet"),
              tip="Ethernet only: headers inside each frame - UDP + IPv4 28 bytes, TCP + IPv4 40 (ACKs not "
                  "counted), raw 0."),
    FieldSpec("eth_mtu", "MTU", "int", 1500, "B", 1.0, 64, 65535, 0,
              tip="Ethernet only: bytes per frame payload (1500 standard, 9000 jumbo frames)."),
    FieldSpec("read_back", "Two-way: read back", "bool", False,
              tip="Into a memory or a storage: what is written is read back over the same link (one bus, one "
                  "controller, an arrow each way). What the function / block at this end passes on is then what it "
                  "reads back - from a memory as it is written, from a storage (NAND, eMMC, SSD) as fast as what "
                  "follows can take it (playback to the downlinks)."),
    FieldSpec("back_share", "Read back", "float", 1.0, "%", 0.01, 0, 1, 1,
              tip="Two-way into a memory: the share of what is written that is read back."),
    FieldSpec("own_fwd", "Own traffic →", "float", 0.0, "kbit/s", 1e3, 0, 1e15, 4,
              tip="Traffic of the link's own, not from the data path: telemetry, housekeeping, status, configuration "
                  "sent from the provider to the dependent (a control line: SPI, UART, CAN, SpaceWire...). Counted "
                  "on the link while both ends are On.", units=BIT_RATE_UNITS),
    FieldSpec("own_back", "Own traffic ←", "float", 0.0, "kbit/s", 1e3, 0, 1e15, 4,
              tip="Own traffic the other way, from the dependent back to the provider: telecommands, replies, "
                  "register reads.", units=BIT_RATE_UNITS),
    FieldSpec("own_join", "Own traffic → is kept", "bool", False,
              tip="The own traffic → joins the data at the dependent (e.g. housekeeping stored and downlinked with "
                  "the science data); otherwise it ends there (commands, configuration)."),
    FieldSpec("duplex", "Duplex", "choice", "as the standard", choices=("as the standard", "full", "half"),
              tip="full: each direction has the whole capacity (UART, SPI, SpaceWire, Ethernet). half: both "
                  "directions share it (CAN, I2C, RS-485, MIL-STD-1553)."),
    FieldSpec("standby", "Redundant (standby)", "bool", False,
              tip="A redundant link (the B side of SpaceWire, Ethernet ...): it carries nothing until the main fails, "
                  "and is checked to carry alone what the active links between the same two blocks carry. Leave "
                  "it unticked for links working in parallel: active links between the same two blocks share the "
                  "data by capacity."),
    FieldSpec("bus", "Shared bus", "str", "",
              tip="Links with the same bus name share one capacity (several units on one CAN bus or 1553 bus, an "
                  "SPI bus with several chip selects): the bus is checked with all their traffic."),
    FieldSpec("payload", "Carries", "choice", "auto", choices=("auto", "processed", "raw", "none"),
              tip="processed: the provider's output (after compression). raw: what it receives, uncompressed "
                  "(e.g. pixels buffered in DDR). auto: raw into a memory, processed otherwise. none: no data from "
                  "the data path, only its own traffic (a control line)."),
    FieldSpec("share", "Share of the stream", "float", 1.0, "%", 0.01, 0, 1, 1,
              tip="Part of the provider's stream this link carries (e.g. 50 % each to two storage banks)."),
    FieldSpec("fill", "Share by capacity", "bool", False,
              tip="The links out of one block with this ticked split its data between them in proportion to what "
                  "each can take - an OBC sending playback to an X-band and a Ka-band transmitter, two storage "
                  "banks of different speeds - instead of a fixed share. A transmitter that is Off takes none."),
]

# what a processor's stages are, for files saved before stages existed (compression / overhead fields)
LEGACY_PROCESSOR = {"compression": 1.0, "proc_overhead": 0.0, "comp_rate": 0.0, "comp_ram": 0.0}

ALL_BLOCK_FIELDS = (DATA_FIELDS + PRODUCER_FIELDS + PROCESSOR_FIELDS + MEMORY_FIELDS + STORAGE_FIELDS
                    + DOWNLINK_FIELDS + CONFIG_FIELDS)


def link_defaults(standard: str = "SpaceWire") -> dict:
    rate, lanes, eff, _note = LINK_STANDARDS.get(standard, LINK_STANDARDS["Custom"])
    return {"standard": standard, "lane_rate": rate * 1e6, "lanes": lanes, "efficiency": eff,
            "payload": "auto", "share": 1.0}


def memory_defaults(standard: str) -> dict:
    mts, width, burst, eff, acc, gbit = MEMORY_STANDARDS.get(standard, MEMORY_STANDARDS["Custom"])
    return {"mem_standard": standard, "mem_mts": mts, "mem_width": width, "mem_burst": burst, "mem_eff": eff,
            "mem_access": acc, "mem_size": gbit * GBIT}


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------
@dataclass
class Stream:
    """A channel's data arriving somewhere, for sizing buffers and memory packing: bits per line (a frame
    camera's row, an ADC's set of samples), lines per frame (1 for line scan / samples), bits per pixel or
    sample, and its rate in bit/s."""
    name: str
    line_bits: float
    pixel_bits: int
    frame_lines: float = 1.0
    rate: float = 0.0


@dataclass
class BufferRow:
    name: str
    place: str
    bits: float  # as sized
    blocks: int  # RAM blocks used (0 without a block size)
    basis: str = ""  # how it is sized, e.g. "72 lines x 789120 bit (PAN)"
    copies: int = 1
    allocated: float = 0.0  # bits taken in RAM blocks (= bits without a block size)


@dataclass
class DataBlock:
    block_id: str
    name: str
    role: str
    state: str
    rate_in: float = 0.0  # bit/s
    rate_out: float = 0.0  # bit/s (processed)
    raw_out: float = 0.0  # bit/s, before compression
    mission_avg_in: float = 0.0  # bit/s averaged over the mission profile
    mission_avg_out: float = 0.0
    produced: list[dict] = field(default_factory=list)  # producer: [{name, rate, line_rate}]
    line_rate: float | None = None
    # processor
    buffers: list[BufferRow] = field(default_factory=list)
    ram_int_need: float = 0.0  # bits (rounded to blocks)
    ram_int: float = 0.0
    ram_blocks_need: int = 0
    ram_blocks: int = 0
    ram_ext_need: float = 0.0
    comp_cores: int = 0  # cores over all stages
    stages: list[dict] = field(default_factory=list)  # [{id, name, kind, factor, rate_in, rate_out, cores, ...}]
    routes: list[dict] = field(default_factory=list)  # processor: internal routes [{from, to, share, rate}]
    mem_read: float = 0.0  # memory: bit/s read back along its outgoing links
    # memory as a buffer: read back no faster than what follows takes, it fills during a run
    drain: float | None = None  # bit/s it can be read back at (None = as fast as written), typical / end of life
    drain_eol: float | None = None
    fill_rate: float = 0.0  # bit/s it fills at now (in - read back)
    fill_rate_eol: float = 0.0
    mem_free: float = 0.0  # bytes left for that after the fixed external buffers
    run_fill: float = 0.0  # bytes it holds at the end of the longest run
    run_fill_eol: float = 0.0
    overflow_s: float | None = None  # seconds of input until it is full (None: it never fills)
    overflow_eol_s: float | None = None
    empty_s: float | None = None  # seconds to read it empty after the run
    controllers: list[dict] = field(default_factory=list)  # [{what, to, count, detail}]
    resources: list[dict] = field(default_factory=list)  # processor: [{what: LUTs / Flip-flops / DSP, need, avail,
    # util}] over its functions
    areas: list[dict] = field(default_factory=list)  # processor: [{name, functions, lut, ff, dsp, ram, rate_in,
    # rate_out, links}] - its functions by area of the design
    # configuration memory
    cfg_bits: float = 0.0  # bitstream of the FPGA(s) it configures, bits
    cfg_need: float = 0.0  # bits: images x bitstream
    cfg_size: float = 0.0
    cfg_time: float | None = None  # s to load one bitstream over its link
    cfg_for: list[dict] = field(default_factory=list)  # [{name, standard, bits, rate, time}]
    proc_capacity: float = 0.0  # bit/s the datapath handles (0 = not set)
    proc_util: float | None = None
    xcvr_need: int = 0
    xcvr_avail: int = 0
    io_need: int = 0
    io_avail: int = 0
    io_detail: list[dict] = field(default_factory=list)  # [{what, standard, pins, xcvr, note}]
    # memory
    mem_peak: float = 0.0  # B/s
    mem_usable: float = 0.0  # B/s after efficiency and packing
    mem_demand: float = 0.0  # B/s
    mem_packing: float = 1.0
    mem_need: float = 0.0  # bits of external buffers sent here
    mem_size: float = 0.0
    pixel_bits: int = 0  # memory: the pixel depth that packs worst (0 = no image data)
    # storage
    sto_write_typ: float = 0.0  # B/s per device
    sto_write_eol: float = 0.0
    devices: int = 1
    devices_typ: float = 0.0  # devices needed for the input rate
    devices_eol: float = 0.0
    capacity: float = 0.0  # bytes, all devices
    fill_s: float | None = None
    run_need: float = 0.0  # bytes for the longest run
    mission_bytes: float = 0.0
    mission_writes: float = 0.0  # full-capacity writes over the mission
    endurance: float = 0.0
    sto_read: float = 0.0  # B/s per device (0 = reads not counted)
    read_util: float | None = None  # share of the read speed taken by playback
    day_in: float = 0.0  # bytes per day written, over the mission profile
    day_out: float = 0.0  # bytes per day played back to downlinks
    # played back through processors / relays during contacts: [{downlink, name, rate bit/s, contact_s}]
    playback_via: list[dict] = field(default_factory=list)
    days_to_full: float | None = None  # at the mission-average backlog (None: it doesn't fill)
    # downlink
    dl_capacity: float = 0.0  # bit/s usable
    dl_live: float = 0.0  # bit/s arriving from blocks other than storage
    dl_playback: float = 0.0  # bit/s from storage
    dl_info_rate: float = 0.0  # bit/s before framing efficiency
    contact_s: float = 0.0  # ground contact seconds per day
    day_capacity: float = 0.0  # bytes a day it can send
    util: float | None = None  # worst utilisation of this block's resource (0..)
    util_eol: float | None = None
    severity: str = "ok"


@dataclass
class DataLink:
    link_id: str
    provider: str
    dependent: str
    src_name: str
    dst_name: str
    label: str
    standard: str
    rate: float  # bit/s
    capacity: float  # bit/s usable
    util: float | None
    payload: str
    mission_avg: float = 0.0
    back_rate: float = 0.0  # two-way: bit/s read back over it
    own_fwd: float = 0.0  # bit/s of its own traffic (control, housekeeping) →, included in rate
    own_back: float = 0.0  # bit/s of its own traffic ←
    half_duplex: bool = False  # both directions share the capacity
    bus: str = ""  # shared bus name: util is the whole bus's
    bus_rate: float = 0.0  # bit/s over all the links on the bus, both ways
    bus_links: int = 0
    standby: bool = False  # a redundant link: carries nothing until the main fails
    failover_load: float = 0.0  # bit/s it would carry alone (the active links' load)
    failover_util: float | None = None
    severity: str = "ok"


@dataclass
class DataIssue:
    severity: str
    block_id: str | None
    message: str


@dataclass
class DataResult:
    blocks: list[DataBlock]
    links: list[DataLink]
    issues: list[DataIssue]
    state: str | None  # system state the rates are for (None = Base)
    max_util: float
    run_s: float
    mission_h: float
    total_produced: float = 0.0  # bit/s now
    total_stored: float = 0.0  # bit/s into storage now
    mission_stored: float = 0.0  # bytes over the mission
    day_produced: float = 0.0  # bytes per day, mission average
    day_downlinked: float = 0.0
    # the data's life: each path from a producer to where it ends up, hop by hop [{block_id, name, role, rate,
    # note}] - rate is what arrives there (bit/s, active state)
    paths: list[list[dict]] = field(default_factory=list)

    @property
    def active(self) -> bool:
        """Whether the project moves any data (has a data link)."""
        return bool(self.links)


_DEFAULTS = {f.key: f.default for f in ALL_BLOCK_FIELDS + CHANNEL_FIELDS + BUFFER_FIELDS + LINK_FIELDS
             + STAGE_FIELDS if f.type in ("float", "int")}
_DEFAULTS.update(LEGACY_PROCESSOR)


def _f(d: dict, key: str, default: float | None = None) -> float:
    """A number from a params / channel / buffer / link dict; missing or bad = ``default``, else the field's."""
    if default is None:
        default = float(_DEFAULTS.get(key, 0.0))
    try:
        v = float(d.get(key, default))
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def ground_speed(alt_m: float) -> float:
    """Ground-track speed of a circular orbit at ``alt_m``, m/s."""
    return math.sqrt(G * R_EARTH**4 / (R_EARTH + alt_m) ** 3)


def line_rate_of(params: dict) -> float:
    if params.get("line_rate_mode") == "orbit":
        gsd = _f(params, "gsd")
        return ground_speed(_f(params, "orbit_alt")) / gsd if gsd > 0 else 0.0
    return _f(params, "line_rate")


def nand_write_speed(params: dict, tprog: float) -> float:
    """Sustained write speed of one NAND device, B/s: the page goes over the interface, then programs while the
    controller fills the other LUNs on that interface; a LUN takes its next page once it has programmed and the
    others have been loaded. Each interface works in parallel."""
    mts = _f(params, "nand_mts")
    width = _f(params, "nand_width")
    page = _f(params, "nand_page")
    luns = max(int(_f(params, "nand_luns")), 1)
    ifs = max(int(_f(params, "nand_ifs")), 1)
    bus = mts * 1e6 * width / 8  # B/s
    if bus <= 0 or page <= 0:
        return 0.0
    t_if = (page + _f(params, "nand_spare") + _f(params, "nand_cmd")) / bus
    cycle = t_if + max(tprog, (luns - 1) * t_if)  # one LUN: load its page, then program (or wait for the others)
    return page / (cycle / luns) * ifs


def storage_read_speed(params: dict) -> float:
    """Sustained read speed of one device, B/s (0 = not counted): entered, else NAND's interface rate."""
    r = _f(params, "sto_read")
    if r > 0:
        return r
    if params.get("sto_type", "NAND") == "NAND":
        return _f(params, "nand_mts") * 1e6 * _f(params, "nand_width") / 8 * max(int(_f(params, "nand_ifs")), 1)
    return 0.0


def storage_speeds(params: dict) -> tuple[float, float]:
    """(typical, end-of-life) write speed of one storage device, B/s."""
    if params.get("sto_type", "NAND") == "NAND" and _f(params, "nand_mts") > 0:
        return (nand_write_speed(params, _f(params, "nand_tprog")),
                nand_write_speed(params, _f(params, "nand_tprog_eol")))
    w = _f(params, "sto_write")
    return w, w


def _state_in(project: Project, bid: str, state: str | None) -> str:
    b = project.blocks[bid]
    if state and state in b.state_overrides:
        return str(b.state_overrides[state])
    return str(b.get("state", "on"))


def in_budget(project: Project, bid: str) -> bool:
    b = project.blocks.get(bid)
    return b is not None and b.get("data_budget", True) is not False


def _data_links(project: Project) -> list[dict]:
    """Data links between blocks that are in the data budget."""
    return [l for l in project.signal_links if l.get("data") and in_budget(project, l["provider"])
            and in_budget(project, l["dependent"])]


def _physical_links(project: Project) -> list[dict]:
    """Every data link, also those to blocks outside the budget: the pins and controllers are still there."""
    return [l for l in project.signal_links if l.get("data")]


def stages(params: dict) -> list[dict]:
    """A processor's functions: its ``data_stages`` (each with an ``id``; "s<n>" when it has none), or for older
    files the compression and overhead fields."""
    if isinstance(params.get("data_stages"), list):
        out = [dict(x) for x in params["data_stages"] if isinstance(x, dict)]
        for k, x in enumerate(out):
            x["id"] = str(x.get("id") or f"s{k + 1}")
        return out
    return [{**x, "id": f"s{k + 1}"} for k, x in enumerate(_legacy_stages(params))]


def _legacy_stages(params: dict) -> list[dict]:
    out = []
    comp = _f(params, "compression")
    if comp > 1 or _f(params, "comp_rate") > 0:
        out.append({"name": "Compression", "kind": "reduce", "ratio": max(comp, 1.0),
                    "core_rate": _f(params, "comp_rate"), "core_ram": _f(params, "comp_ram")})
    if _f(params, "proc_overhead") > 0:
        out.append({"name": "Packetisation", "kind": "add", "pct": _f(params, "proc_overhead")})
    return out


def routes(params: dict) -> list[dict] | None:
    """A processor's internal routes between its functions ({from, to, share}), or None: then they run in a
    chain in list order."""
    r = params.get("data_routes")
    if not isinstance(r, list):
        return None
    ids = {st["id"] for st in stages(params)}
    return [dict(x) for x in r if isinstance(x, dict) and x.get("from") in ids and x.get("to") in ids
            and x.get("from") != x.get("to")]


def stage_factor(st: dict) -> float:
    kind = st.get("kind", "reduce")
    if kind in ("pass", "control"):
        return 1.0
    if kind == "discard":
        return 1 - min(max(_f(st, "pct"), 0.0), 1.0)
    if kind == "add":
        return 1 + max(_f(st, "pct"), 0.0)
    return 1 / max(_f(st, "ratio"), 1.0)


def _payload(link: dict, project: Project, seen: frozenset = frozenset()) -> str:
    """What a link carries from its provider: "raw" (its input), "processed" (its output) or "stage:N" (after
    pipeline stage N); "auto" = raw into a memory, processed otherwise - or "none", a control line (see below)."""
    p = str(link.get("payload", "auto"))
    if p in ("raw", "processed", "none") or p.startswith("stage:"):
        return p
    dst = project.blocks.get(link["dependent"])
    src = project.blocks.get(link["provider"])
    # into something that makes data (an ADC, a sensor) or with a configuration memory, or from / to a control
    # function (an SPI, UART, CAN IP): a control line - its own traffic, not the data
    if (dst is not None and dst.get("data_role", "none") in ("producer", "config")) or (
            src is not None and src.get("data_role", "none") == "config") or (
            _fn_kind(src, link.get("src_fn")) == "control" or _fn_kind(dst, link.get("dst_fn")) == "control"):
        return "none"
    # on from a relay (a level shifter, a buffer) that only control lines reach: the control line goes on
    if src is not None and src.get("data_role", "none") == "none" and src.id not in seen:
        into = [l for l in project.signal_links if l.get("data") and l["dependent"] == src.id]
        if into and all(_payload(l, project, seen | {src.id}) == "none" for l in into):
            return "none"
    return "raw" if dst is not None and dst.get("data_role", "none") == "memory" else "processed"


def area_of(st: dict) -> str:
    """The area of the design a function belongs to (its own, or by its kind)."""
    return str(st.get("area") or "").strip() or DEFAULT_AREA.get(str(st.get("kind")), "Data path")


def _fn_kind(b, fn) -> str | None:
    """The kind of function ``fn`` inside processor ``b`` (None: no such function)."""
    if b is None or not fn or b.get("data_role", "none") != "processor":
        return None
    return next((str(x.get("kind", "reduce")) for x in stages(b.params) if x["id"] == fn), None)


def carries_data(link: dict, project: Project) -> bool:
    """Whether data from the data path flows on a link (not a control line with only its own traffic)."""
    return _payload(link, project) != "none"


def _dst_node(project: Project, link: dict) -> str:
    """The graph node a link arrives at: the block, or the function / input point of a processor it ends on."""
    bid = link["dependent"]
    b = project.blocks[bid]
    ids = {x["id"] for x in stages(b.params)} if b.get("data_role", "none") == "processor" else set()
    if not ids:
        return bid
    return node_id(bid, link["dst_fn"]) if link.get("dst_fn") in ids else node_id(bid, "in")


def channel(ch: dict, line_rate: float) -> dict:
    """One producer channel: its raw rate, rate with overhead (bit/s), what repeats at what rate, and the
    Stream it makes (None for fixed rate)."""
    kind = ch.get("type", "image")
    name = str(ch.get("name", ""))
    bits = _f(ch, "bits")
    ovh = 1 + max(_f(ch, "overhead"), 0.0)
    if kind == "fixed":
        raw = _f(ch, "rate")
        return {"name": name, "type": kind, "raw": raw, "rate": raw * ovh, "unit_bits": None, "repeat": None,
                "repeat_unit": "", "geometry": "constant", "stream": None, "line_rate": None, "pixel_rate": 0.0}
    if kind == "frame":
        px, rows = _f(ch, "pixels"), _f(ch, "rows")
        unit_bits, repeat, unit = px * rows * bits, _f(ch, "fps"), "frames/s"
        stream = Stream(name, px * bits, int(bits), rows, 0.0)
        geometry, pix, lr = f"{px:g} x {rows:g} px x {bits:g} bit", px * rows * repeat, rows * repeat
    elif kind == "samples":
        n = _f(ch, "adc_ch")
        unit_bits, repeat, unit = n * bits, _f(ch, "sps"), "samples/s"
        stream = Stream(name, unit_bits, int(bits), 1.0, 0.0)
        geometry, pix, lr = f"{n:g} ch x {bits:g} bit", 0.0, None
    else:
        px, rows = _f(ch, "pixels"), _f(ch, "rows")
        unit_bits, repeat, unit = px * rows * bits, line_rate / (_f(ch, "line_div") or 1.0), "lines/s"
        stream = Stream(name, unit_bits, int(bits), 1.0, 0.0)
        geometry, pix, lr = f"{px:g} px x {rows:g} rows x {bits:g} bit", px * rows * repeat, repeat
    raw = unit_bits * repeat
    stream.rate = raw * ovh
    return {"name": name, "type": kind, "raw": raw, "rate": raw * ovh, "unit_bits": unit_bits, "repeat": repeat,
            "repeat_unit": unit, "geometry": geometry, "stream": stream, "line_rate": lr, "pixel_rate": pix}


def downlink_info_rate(params: dict) -> float:
    """Information rate, bit/s: entered, or symbol rate x bits per symbol x code rate."""
    if params.get("dl_mode") == "modcod":
        return _f(params, "dl_symrate") * MODULATIONS.get(str(params.get("dl_mod", "QPSK")), 2) * _f(params, "dl_code")
    return _f(params, "dl_rate")


def downlink_capacity(params: dict) -> float:
    return downlink_info_rate(params) * min(max(_f(params, "dl_eff"), 0.0), 1.0)


def contact_seconds_per_day(project: Project, bid: str) -> float:
    """Ground contact time a day: passes x usable minutes, or the mission profile's share in states where the
    downlink is On."""
    b = project.blocks[bid]
    if b.params.get("dl_contacts") == "passes":
        return min(_f(b.params, "dl_passes") * _f(b.params, "dl_pass_min") * 60, 86400.0)
    from .reliability import mission_profile
    profile = mission_profile(project) or [(project.settings.get("active_system_state") or None, 1.0)]
    return 86400 * sum(w for s, w in profile if _state_in(project, bid, s) == "on")


def _flow(project: Project, state: str | None):
    """Rates for one system state (see _pass): live data first, then what the downlinks pull from storage with
    the capacity left over - along any path: back through a processor's functions, over a link (Ethernet to an
    OBC), through relays, split over several downlinks. Each block's ``live_in`` is what reaches it without the
    playback."""
    res, link_rate, looped, graph = _pass(project, state, {})
    for r in res.values():
        r["live_in"] = r["in"]
    pulls = {lid: sum(v.values()) for lid, v in playback_pulls(project, state, graph, res, link_rate).items()}
    if not any(pulls.values()):
        return res, link_rate, looped, graph
    out = _pass(project, state, pulls)
    for bid, r in out[0].items():
        r["live_in"] = res[bid]["in"]
    return out


def _pull_key(e: dict) -> str | None:
    """The key a storage's playback along a graph edge goes by: its link, or "<link>~back" read back over a
    two-way link."""
    return e.get("link") or (f"{e['back']}~back" if "back" in e else None)


def _scale(d: dict[str, float], k: float) -> dict[str, float]:
    return {x: v * k for x, v in d.items()}


def playback_pulls(project: Project, state: str | None, graph: tuple[dict, list], res: dict | None = None,
                   link_rate: dict | None = None) -> dict[str, dict[str, float]]:
    """Storage link id -> {downlink id: bit/s} it plays back along that link to each downlink. With ``res`` /
    ``link_rate`` (the live data in ``state``): what the capacity they leave allows. Without (``state`` ignored):
    during a ground contact, every block on, the downlinks and links free - for the daily volume."""
    nodes, edges = graph
    contact = res is None
    outs: dict[str, list[dict]] = {}
    for e in edges:
        outs.setdefault(e["src"], []).append(e)
    links = {l["id"]: l for l in _data_links(project)}

    def on(bid: str) -> bool:
        return contact or _state_in(project, bid, state) == "on"

    def link_spare(lid: str) -> float:
        l = links[lid]
        cap = _link_capacity(l)
        if cap <= 0:
            return math.inf  # a memory / NAND bus: checked on its block
        used = max(_f(l, "own_fwd"), 0.0) if contact else link_rate.get(lid, 0.0)
        return max(cap - used, 0.0)

    def pull(n: str, seen: frozenset) -> dict[str, float]:
        return pull_capped(n, seen)[0]

    def pull_capped(n: str, seen: frozenset) -> tuple[dict[str, float], dict[str, float]]:
        """What node ``n`` can take in to send on to downlinks: {downlink id: bit/s}, and each downlink's own
        spare capacity in the same terms - two ways to one transmitter (two Ethernet ports, two PHYs) together
        get no more than it can send."""
        if n in seen:
            return {}, {}
        node = nodes[n]
        bid = node["block"]
        b = project.blocks[bid]
        role = b.get("data_role", "none")
        if not on(bid):
            return {}, {}
        if not node["fn"]:
            if role == "downlink":
                cap = downlink_capacity(b.params)
                v = cap if contact else max(cap - res[bid]["in"], 0.0)
                return ({bid: v}, {bid: v}) if v > 0 else ({}, {})
            if role in ("storage", "memory", "producer"):
                return {}, {}
        got: dict[str, float] = {}
        caps: dict[str, float] = {}
        # edges to the same place (parallel links) are one way there, with their capacities added
        ways: dict[str, list[dict]] = {}
        for e in outs.get(n, []):
            if "back" not in e and not e.get("standby"):
                ways.setdefault(e["dst"], []).append(e)
        for dst, es in ways.items():
            sub, sub_caps = pull_capped(dst, seen | {n})
            tot = sum(sub.values())
            if tot <= 0:
                continue
            if all("link" in e for e in es):
                spare = sum(link_spare(e["link"]) for e in es)
                if tot > spare:
                    sub = _scale(sub, spare / tot)
            for k, v in sub.items():
                caps[k] = min(caps.get(k, math.inf), sub_caps.get(k, math.inf))
                got[k] = min(got.get(k, 0.0) + v, caps[k])
        st = node.get("stage")
        if st:
            f = 1.0 if node.get("readback") else stage_factor(st)  # reading back changes nothing
            if f > 0:
                got, caps = _scale(got, 1 / f), _scale(caps, 1 / f)
            if int(_f(st, "count")) and _f(st, "core_rate") > 0:  # the instances fitted, less what they do now
                fn = nodes[node["readback"]]["fn"] if node.get("readback") else node["fn"]
                sr = {} if contact else res[bid]["stages"].get(fn, {})
                live = sr.get("in", 0.0) + sr.get("read", 0.0)
                lim = max(int(_f(st, "count")) * _f(st, "core_rate") * 8 - live, 0.0)
                tot = sum(got.values())
                if tot > lim:
                    got = _scale(got, lim / tot)
        return got, caps

    out: dict[str, dict[str, float]] = {}
    for bid, b in project.blocks.items():
        if b.get("data_role", "none") != "storage" or not on(bid) or not in_budget(project, bid):
            continue
        per: dict[str, dict[str, float]] = {}
        for e in outs.get(bid, []):
            key = _pull_key(e)
            if not key:
                continue
            sub = pull(e["dst"], frozenset({bid}))
            tot = sum(sub.values())
            spare = link_spare(e["link"]) if "link" in e else (_link_capacity(links[e["back"]]) or math.inf)
            if tot > spare:
                sub = _scale(sub, spare / tot)
            per[key] = _scale(sub, e["share"])
        # no faster than the devices read
        read = storage_read_speed(b.params) * max(int(_f(b.params, "quantity", 1)), 1) * 8
        tot = sum(sum(v.values()) for v in per.values())
        if read > 0 and tot > read:
            per = {k: _scale(v, read / tot) for k, v in per.items()}
        out.update(per)
    return out


def _share(link: dict) -> float:
    return min(max(_f(link, "share"), 0.0), 1.0)


def node_id(bid: str, fn: str | None = None) -> str:
    return f"{bid}::{fn}" if fn else bid


def _graph(project: Project) -> tuple[dict[str, dict], list[dict]]:
    """The data-flow graph: nodes are blocks, and inside a processor with functions its input point ("in") and
    each function; edges are the data links (ending on a function when the link names one) and the processor's
    internal routes. Node: {block, fn (None / "in" / stage id), name}. Edge: {src, dst, link | route, share}."""
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    funcs: dict[str, list[dict]] = {}
    for bid, b in project.blocks.items():
        st = stages(b.params) if b.get("data_role", "none") == "processor" else []
        if not st:
            nodes[bid] = {"block": bid, "fn": None, "name": b.name}
            continue
        funcs[bid] = st
        nodes[node_id(bid, "in")] = {"block": bid, "fn": "in", "name": f"{b.name} in"}
        for x in st:
            nodes[node_id(bid, x["id"])] = {"block": bid, "fn": x["id"], "name": str(x.get("name", "")) or x["id"],
                                            "stage": x}
    links = [l for l in _data_links(project) if carries_data(l, project)]  # control lines aren't in the graph
    targeted = {(l["dependent"], l.get("dst_fn")) for l in links}
    for bid, st in funcs.items():
        ids = [x["id"] for x in st]
        r = routes(project.blocks[bid].params)
        if r is None:  # a chain in list order, fed from the input point
            chain = ["in", *[x["id"] for x in st if x.get("kind") != "control"]]
            for u, v in zip(chain, chain[1:]):
                edges.append({"src": node_id(bid, u), "dst": node_id(bid, v), "route": f"{bid}:{u}>{v}", "share": 1.0})
            continue
        for x in r:
            edges.append({"src": node_id(bid, x["from"]), "dst": node_id(bid, x["to"]),
                          "route": f"{bid}:{x['from']}>{x['to']}", "share": _share(x)})
        # data arriving without a function named goes to the first function nothing else feeds (or the first
        # one); the other unconnected functions get nothing until they are wired up
        fed = {x["to"] for x in r} | {fn for (blk, fn) in targeted if blk == bid}
        data_fns = [x["id"] for x in st if x.get("kind") != "control"]
        entries = [i for i in data_fns if i not in fed][:1] or data_fns[:1]
        for i in entries:
            edges.append({"src": node_id(bid, "in"), "dst": node_id(bid, i), "route": f"{bid}:in>{i}", "share": 1.0})

    def src_of(l: dict) -> str:
        bid = l["provider"]
        if bid not in funcs:
            return bid
        ids = [x["id"] for x in funcs[bid]]
        if l.get("src_fn") in ids:
            return node_id(bid, l["src_fn"])
        pay = _payload(l, project)
        if pay == "raw":
            return node_id(bid, "in")
        if pay.startswith("stage:") and pay.split(":")[1].isdigit():
            k = int(pay.split(":")[1])
            return node_id(bid, "in") if k <= 0 else node_id(bid, ids[min(k, len(ids)) - 1])
        r = routes(project.blocks[bid].params)
        dids = [x["id"] for x in funcs[bid] if x.get("kind") != "control"] or ids
        if r:  # processed: the last data function the routes leave (else the last in the list)
            exits = [i for i in dids if i not in {x["from"] for x in r}]
            return node_id(bid, exits[-1] if exits else dids[-1])
        return node_id(bid, dids[-1])

    def dst_of(l: dict) -> str:
        return _dst_node(project, l)

    for l in links:
        edges.append({"src": src_of(l), "dst": dst_of(l), "link": l["id"], "share": _share(l),
                      **({"standby": True} if l.get("standby") else {})})
    # a two-way link into a memory or a storage: the end that writes is split in two - it writes, and what it
    # passes on is what it reads back (from a memory as it is written; from a storage as it is played back), so
    # the data goes through the memory / storage. One controller writes and reads.
    for l in links:
        drole = project.blocks[l["dependent"]].get("data_role", "none")
        if not l.get("read_back") or drole not in ("memory", "storage"):
            continue
        w = src_of(l)
        rb = f"{w}~rb"
        if rb not in nodes:
            nodes[rb] = {**nodes[w], "fn": f"{nodes[w]['fn'] or ''}~rb", "name": f"{nodes[w]['name']} (read back)",
                         "readback": w, "from_storage": drole == "storage"}
            for e in edges:
                to_buf = "link" in e and project.blocks[nodes[e["dst"]]["block"]].get("data_role", "none") in (
                    "memory", "storage")
                if e["src"] == w and not to_buf:
                    e["src"] = rb  # its routes and links onward leave from the read-back side
        share = 1.0 if drole == "storage" else min(max(_f(l, "back_share"), 0.0), 1.0)
        edges.append({"src": dst_of(l), "dst": rb, "back": l["id"], "share": share})
    return nodes, edges


def _limit_in(project: Project, nodes: dict, outs: dict, n: str, eol: bool, seen: frozenset) -> float:
    """The most data (bit/s) node ``n`` can take in and get rid of, through what follows it: a storage's write
    speed, a downlink, a link's capacity, scaled back through the functions on the way. inf when nothing limits it
    (no way out, or another memory, which buffers in turn)."""
    if n in seen:
        return math.inf
    node = nodes[n]
    b = project.blocks[node["block"]]
    role = b.get("data_role", "none")
    if not node["fn"]:
        if role == "storage":
            typ, end = storage_speeds(b.params)
            return max(int(_f(b.params, "quantity", 1)), 1) * (end if eol else typ) * 8
        if role == "downlink":
            return downlink_capacity(b.params)
        if role == "memory":
            return math.inf
    factor = stage_factor(node["stage"]) if node.get("stage") and not node.get("readback") else 1.0
    out = math.inf
    for e in outs.get(n, []):
        if "back" in e or e.get("standby"):
            continue
        share = e["share"] or 1e-12
        lim = _limit_in(project, nodes, outs, e["dst"], eol, seen | {n}) / share
        if "link" in e:
            l = next((x for x in project.signal_links if x["id"] == e["link"]), None)
            cap = max(_link_capacity(l) - max(_f(l, "own_fwd"), 0.0), 1.0) if l and _link_capacity(l) > 0 else 0.0
            if cap > 0:  # what its own traffic leaves
                lim = min(lim, cap / share)
        out = min(out, lim)
    lim = out / factor if factor > 0 else math.inf
    st = node.get("stage") if not node.get("readback") else None
    if st and int(_f(st, "count")) and _f(st, "core_rate") > 0:  # the instances fitted take no more than this
        lim = min(lim, int(_f(st, "count")) * _f(st, "core_rate") * 8)
    return lim


def memory_drain(project: Project, graph: tuple[dict, list], mid: str, eol: bool = False) -> float:
    """How fast memory ``mid`` is read back (bit/s, inf = as fast as written), per its read-back setting."""
    p = project.blocks[mid].params
    mode = p.get("mem_drain_mode", "what follows")
    if mode == "it is written":
        return math.inf
    if mode == "a set rate":
        return _f(p, "mem_drain") * 8 or math.inf
    nodes, edges = graph
    outs: dict[str, list[dict]] = {}
    for e in edges:
        outs.setdefault(e["src"], []).append(e)
    lim = math.inf
    for e in outs.get(mid, []):
        share = e["share"] or 1e-12
        lim = min(lim, _limit_in(project, nodes, outs, e["dst"], eol, frozenset({mid})) / share)
    return lim


def _pass(project: Project, state: str | None, pulls: dict[str, float]):
    """Rates for one system state, over the data-flow graph (see _graph). Returns block id -> {in, raw, out,
    read, streams_in, produced, line_rate, taps, stages: {fn: {in, out}}}, link id -> rate, the blocks in a loop,
    and the graph with each edge's rate. ``pulls``: link id -> rate a storage plays back along it."""
    nodes, edges = _graph(project)
    drain = {bid: memory_drain(project, (nodes, edges), bid) for bid, b in project.blocks.items()
             if b.get("data_role", "none") == "memory"}
    ins: dict[str, list[dict]] = {}
    outs: dict[str, list[dict]] = {}
    for e in edges:
        outs.setdefault(e["src"], []).append(e)
        ins.setdefault(e["dst"], []).append(e)
    # Kahn's order over the graph; nodes in a loop are taken last, with what has arrived by then
    pending = {n: len(ins.get(n, [])) for n in nodes}
    order = [n for n, k in pending.items() if k == 0]
    i = 0
    while i < len(order):
        for e in outs.get(order[i], []):
            pending[e["dst"]] -= 1
            if pending[e["dst"]] == 0:
                order.append(e["dst"])
        i += 1
    looped_nodes = [n for n in nodes if n not in order]
    order += looped_nodes
    looped = list(dict.fromkeys(nodes[n]["block"] for n in looped_nodes))

    rate_in: dict[str, float] = {}
    streams_in: dict[str, list[Stream]] = {}
    link_rate: dict[str, float] = {}
    links_by_id = {l["id"]: l for l in _data_links(project)}
    # control lines: only their own traffic, which may join the data where they arrive
    for l in links_by_id.values():
        if carries_data(l, project):
            continue
        own, back = own_traffic(project, l, state)
        link_rate[l["id"]] = own
        if back:
            link_rate[f"{l['id']}~own"] = back
        if own and l.get("own_join"):
            rate_in[_dst_node(project, l)] = rate_in.get(_dst_node(project, l), 0.0) + own
    node_out: dict[str, float] = {}
    res: dict[str, dict] = {bid: {"in": 0.0, "raw": 0.0, "out": 0.0, "read": 0.0, "streams_in": [], "produced": [],
                                  "line_rate": None, "taps": [0.0], "stages": {}} for bid in project.blocks}
    for n in order:
        node = nodes[n]
        bid = node["block"]
        b = project.blocks[bid]
        on = _state_in(project, bid, state) == "on" and in_budget(project, bid)
        role = b.get("data_role", "none")
        rin = rate_in.get(n, 0.0) if on else 0.0
        s_in = streams_in.get(n, [])
        s_out = list(s_in)
        r = res[bid]
        if node.get("readback"):  # what a function / block reads back from a memory, passed on
            out = rin
            base = nodes[node["readback"]]
            if base["fn"] and base["fn"] in r["stages"]:
                r["stages"][base["fn"]]["out"] = rin  # it passes on what it reads back
                if node.get("from_storage"):  # playback: reading is work for its instances too
                    r["stages"][base["fn"]]["read"] = r["stages"][base["fn"]].get("read", 0.0) + rin
        elif node["fn"] == "in":  # a processor's input point: everything arriving from outside
            r["in"] += rin
            r["streams_in"] = r["streams_in"] + s_in
            out = rin
        elif node["fn"]:  # a function inside a processor
            out = rin * stage_factor(node["stage"])
            r["stages"][node["fn"]] = {"in": rin, "out": out}
            r["streams_in"] = r["streams_in"] + [x for x in s_in if x not in r["streams_in"]]
        else:
            produced, own, lr = [], 0.0, None
            if role == "producer":
                lr = line_rate_of(b.params)
                for ch in b.get("data_channels", None) or []:
                    c = channel(ch, lr)
                    if c["stream"] is not None:
                        s_out.append(c["stream"])
                    rr = c["rate"] if on else 0.0
                    produced.append({"name": c["name"], "rate": rr,
                                     "line_rate": c["line_rate"] if c["type"] == "image" else None})
                    own += rr
            raw = rin + own
            if role == "storage":
                out = raw = sum(pulls.get(_pull_key(e), 0.0) for e in outs.get(n, []) if _pull_key(e))
            elif role == "memory":
                # read back along its outgoing links, if it has any - no faster than what follows can take
                out = min(rin, drain.get(bid, math.inf)) if outs.get(n) else 0.0
                raw = 0.0
            elif role == "downlink":
                out = raw = 0.0
            else:
                out = raw
            r.update({"in": rin, "raw": raw if on else 0.0, "out": out if on else 0.0, "streams_in": s_in,
                      "produced": produced, "line_rate": lr if any(c["line_rate"] for c in produced) else None,
                      "taps": [raw if on else 0.0]})
        out = out if on else 0.0
        node_out[n] = out
        # links sharing by capacity: in proportion to what each can take now
        fill = {}
        for e in outs.get(n, []):
            if "link" in e and links_by_id[e["link"]].get("fill"):
                dst = nodes[e["dst"]]["block"]
                cap = _link_capacity(links_by_id[e["link"]]) or math.inf
                fill[id(e)] = (0.0 if _state_in(project, dst, state) != "on" else
                               min(_limit_in(project, nodes, outs, e["dst"], False, frozenset({n})), cap))
        fill_total = sum(fill.values())
        # several active links to the same block (main + second SpaceWire, two Ethernet ports): they share the
        # data by capacity rather than each carrying a copy
        para: dict[str, list[dict]] = {}
        for e in outs.get(n, []):
            if "link" in e and not e.get("standby") and id(e) not in fill:
                para.setdefault(nodes[e["dst"]]["block"], []).append(e)
        split: dict[int, float] = {}
        # a function told to split its output between where it goes (two NAND controllers, two ports)
        mode = str((node.get("stage") or {}).get("split", "copy to each"))
        if mode != "copy to each":
            ways = [e for e in outs.get(n, []) if "back" not in e and not e.get("standby")]
            if len(ways) > 1:
                def room(e: dict) -> float:
                    lim = _limit_in(project, nodes, outs, e["dst"], False, frozenset({n}))
                    cap = _link_capacity(links_by_id[e["link"]]) if "link" in e else 0.0
                    return min(lim, cap) if cap > 0 else lim
                w = [1.0] * len(ways) if mode == "split evenly" else [room(e) for e in ways]
                if any(math.isinf(x) for x in w) or not sum(w):
                    w = [1.0] * len(ways)
                for e, x in zip(ways, w):
                    split[id(e)] = x / sum(w)
                    fill.pop(id(e), None)
                para = {}
        for grp in para.values():
            if len(grp) < 2:
                continue
            caps = [_link_capacity(links_by_id[e["link"]]) for e in grp]
            caps = caps if all(c > 0 for c in caps) else [1.0] * len(grp)
            share = max(e["share"] for e in grp)
            for e, c in zip(grp, caps):
                split[id(e)] = share * c / sum(caps)
        for e in outs.get(n, []):
            if e.get("standby"):
                er = 0.0
            elif role == "storage" and _pull_key(e) and not node["fn"]:
                er = pulls.get(_pull_key(e), 0.0)
            elif id(e) in split:
                er = out * split[id(e)]
            elif id(e) in fill:
                er = out * (fill[id(e)] / fill_total if fill_total > 0 and not math.isinf(fill_total)
                            else 1 / len(fill))
            else:
                er = out * e["share"]
            e["rate"] = er
            if "link" in e:
                l = links_by_id[e["link"]]
                own, back = own_traffic(project, l, state)
                link_rate[e["link"]] = er + own
                if back:
                    link_rate[f"{e['link']}~own"] = back
                if own and l.get("own_join"):
                    er += own  # it joins the data at the far end
            if ("link" in e or "back" in e) and role == "memory" and not node["fn"]:
                r["read"] += er
            if "back" in e:
                link_rate[f"{e['back']}~back"] = er
            rate_in[e["dst"]] = rate_in.get(e["dst"], 0.0) + er
            streams_in.setdefault(e["dst"], []).extend(s_out)
    # a processor with functions: what goes through it, and the data after each function (in list order)
    # in / out of a processor: what crosses into and out of it, not its own memory's round trip
    links_in: dict[str, float] = {}
    links_out: dict[str, list[float]] = {}
    for l in _data_links(project):
        own = own_traffic(project, l, state)[0]
        rr_ = link_rate.get(l["id"], 0.0) - own  # the data path's part; own traffic counts in only when kept
        if project.blocks[l["provider"]].get("data_role", "none") != "memory":
            links_in[l["dependent"]] = links_in.get(l["dependent"], 0.0) + rr_ + (own if l.get("own_join") else 0.0)
        if project.blocks[l["dependent"]].get("data_role", "none") != "memory" and carries_data(l, project):
            links_out.setdefault(l["provider"], []).append(rr_)
    for bid, r in res.items():
        b = project.blocks[bid]
        if b.get("data_role", "none") != "processor":
            continue
        st = stages(b.params)
        if not st:
            r["raw"] = r["raw"] or r["in"]
            continue
        r["in"] = links_in.get(bid, 0.0)
        r["raw"] = node_out.get(node_id(bid, "in"), 0.0)
        r["taps"] = [r["raw"]] + [node_out.get(node_id(bid, x["id"]), 0.0) for x in st]
        rr = routes(b.params)
        if bid in links_out:
            r["out"] = sum(links_out[bid])
        elif rr:
            exits = [x["id"] for x in st if x["id"] not in {y["from"] for y in rr}]
            r["out"] = sum(node_out.get(node_id(bid, i), 0.0) for i in exits)
        else:
            r["out"] = r["taps"][-1]
    return res, link_rate, looped, (nodes, edges)


BLOCK_CHECKED = "Memory / NAND bus"
# standards whose two directions share the line (a bus, or one pair turned around)
HALF_DUPLEX = {"CAN 2.0", "CAN FD", "I2C", "MIL-STD-1553B", "Parallel bus"}
ETH_FRAME_OVERHEAD = 38  # bytes on the wire per frame: preamble + SFD 8, header 14, FCS 4, inter-frame gap 12
ETH_PROTO_HEADERS = {"UDP/IPv4": 28, "TCP/IPv4": 40, "raw Ethernet": 0}


def is_ethernet(link: dict) -> bool:
    return str(link.get("standard", "")).startswith("Ethernet")


def ethernet_efficiency(link: dict) -> float:
    """Payload share of an Ethernet link's MAC rate: (MTU - protocol headers) / (MTU + 38 bytes per frame)."""
    mtu = max(_f(link, "eth_mtu"), 64.0)
    hdr = ETH_PROTO_HEADERS.get(str(link.get("eth_proto", "UDP/IPv4")), 28)
    return max(mtu - hdr, 0.0) / (mtu + ETH_FRAME_OVERHEAD)


def half_duplex(link: dict) -> bool:
    d = str(link.get("duplex", "as the standard"))
    return d == "half" if d in ("full", "half") else str(link.get("standard", "")) in HALF_DUPLEX


def own_traffic(project: Project, link: dict, state: str | None) -> tuple[float, float]:
    """(→, ←) bit/s of a link's own traffic in a system state: while both its ends are On."""
    if link.get("standby"):
        return 0.0, 0.0  # a redundant link carries nothing until the main fails
    on = all(_state_in(project, link[k], state) == "on" for k in ("provider", "dependent"))
    return (max(_f(link, "own_fwd"), 0.0), max(_f(link, "own_back"), 0.0)) if on else (0.0, 0.0)


def _link_capacity(link: dict) -> float:
    d = link_defaults(str(link.get("standard", "Custom")))
    if link.get("standard") == BLOCK_CHECKED:
        return 0.0
    lane = _f(link, "lane_rate", d["lane_rate"])
    if lane <= 0:
        lane = d["lane_rate"]
    eff = ethernet_efficiency(link) if is_ethernet(link) else _f(link, "efficiency", d["efficiency"])
    return lane * max(int(_f(link, "lanes", d["lanes"])), 1) * min(max(eff, 0.0), 1.0)


def link_pins(link: dict, other) -> tuple[int, int, str]:
    """(I/O pins, transceivers, how) a data link uses at a processor; ``other`` is the block at its far end."""
    std = str(link.get("standard", "Custom"))
    lanes = max(int(_f(link, "lanes", 1)), 1)
    if std == BLOCK_CHECKED:
        role, q = other.get("data_role", "none"), other.params
        if role == "memory":
            w = max(int(_f(q, "mem_width")), 1)
            dqs = math.ceil(w / 8)
            return w + 3 * dqs + DDR_CMD_PINS, 0, (f"{w} DQ + {dqs} x (DQS pair + DM) + {DDR_CMD_PINS} "
                                                   "address/command/clock")
        if role == "storage":
            n = max(int(_f(q, "quantity", 1)), 1)
            kind = q.get("sto_type", "NAND")
            if kind == "NAND":
                ifs = max(int(_f(q, "nand_ifs")), 1)
                return (NAND_PINS_PER_INTERFACE * ifs * n, 0,
                        f"{NAND_PINS_PER_INTERFACE} per interface x {ifs} interfaces x {n} devices")
            if kind == "eMMC":
                return EMMC_PINS * n, 0, f"{EMMC_PINS} per device x {n}"
            if kind == "SSD":
                return 0, 4 * n, f"PCIe x4 per device x {n}"
        return 0, 0, "set the far end's data role"
    if other.get("data_role", "none") == "config":
        return 0, 0, "the FPGA's dedicated configuration pins (not user I/O)"
    per_lane, fixed, xcvr, note = LINK_PINS.get(std, LINK_PINS["Custom"])
    if std == "SPI":
        return fixed + (2 if lanes == 1 else lanes), 0, note
    return per_lane * lanes + fixed, xcvr * lanes, note


def _buffer_bits(buf: dict, streams: list[Stream]) -> tuple[float, str]:
    """(bits of one copy, how it is sized)."""
    unit = buf.get("unit", "lines")
    size = _f(buf, "size")
    if unit == "kbit":
        return size * KBIT, f"{size:g} kbit"
    if unit == "Mbit":
        return size * MBIT, f"{size:g} Mbit"
    ch = str(buf.get("channel", "")).strip().casefold()
    seen, line, frame, rate = set(), 0.0, 0.0, 0.0
    for s in streams:
        if (not ch or s.name.casefold() == ch) and s.name not in seen:
            seen.add(s.name)
            line += s.line_bits
            frame += s.line_bits * s.frame_lines
            rate += s.rate
    names = "+".join(sorted(seen)) or "no matching data in"
    if unit == "frames":
        return size * frame, f"{size:g} frames x {frame:,.0f} bit/frame ({names})"
    if unit == "ms":
        return size / 1000 * rate, f"{size:g} ms x {rate / 1e6:,.4g} Mbit/s ({names})"
    return size * line, f"{size:g} lines x {line:,.0f} bit/line ({names})"


END_NOTE = {"memory": "buffered", "storage": "stored", "downlink": "downlinked"}


def _paths(project: Project, res: dict, graph: tuple[dict, list], limit: int = 64) -> list[list[dict]]:
    """Each way data goes from a producer to where it ends up, through the functions inside the processors:
    buffered in a memory and read back, stored and played back to a downlink, or sent."""
    nodes, edges = graph
    outs: dict[str, list[dict]] = {}
    for e in edges:
        outs.setdefault(e["src"], []).append(e)
    links = {l["id"]: l for l in project.signal_links}
    paths: list[list[dict]] = []

    def hop(n: str, rate: float, e: dict | None) -> dict:
        node = nodes[n]
        b = project.blocks[node["block"]]
        role = b.get("data_role", "none")
        if node["fn"] and node["fn"] != "in":
            st = node["stage"]
            kind = st.get("kind", "reduce")
            note = {"pass": "", "discard": f"drops {_f(st, 'pct') * 100:.3g} %", "reduce": f"÷{_f(st, 'ratio'):.3g}",
                    "add": f"adds {_f(st, 'pct') * 100:.3g} %"}.get(kind, "")
            name, role = f"{b.name} · {node['name']}", "function"
        else:
            name = b.name
            note = END_NOTE.get(role, "")
            if role == "memory" and outs.get(n):
                note = "buffered, read back"
            if role == "storage" and outs.get(n):
                note = "stored, played back"
        l = links.get(e.get("link", "")) if e else None
        return {"block_id": b.id, "name": name, "role": role, "rate": rate, "note": note,
                "via": str(l.get("standard", "")) if l else "", "label": str(l.get("label", "")) if l else ""}

    def walk(path: list[dict], n: str, seen: frozenset) -> None:
        if len(paths) >= limit:
            return
        nxt = [e for e in outs.get(n, []) if e["dst"] not in seen and not e.get("standby")]
        if not nxt or (project.blocks[nodes[n]["block"]].get("data_role", "none") == "downlink"):
            paths.append(path)
            return
        for d in dict.fromkeys(e["dst"] for e in nxt):
            es = [e for e in nxt if e["dst"] == d]  # parallel links: one step, their rates added
            # a processor's input point is only a junction: step through it
            junction = nodes[d]["fn"] == "in" or (nodes[d].get("readback") and not nodes[d].get("from_storage"))
            step = [] if junction else [hop(d, sum(e.get("rate", 0.0) for e in es), es[0])]
            walk(path + step, d, seen | {d})

    for n, node in nodes.items():
        b = project.blocks[node["block"]]
        if not node["fn"] and b.get("data_role", "none") == "producer" and in_budget(project, b.id) and outs.get(n):
            walk([hop(n, res[b.id]["out"], None)], n, frozenset({n}))
    # parallel links make the same path twice: once is enough
    seen_paths: set[tuple] = set()
    out = []
    for path in paths:
        key = tuple((h["block_id"], h["name"]) for h in path)
        if key not in seen_paths:
            seen_paths.add(key)
            out.append(path)
    return out


# how rates read in messages (settings "rate_unit"): "auto" = links and downlinks in bit/s, memory and storage in
# B/s; "bit" = all in bit/s (as networks quote them); "byte" = all in B/s (as storage and computers quote them)
RATE_UNIT_CHOICES = ("auto", "bit", "byte")
_RATE_UNIT: ContextVar[str] = ContextVar("rate_unit", default="auto")


def _rate(bps: float, native: str = "bit") -> str:
    """A rate given in bit/s the way people read it - 10.3 Gbit/s, 150 Mbit/s - or in bytes - 1.29 GB/s - as
    the rate_unit setting asks (``native`` is how it reads in "auto")."""
    mode = _RATE_UNIT.get()
    if (native if mode not in ("bit", "byte") else mode) == "byte":
        x, steps, base = bps / 8, (("TB/s", 1e12), ("GB/s", 1e9), ("MB/s", 1e6), ("kB/s", 1e3)), "B/s"
    else:
        x, steps, base = bps, (("Tbit/s", 1e12), ("Gbit/s", 1e9), ("Mbit/s", 1e6), ("kbit/s", 1e3)), "bit/s"
    for unit, f in steps:
        if abs(x) >= f:
            return f"{x / f:.3g} {unit}"
    return f"{x:.3g} {base}"


def _bps(x: float) -> str:
    """A link's rate (bit/s): 10.3 Gbit/s, 150 Mbit/s, 200 kbit/s (or in bytes, see _rate)."""
    return _rate(x)


def _Bps(x: float) -> str:
    """A memory's / storage's rate given in B/s: 200 MB/s (or in bits, see _rate)."""
    return _rate(x * 8, "byte")


def _of(x: float, cap: float, fmt=_bps) -> str:
    """"10.3 of 9.57 Gbit/s" (one unit when both read well in it), else both with their own."""
    a, b = fmt(x).split(" "), fmt(cap).split(" ")
    return f"{a[0]} of {fmt(cap)}" if a[1] == b[1] else f"{fmt(x)} of {fmt(cap)}"


def _wiring(project: Project, graph: tuple[dict, list]) -> list[DataIssue]:
    """Wiring that is probably not what was meant: a memory / storage nothing writes, a function nothing feeds,
    a route out of a control IP (it carries no data)."""
    nodes, edges = graph
    out: list[DataIssue] = []
    links = [l for l in _data_links(project) if carries_data(l, project)]
    for bid, b in project.blocks.items():
        role = b.get("data_role", "none")
        if role not in ("memory", "storage") or not in_budget(project, bid):
            continue
        writes = [l for l in links if l["dependent"] == bid]
        reads = [l for l in links if l["provider"] == bid]
        if reads and not writes:
            to = project.blocks[reads[0]["dependent"]]
            fn = next((str(x.get("name", "")) for x in stages(to.params) if x["id"] == reads[0].get("dst_fn")), "")
            out.append(DataIssue("warn", bid, f"Nothing is written to {b.name}: its only data link goes out of it "
                                 f"(to {to.name}{' · ' + fn if fn else ''}). To write it and play it back, draw the "
                                 "link from the controller to it and tick Two-way - or Reverse this one."))
    # fed: something routes or links into it - the input point counts only when something reaches it
    reached = {e["dst"] for e in edges}
    fed = {e["dst"] for e in edges if nodes[e["src"]]["fn"] != "in" or e["src"] in reached}
    for n, node in nodes.items():
        st = node.get("stage")
        if not st or node.get("readback") or st.get("kind") == "control" or n in fed:
            continue
        b = project.blocks[node["block"]]
        out.append(DataIssue("info", b.id, f"{b.name} · {node['name']} gets no data: nothing routes or links into "
                                           "it yet."))
    for bid, b in project.blocks.items():
        if b.get("data_role", "none") != "processor":
            continue
        st = {x["id"]: x for x in stages(b.params)}
        for r in routes(b.params) or []:
            if st[r["from"]].get("kind") == "control" and st[r["to"]].get("kind") != "control":
                out.append(DataIssue("info", bid, f"{b.name}: the route from {st[r['from']].get('name')} to "
                                                  f"{st[r['to']].get('name')} carries nothing - a control IP passes "
                                                  "no data, only its links' own traffic."))
    return out


def compute(project: Project) -> DataResult:
    token = _RATE_UNIT.set(str(project.settings.get("rate_unit") or "auto"))
    try:
        return _compute(project)
    finally:
        _RATE_UNIT.reset(token)


def _compute(project: Project) -> DataResult:
    st = project.settings
    max_util = min(max(_f(st, "data_max_util", 0.8), 0.0), 1.0)
    run_s = max(_f(st, "data_run_s", 0.0), 0.0)
    mission_h = max(_f(st, "mission_h", 8760.0), 0.0)
    active = st.get("active_system_state") or None
    res, link_rate, looped, graph = _flow(project, active)

    from .reliability import mission_profile
    profile = mission_profile(project) or [(active, 1.0)]
    per_state = [(w, _flow(project, s)) for s, w in profile]

    def avg(get) -> float:
        return sum(w * get(f) for w, f in per_state)

    issues: list[DataIssue] = []
    if looped:
        issues.append(DataIssue("warn", looped[0], "Data links form a loop through "
                                + ", ".join(project.blocks[b].name for b in looped)
                                + ": a block in it counts only what reaches it from outside the loop."))
    links_out: dict[str, list[dict]] = {}  # data-carrying links leaving each block
    linked: set[str] = set()  # blocks with any data or control link
    for l in _data_links(project):
        linked.update((l["provider"], l["dependent"]))
        if carries_data(l, project):
            links_out.setdefault(l["provider"], []).append(l)

    def flag(row, util: float | None, what: str, bid: str | None, verb: str = "busy"):
        if util is None:
            return
        if util > 1.0 + 1e-9:
            row.severity = "error"
            issues.append(DataIssue("error", bid, f"{what} is over capacity: {util * 100:.0f} % {verb}."))
        elif max_util > 0 and util > max_util + 1e-9:
            if row.severity == "ok":
                row.severity = "warn"
            issues.append(DataIssue("warn", bid, f"{what} is {util * 100:.0f} % {verb}, above the "
                                    f"{max_util * 100:.0f} % margin."))

    blocks: list[DataBlock] = []
    ext_to_mem: dict[str, float] = {}
    contact = playback_pulls(project, None, graph)  # storage playback during a ground contact
    for bid, b in project.blocks.items():
        role = b.get("data_role", "none")
        r = res[bid]
        if not in_budget(project, bid) or (role == "none" and not r["in"] and bid not in linked):
            continue
        row = DataBlock(bid, b.name, role, _state_in(project, bid, active), rate_in=r["in"], rate_out=r["out"],
                        raw_out=r["raw"], produced=r["produced"], line_rate=r["line_rate"],
                        mission_avg_in=avg(lambda f, bid=bid: f[0][bid]["in"]),
                        mission_avg_out=avg(lambda f, bid=bid: f[0][bid]["out"]))
        p = b.params
        if role == "producer" and not (p.get("data_channels") or []):
            issues.append(DataIssue("warn", bid, f"{b.name}: a data producer with no channels makes no data."))
        if role == "processor":
            block = _f(p, "ram_block")
            bufs = [dict(x) for x in (p.get("data_buffers") or [])]
            # the pipeline, stage by stage: what goes in and out, and the cores (engines) each needs
            for k, st in enumerate(stages(p)):
                sr = r["stages"].get(st["id"], {"in": 0.0, "out": 0.0})
                rin_s, rout_s = sr["in"], sr["out"]
                read_s = sr.get("read", 0.0)  # played back from a storage through it
                rin_s += read_s
                if st.get("kind") == "control":
                    # an interface / housekeeping IP: what its links' own traffic brings in and sends out
                    rin_s = rout_s = 0.0
                    for l in _data_links(project):
                        fwd, back = own_traffic(project, l, active)
                        if l["provider"] == bid and l.get("src_fn") == st["id"]:
                            rout_s, rin_s = rout_s + fwd, rin_s + back
                        if l["dependent"] == bid and l.get("dst_fn") == st["id"]:
                            rin_s, rout_s = rin_s + fwd, rout_s + back
                core = _f(st, "core_rate")
                need = math.ceil(rin_s / 8 / core - 1e-9) if core > 0 and rin_s > 0 else 0
                fitted = int(_f(st, "count"))
                cores = fitted or need  # instances in the design: as fitted, or as many as needed
                name = str(st.get("name", "")) or f"Stage {k + 1}"
                util = rin_s / 8 / (fitted * core) if fitted and core > 0 else None
                inst = max(cores, 1)
                row.stages.append({"id": st["id"], "name": name, "kind": st.get("kind", "reduce"),
                                   "area": area_of(st), "lut": int(_f(st, "lut")) * inst,
                                   "ff": int(_f(st, "ff")) * inst, "dsp": int(_f(st, "dsp")) * inst,
                                   "factor": stage_factor(st), "pct": _f(st, "pct"), "ratio": _f(st, "ratio"),
                                   "rate_in": rin_s, "rate_out": rout_s, "rate_read": read_s, "core_rate": core,
                                   "cores": cores,
                                   "needed": need, "fitted": fitted, "util": util, "core_ram": _f(st, "core_ram"),
                                   "x": st.get("x"), "y": st.get("y")})
                if util is not None:
                    flag(row, util, f"{b.name} · {name} ({fitted} x {_Bps(core)} for "
                         f"{_Bps(rin_s / 8)})", bid)
                row.comp_cores += cores
                if cores and _f(st, "core_ram") > 0:
                    bufs.append({"name": f"{name} x{cores}", "unit": "kbit", "size": _f(st, "core_ram") / KBIT,
                                 "copies": cores, "place": "internal"})
            # the FPGA's logic, function by function, against what the part has
            for key, label in (("lut", "LUTs"), ("ff", "Flip-flops"), ("dsp", "DSP blocks")):
                need = sum(x[key] for x in row.stages)
                avail = int(_f(p, f"{key}_avail"))
                util = need / avail if avail else None
                if need or avail:
                    row.resources.append({"what": label, "need": need, "avail": avail, "util": util})
                if util is not None:
                    flag(row, util, f"{b.name} {label} ({need:,} of {avail:,})", bid, "used")
            # the design area by area: data path, housekeeping, OBC communication ... - what each holds, uses and
            # moves over its links
            fn_area = {x["id"]: x["area"] for x in row.stages}
            areas: dict[str, dict] = {}
            for x in row.stages:
                a = areas.setdefault(x["area"], {"name": x["area"], "functions": [], "lut": 0, "ff": 0, "dsp": 0,
                                                 "ram": 0.0, "rate_in": 0.0, "rate_out": 0.0, "links": 0})
                a["functions"].append(x["name"])
                for key in ("lut", "ff", "dsp"):
                    a[key] += x[key]
                a["ram"] += x["core_ram"] * x["cores"]
            first = next(iter(areas), None)
            for l in _data_links(project):
                fwd = link_rate.get(l["id"], 0.0)
                back = link_rate.get(f"{l['id']}~back", 0.0) + own_traffic(project, l, active)[1]
                for end, fn, rx, tx in ((l["dependent"], l.get("dst_fn"), fwd, back),
                                        (l["provider"], l.get("src_fn"), back, fwd)):
                    a = areas.get(fn_area.get(fn, "")) or (areas.get("Data path") or areas.get(first or ""))
                    if end == bid and a is not None:
                        a["rate_in"] += rx
                        a["rate_out"] += tx
                        a["links"] += 1
            row.areas = list(areas.values())
            rr = routes(p)
            row.routes = [{"from": x["from"], "to": x["to"], "share": _share(x),
                           "rate": next((e.get("rate", 0.0) for e in graph[1]
                                         if e.get("route") == f"{bid}:{x['from']}>{x['to']}"), 0.0)}
                          for x in (rr or [])]
            # buffers are sized by the data the block gets in any state (the RAM is fixed in the design), after its
            # discard stages - dropped data (dummy pixels, overscan) is never stored
            streams = r["streams_in"] or next((f[0][bid]["streams_in"] for _w, f in per_state
                                               if f[0][bid]["streams_in"]), [])
            keep = math.prod(stage_factor(st) for st in stages(p) if st.get("kind") == "discard")
            if keep != 1.0:
                streams = [Stream(x.name, x.line_bits * keep, x.pixel_bits, x.frame_lines, x.rate * keep)
                           for x in streams]
            for buf in bufs:
                copies = max(int(_f(buf, "copies")), 1)
                one, basis = _buffer_bits(buf, streams)
                nblk = math.ceil(one / block - 1e-9) * copies if block > 0 else 0
                bits = (nblk * block) if block > 0 else one * copies
                place = buf.get("place", "internal")
                row.buffers.append(BufferRow(str(buf.get("name", "")), place, one * copies, nblk, basis, copies,
                                             bits if place == "internal" else one * copies))
                if place == "external":
                    row.ram_ext_need += one * copies
                else:
                    row.ram_int_need += bits
                    row.ram_blocks_need += nblk
            row.ram_int = _f(p, "ram_int")
            row.ram_blocks = int(row.ram_int // block) if block > 0 else 0
            if row.ram_int > 0:
                row.util = row.ram_int_need / row.ram_int
                flag(row, row.util, f"{b.name} internal RAM ({row.ram_int_need / MBIT:.2f} of "
                     f"{row.ram_int / MBIT:.2f} Mbit)", bid, "used")
            if row.ram_ext_need > 0:
                mems = [l for l in links_out.get(bid, [])
                        if project.blocks[l["dependent"]].get("data_role", "none") == "memory"]
                if not mems:
                    issues.append(DataIssue("warn", bid, f"{b.name} has external buffers but no data link to a "
                                                         "memory block."))
                for l in mems:
                    ext_to_mem[l["dependent"]] = ext_to_mem.get(l["dependent"], 0.0) + row.ram_ext_need / len(mems)
            # the pixel datapath: clock x width against everything that goes through it, uncompressed
            row.proc_capacity = _f(p, "proc_clock") * _f(p, "proc_width")
            if row.proc_capacity > 0:
                load = max(r["raw"], r["in"])  # what comes into it, however it reaches its functions
                row.proc_util = load / row.proc_capacity
                flag(row, row.proc_util, f"{b.name} datapath ({_of(load, row.proc_capacity)} "
                     "at the processing clock)", bid)
            # FPGA pins and transceivers its data links use (FPGA_Connection sheet)
            for l in _physical_links(project):
                if bid not in (l["provider"], l["dependent"]):
                    continue
                other = project.blocks[l["dependent"] if l["provider"] == bid else l["provider"]]
                if l.get("standard") == BLOCK_CHECKED and any(x["other"] == other.id and x["standard"] == BLOCK_CHECKED
                                                             for x in row.io_detail):
                    continue  # a memory / NAND bus written and read over is one set of pins
                pins, xcvr, note = link_pins(l, other)
                bus = str(l.get("bus", "") or "").strip().casefold()
                if bus and any(x.get("bus") == bus for x in row.io_detail):
                    # another device on a bus it already drives: SPI adds a chip select, a shared bus nothing
                    spi = "SPI" in str(l.get("standard", ""))
                    pins, xcvr, note = (1 if spi else 0), 0, (f"on bus {l['bus']}: " +
                                                             ("its own chip select" if spi else "shared lines"))
                row.io_detail.append({"other": other.id, "bus": bus,
                                      "what": f"{'to' if l['provider'] == bid else 'from'} {other.name}",
                                      "standard": str(l.get("standard", "Custom")), "pins": pins, "xcvr": xcvr,
                                      "note": note})
            # what sits inside the FPGA at its edges: a memory controller per memory, a NAND controller per NAND
            # interface, a host per eMMC/SSD, an interface core per link
            n_mem = sum(1 for l in links_out.get(bid, [])
                        if project.blocks[l["dependent"]].get("data_role", "none") == "memory")
            nand_ifs = 0
            for l in _physical_links(project):
                if bid not in (l["provider"], l["dependent"]):
                    continue
                other = project.blocks[l["dependent"] if l["provider"] == bid else l["provider"]]
                q, orole = other.params, other.get("data_role", "none")
                if orole == "memory":
                    if any(c["to"] == other.name and c["what"].endswith("controller") for c in row.controllers):
                        continue  # its write and read-back links share one controller
                    row.controllers.append({"what": f"{q.get('mem_standard', 'DDR')} controller", "to": other.name,
                                            "count": 1, "detail": f"{int(_f(q, 'mem_width'))} bit"})
                elif orole == "config":
                    row.controllers.append({"what": "Configuration interface", "to": other.name, "count": 1,
                                            "detail": f"{l.get('standard', '')} - the dedicated configuration pins"})
                elif orole == "storage" and any(c["to"] == other.name for c in row.controllers):
                    continue  # written and played back over the same controllers
                elif orole == "storage" and q.get("sto_type", "NAND") == "NAND":
                    n = max(int(_f(q, "nand_ifs")), 1) * max(int(_f(q, "quantity", 1)), 1)
                    nand_ifs += n
                    row.controllers.append({"what": "NAND controller", "to": other.name, "count": n,
                                            "detail": f"{q.get('nand_if', 'NV-DDR3')}, one per interface"})
                elif orole == "storage":
                    n = max(int(_f(q, "quantity", 1)), 1)
                    row.controllers.append({"what": f"{q.get('sto_type', 'eMMC')} host", "to": other.name,
                                            "count": n, "detail": "one per device"})
                else:
                    std = str(l.get("standard", "Custom"))
                    lanes = max(int(_f(l, "lanes", 1)), 1)
                    bus = str(l.get("bus", "") or "").strip()
                    same = next((c for c in row.controllers if bus and c.get("bus") == bus.casefold()), None)
                    if same is not None:  # one master drives every device on its bus
                        same["devices"] += 1
                        same["to"] += f", {other.name}"
                        same["detail"] = f"bus {bus}: {same['devices']} devices"
                        continue
                    # named after the function (IP) at this end when the link names one
                    fn = l.get("src_fn") if l["provider"] == bid else l.get("dst_fn")
                    ip = next((str(x.get("name", "")) for x in stages(p)
                               if x["id"] == fn and x.get("kind") in ("pass", "control")), "")
                    what = f"{ip} ({std})" if ip else f"{std} {'receiver' if l['dependent'] == bid else 'transmitter'}"
                    row.controllers.append({"what": what, "to": other.name, "count": 1,
                                            "detail": (f"bus {bus}: 1 device" if bus else
                                                       f"{lanes} lanes" if lanes > 1 else ""),
                                            "bus": bus.casefold(), "devices": 1})
            if int(_f(p, "mem_ctrl")) and n_mem:
                for c in row.controllers:
                    if c["what"].endswith(" controller") and c["what"] != "NAND controller":
                        c["count"] = max(int(_f(p, "mem_ctrl")) // n_mem, 1)
            if int(_f(p, "nand_ctrl")) and nand_ifs:
                total = int(_f(p, "nand_ctrl"))
                nands = [c for c in row.controllers if c["what"] == "NAND controller"]
                for c in nands:
                    c["count"] = max(round(total * c["count"] / nand_ifs), 1)
                    c["detail"] += f" ({c['count']} set)"
            other_io = int(_f(p, "io_other"))
            if other_io:
                row.io_detail.append({"other": "", "what": "other (control, sequencing, monitoring)", "standard": "",
                                      "pins": other_io, "xcvr": 0, "note": ""})
            row.io_need = sum(x["pins"] for x in row.io_detail)
            row.xcvr_need = sum(x["xcvr"] for x in row.io_detail)
            row.io_avail, row.xcvr_avail = int(_f(p, "io_avail")), int(_f(p, "xcvr_avail"))
            if row.xcvr_avail and row.xcvr_need > row.xcvr_avail:
                row.severity = "error"
                issues.append(DataIssue("error", bid, f"{b.name} needs {row.xcvr_need} transceivers, "
                                                      f"{row.xcvr_avail} available."))
            if row.io_avail and row.io_need > row.io_avail:
                row.severity = "error"
                issues.append(DataIssue("error", bid, f"{b.name} needs {row.io_need} I/O pins, {row.io_avail} "
                                                      "available."))
        blocks.append(row)

    for row in blocks:
        b = project.blocks[row.block_id]
        p = b.params
        if row.role == "memory":
            mts, width, burst = _f(p, "mem_mts"), max(int(_f(p, "mem_width")), 1), \
                max(int(_f(p, "mem_burst")), 1)
            row.mem_peak = mts * 1e6 * width / 8
            word = width * burst
            depths = {s.pixel_bits for s in res[row.block_id]["streams_in"] if s.pixel_bits > 0}
            packs = {d: math.floor(word / d) * d / word for d in depths if d <= word}
            row.mem_packing = min(packs.values(), default=1.0)
            row.pixel_bits = min(packs, key=packs.get) if packs else 0
            row.mem_usable = row.mem_peak * min(max(_f(p, "mem_eff"), 0.0), 1.0) * row.mem_packing
            # each byte written once and read once per reader when it is read back along links; otherwise the
            # accesses-per-byte factor (2 = written and read back by the same block)
            row.mem_read = res[row.block_id]["read"]
            row.mem_demand = ((row.rate_in + row.mem_read) / 8 if links_out.get(row.block_id)
                              else row.rate_in / 8 * _f(p, "mem_access"))
            row.util = row.mem_demand / row.mem_usable if row.mem_usable > 0 else None
            flag(row, row.util, f"{b.name} bandwidth ({_of(row.mem_demand, row.mem_usable, _Bps)} "
                 "usable)", row.block_id)
            row.mem_need = ext_to_mem.get(row.block_id, 0.0)
            row.mem_size = _f(p, "mem_size")
            # as a buffer: written faster than what follows can take, it fills during a run
            if links_out.get(row.block_id) or any(e.get("back") and e["src"] == row.block_id for e in graph[1]):
                d_typ = memory_drain(project, graph, row.block_id)
                d_eol = memory_drain(project, graph, row.block_id, eol=True)
                row.drain = None if math.isinf(d_typ) else d_typ
                row.drain_eol = None if math.isinf(d_eol) else d_eol
                row.fill_rate = max(row.rate_in - min(row.rate_in, d_typ), 0.0)
                row.fill_rate_eol = max(row.rate_in - min(row.rate_in, d_eol), 0.0)
                row.mem_free = max(row.mem_size - row.mem_need, 0.0) / 8
                row.run_fill = row.fill_rate / 8 * run_s
                row.run_fill_eol = row.fill_rate_eol / 8 * run_s
                row.overflow_s = row.mem_free / (row.fill_rate / 8) if row.fill_rate > 0 else None
                row.overflow_eol_s = row.mem_free / (row.fill_rate_eol / 8) if row.fill_rate_eol > 0 else None
                row.empty_s = row.run_fill / (min(row.rate_in, d_typ) / 8) if row.run_fill and d_typ > 0 else None
                why = (f"read back at {_Bps(min(row.rate_in, d_typ) / 8)}, what follows it can take, while "
                       f"{_Bps(row.rate_in / 8)} comes in")
                if row.fill_rate > 0 and run_s > 0 and row.run_fill > row.mem_free:
                    row.severity = "error"
                    issues.append(DataIssue("error", row.block_id, f"{b.name} overflows after "
                                            f"{row.overflow_s:.3g} s of a {run_s:g} s run: it fills at "
                                            f"{_Bps(row.fill_rate / 8)} ({why}) and would need "
                                            f"{row.run_fill / GBYTE:.3g} GB, {row.mem_free / GBYTE:.3g} GB free."))
                elif row.fill_rate > 0:
                    if row.severity == "ok":
                        row.severity = "warn"
                    issues.append(DataIssue("warn", row.block_id, f"{b.name} fills at "
                                            f"{_Bps(row.fill_rate / 8)} ({why}): full after "
                                            f"{row.overflow_s:.3g} s" + (f"; {row.run_fill / GBYTE:.3g} GB at the "
                                                                         f"end of the {run_s:g} s run" if run_s else
                                                                         "") + "."))
                elif row.fill_rate_eol > 0 and run_s > 0 and row.run_fill_eol > row.mem_free:
                    if row.severity == "ok":
                        row.severity = "warn"
                    issues.append(DataIssue("warn", row.block_id, f"{b.name} overflows at end of life: what follows "
                                            f"slows to {_Bps(row.drain_eol / 8)}, so it fills at "
                                            f"{_Bps(row.fill_rate_eol / 8)} and is full after "
                                            f"{row.overflow_eol_s:.3g} s of the {run_s:g} s run "
                                            f"(needs {row.run_fill_eol / GBYTE:.3g} GB, {row.mem_free / GBYTE:.3g} GB "
                                            "free)."))
            if row.mem_need > 0 and row.mem_size > 0 and row.mem_need > row.mem_size:
                row.severity = "error"
                issues.append(DataIssue("error", row.block_id, f"{b.name}: external buffers need "
                                        f"{row.mem_need / GBIT:.3g} Gbit, more than its {row.mem_size / GBIT:.3g} Gbit."))
        elif row.role == "storage":
            typ, eol = storage_speeds(p)
            row.devices = max(int(_f(p, "quantity")), 1)
            row.sto_write_typ, row.sto_write_eol = typ, eol
            bps = row.rate_in / 8
            row.devices_typ = bps / typ if typ > 0 else 0.0
            row.devices_eol = bps / eol if eol > 0 else 0.0
            # playback to a downlink shares the devices with writing
            row.sto_read = storage_read_speed(p)
            read_bps = row.rate_out / 8
            row.read_util = read_bps / (row.sto_read * row.devices) if row.sto_read > 0 else None
            row.util = row.devices_typ / row.devices + (row.read_util or 0.0)
            row.util_eol = row.devices_eol / row.devices + (row.read_util or 0.0)
            row.capacity = _f(p, "sto_size") * row.devices
            row.fill_s = row.capacity / bps if bps > 0 and row.capacity > 0 else None
            row.run_need = bps * run_s
            row.mission_bytes = row.mission_avg_in / 8 * mission_h * 3600
            row.mission_writes = row.mission_bytes / row.capacity if row.capacity > 0 else 0.0
            row.endurance = _f(p, "sto_endurance")
            flag(row, row.util, f"{b.name} write speed ({_Bps(bps)} into {row.devices} x "
                 f"{_Bps(typ)} typical"
                 + (f", plus {_Bps(read_bps)} played back)" if read_bps > 0 else ")"), row.block_id)
            # the daily balance: written vs. played back, averaged over the mission profile
            row.day_in = row.mission_avg_in / 8 * 86400
            # played back a day: along each link, its mission average - or for a downlink counting ground
            # passes, its capacity over the passes' contact time
            row.day_out = 0.0
            # read back over two-way links (by the controller that writes it), and along its links out
            back_links = [l for l in _data_links(project) if l["dependent"] == row.block_id and l.get("read_back")
                          and carries_data(l, project)]
            for l in back_links + links_out.get(row.block_id, []):
                back = l in back_links
                dst = project.blocks[l["dependent"]]
                if back or dst.get("data_role", "none") != "downlink":
                    # played back through processors / relays (NAND -> FPGA -> Ethernet -> OBC -> transmitters):
                    # what reaches each downlink during its contacts
                    via = contact.get(f"{l['id']}~back" if back else l["id"], {})
                    row.day_out += sum(v * contact_seconds_per_day(project, dl) / 8 for dl, v in via.items())
                    row.playback_via.extend({"downlink": dl, "name": project.blocks[dl].name, "rate": v,
                                             "contact_s": contact_seconds_per_day(project, dl)}
                                            for dl, v in via.items())
                elif dst.params.get("dl_contacts") == "passes":
                    row.day_out += (downlink_capacity(dst.params) * _share(l)
                                    * contact_seconds_per_day(project, dst.id) / 8)
                else:
                    row.day_out += avg(lambda f, lid=l["id"]: f[1].get(lid, 0.0)) / 8 * 86400
            gain = row.day_in - row.day_out
            row.days_to_full = row.capacity / gain if gain > 1e-9 and row.capacity > 0 else None
            downlinked = bool(row.playback_via) or any(
                project.blocks[l["dependent"]].get("data_role", "none") in ("downlink", "none")
                for l in links_out.get(row.block_id, []))
            mission_days = mission_h / 24
            if row.days_to_full is not None and downlinked:
                sev = "error" if row.days_to_full < mission_days else "warn"
                if sev == "error" or row.severity == "ok":
                    row.severity = sev
                issues.append(DataIssue(sev, row.block_id, f"{b.name}: the downlink can't keep up - "
                                        f"{gain / GBYTE:.3g} GB/day more is written than played back "
                                        f"({row.day_in / GBYTE:.3g} in, {row.day_out / GBYTE:.3g} out), so it is "
                                        f"full after {row.days_to_full:.3g} days."))
            elif row.days_to_full is not None and row.day_in > 0:
                issues.append(DataIssue("info", row.block_id, f"{b.name}: no downlink empties it - at the mission "
                                        f"average ({row.day_in / GBYTE:.3g} GB/day) it is full after "
                                        f"{row.days_to_full:.3g} days."))
            if row.util_eol is not None and row.util_eol > 1.0 + 1e-9 and row.util <= 1.0 + 1e-9:
                if row.severity == "ok":
                    row.severity = "warn"
                issues.append(DataIssue("warn", row.block_id, f"{b.name} can't keep up at end of life: "
                                        f"{math.ceil(row.devices_eol - 1e-9)} devices needed at the slowest "
                                        f"program time, {row.devices} fitted."))
            if run_s > 0 and row.capacity > 0 and row.run_need > row.capacity:
                row.severity = "error"
                issues.append(DataIssue("error", row.block_id, f"{b.name}: the longest run ({run_s:g} s) needs "
                                        f"{row.run_need / GBYTE:.0f} GB, more than its {row.capacity / GBYTE:.0f} GB."))
            if row.endurance > 0 and row.mission_writes > row.endurance:
                row.severity = "error"
                issues.append(DataIssue("error", row.block_id, f"{b.name} wears out: {row.mission_writes:.0f} full "
                                        f"writes over the mission, endurance {row.endurance:.0f} P/E cycles."))
            if row.capacity <= 0:
                issues.append(DataIssue("warn", row.block_id, f"{b.name}: storage capacity not set."))
        elif row.role == "config":
            # the FPGA bitstream(s) it holds and how long one takes to load over its link
            row.cfg_size = _f(p, "cfg_size")
            images = max(int(_f(p, "cfg_images")), 1)
            for l in _physical_links(project):
                if row.block_id not in (l["provider"], l["dependent"]):
                    continue
                fpga = project.blocks[l["dependent"] if l["provider"] == row.block_id else l["provider"]]
                bits = _f(fpga.params, "cfg_bits")
                if fpga.get("data_role", "none") != "processor":
                    continue
                cap = _link_capacity(l)
                t = bits / cap if cap > 0 and bits > 0 else None
                row.cfg_for.append({"name": fpga.name, "standard": str(l.get("standard", "")), "bits": bits,
                                    "rate": cap, "time": t})
            row.cfg_bits = sum(x["bits"] for x in row.cfg_for)
            row.cfg_need = images * row.cfg_bits
            times = [x["time"] for x in row.cfg_for if x["time"] is not None]
            row.cfg_time = max(times) if times else None
            if not row.cfg_for:
                issues.append(DataIssue("warn", row.block_id, f"{b.name}: a configuration memory with no link to an "
                                                              "FPGA."))
            elif not row.cfg_bits:
                issues.append(DataIssue("info", row.block_id, f"{b.name}: the FPGA's bitstream size isn't set "
                                                              "(processor field), so nothing to check."))
            if row.cfg_size > 0 and row.cfg_bits:
                row.util = row.cfg_need / row.cfg_size
                flag(row, row.util, f"{b.name} ({images} images x {row.cfg_bits / MBIT:.1f} Mbit = "
                     f"{row.cfg_need / MBIT:.0f} of {row.cfg_size / MBIT:.0f} Mbit)", row.block_id, "used")
            limit = _f(p, "cfg_max_s")
            if limit > 0 and row.cfg_time is not None and row.cfg_time > limit:
                row.severity = "error"
                issues.append(DataIssue("error", row.block_id, f"{b.name}: configuration takes {row.cfg_time:.3g} s "
                                        f"over {row.cfg_for[0]['standard']}, more than the {limit:g} s allowed."))
        elif row.role == "downlink":
            row.dl_capacity = downlink_capacity(p)
            row.dl_info_rate = downlink_info_rate(p)
            row.contact_s = contact_seconds_per_day(project, row.block_id)
            row.day_capacity = row.dl_capacity * row.contact_s / 8
            # played back from storage, directly or through processors and relays: what the live data alone
            # doesn't account for
            live = res[row.block_id].get("live_in", row.rate_in)
            row.dl_playback, row.dl_live = max(row.rate_in - live, 0.0), min(live, row.rate_in)
            # playback takes whatever live data leaves, so only live data can overload it
            row.util = row.dl_live / row.dl_capacity if row.dl_capacity > 0 else None
            flag(row, row.util, f"{b.name} live data ({_of(row.dl_live, row.dl_capacity)})", row.block_id)

    links: list[DataLink] = []
    for l in _data_links(project):
        cap = _link_capacity(l)
        rate = link_rate.get(l["id"], 0.0)
        src, dst = project.blocks[l["provider"]], project.blocks[l["dependent"]]
        own, own_back = own_traffic(project, l, active)
        back = link_rate.get(f"{l['id']}~back", 0.0) + own_back
        half = half_duplex(l)
        # full duplex: the busier direction; half duplex: both directions take turns on the line
        load = rate + back if half else max(rate, back)
        row = DataLink(l["id"], l["provider"], l["dependent"], src.name, dst.name, str(l.get("label", "")),
                       str(l.get("standard", "Custom")), rate, cap, load / cap if cap > 0 else None,
                       _payload(l, project), mission_avg=avg(lambda f, lid=l["id"]: f[1].get(lid, 0.0)),
                       back_rate=link_rate.get(f"{l['id']}~back", 0.0), own_fwd=own, own_back=own_back,
                       half_duplex=half, bus=str(l.get("bus", "") or "").strip(), standby=bool(l.get("standby")))
        if row.standard != BLOCK_CHECKED and not row.bus:
            ways = (f"{_bps(rate)} → + {_bps(back)} ← (half duplex) of {_bps(cap)}" if half and back else
                    f"{_bps(rate)} → / {_bps(back)} ← of {_bps(cap)}" if back else _of(rate, cap))
            flag(row, row.util, f"Data link {src.name} → {dst.name} ({row.standard}, {ways})", l["dependent"])
        links.append(row)
    # redundant links: each must carry alone what the active links between the same two blocks carry
    for row in links:
        if not row.standby:
            continue
        mains = [x for x in links if not x.standby and x.provider == row.provider and x.dependent == row.dependent]
        fwd = sum(x.rate for x in mains)
        back = sum(x.back_rate + x.own_back for x in mains)
        load = fwd + back if row.half_duplex else max(fwd, back)
        row.failover_load = load
        row.failover_util = load / row.capacity if row.capacity > 0 else None
        if row.standard != BLOCK_CHECKED and mains:
            flag(row, row.failover_util, f"Redundant link {row.src_name} → {row.dst_name} ({row.standard}) taking "
                 f"over from {len(mains)} active link{'s' if len(mains) > 1 else ''} ({_of(load, row.capacity)})",
                 row.dependent)
    # a shared bus: every link on it takes turns on one line - its traffic both ways against the smallest capacity
    buses: dict[str, list[DataLink]] = {}
    for row in links:
        if row.bus and row.standard != BLOCK_CHECKED:
            buses.setdefault(row.bus.casefold(), []).append(row)
    for rows in buses.values():
        total = sum(x.rate + x.back_rate + x.own_back for x in rows)
        caps = [x.capacity for x in rows if x.capacity > 0]
        cap = min(caps) if caps else 0.0
        util = total / cap if cap > 0 else None
        for x in rows:
            x.bus_rate, x.bus_links, x.util = total, len(rows), util
        flag(rows[0], util, f"Bus {rows[0].bus} ({len(rows)} links, {_of(total, cap)})",
             rows[0].dependent)
        for x in rows[1:]:
            x.severity = rows[0].severity

    issues += _wiring(project, graph)
    out = DataResult(blocks, links, issues, active, max_util, run_s, mission_h)
    out.paths = _paths(project, res, graph)
    out.total_produced = sum(sum(c["rate"] for c in r.produced) for r in blocks if r.role == "producer")
    out.total_stored = sum(r.rate_in for r in blocks if r.role == "storage")
    out.mission_stored = sum(r.mission_bytes for r in blocks if r.role == "storage")
    out.day_produced = sum(r.mission_avg_out for r in blocks if r.role == "producer") / 8 * 86400
    # sent per day: live data, plus what the storage plays back - no more than was written to it
    sent = sum(r.day_capacity if project.blocks[r.block_id].params.get("dl_contacts") == "passes"
               else r.mission_avg_in / 8 * 86400 for r in blocks if r.role == "downlink")
    stores = [r for r in blocks if r.role == "storage"]
    out.day_downlinked = max(sent - sum(r.day_out for r in stores), 0.0) + sum(min(r.day_in, r.day_out)
                                                                              for r in stores)
    return out
