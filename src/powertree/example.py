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
