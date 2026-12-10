"""The data-rate budget written out step by step, as a sizing workbook would: for each data block and link, every
input, intermediate value and result with its unit, how it was worked out and a comment - so a reviewer can
follow (and check) each number. Built from the results of ``datarate.compute``.

A sheet is a list of sections ``{id, title, kind, block_id, link_id, status, items}``; an item is a row
``{label, value, unit, how, note, status}``, a heading ``{head}`` or a table ``{columns, rows, status}``.
Values are numbers (the UI rounds them) or text.
"""
from __future__ import annotations

import math

from . import datarate as dr
from .model import Project

G, RE = dr.G, dr.R_EARTH


def _row(label: str, value, unit: str = "", how: str = "", note: str = "", status: str | None = None) -> dict:
    return {"label": label, "value": value, "unit": unit, "how": how, "note": note, "status": status}


def _num(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 1e4 else f"{v:.6g}"


def _head(text: str) -> dict:
    return {"head": text}


def _table(columns: list[str], rows: list[list], status: list[str | None] | None = None, info: bool = False) -> dict:
    """``info``: a comparison (alternatives, candidates) - its colours don't count as findings of the section."""
    return {"columns": columns, "rows": rows, "status": status or [None] * len(rows), "info": info}


def _busy(u: float | None, margin: float) -> str | None:
    if u is None:
        return None
    return "error" if u > 1 + 1e-9 else "warn" if margin > 0 and u > margin + 1e-9 else "ok"


def _sev(rows: list[dict]) -> str:
    found: set = set()
    for it in rows:
        if "columns" in it:
            found.update([] if it["info"] else it["status"])
        else:
            found.add(it.get("status"))
    return "error" if "error" in found else "warn" if "warn" in found else "ok"


def _duty(project: Project, bid: str) -> float:
    """Share of the mission the block is On (mission profile; the active state alone without one)."""
    from .reliability import mission_profile
    profile = mission_profile(project) or [(project.settings.get("active_system_state") or None, 1.0)]
    return sum(w for s, w in profile if dr._state_in(project, bid, s) == "on")


def sheet(project: Project, d: dr.DataResult) -> list[dict]:
    margin = d.max_util
    blocks = {b.block_id: b for b in d.blocks}
    sections: list[dict] = []

    def add(sid: str, title: str, kind: str, items: list[dict], block_id: str | None = None,
            link_id: str | None = None) -> None:
        sections.append({"id": sid, "title": title, "kind": kind, "block_id": block_id, "link_id": link_id,
                         "status": _sev(items), "items": items})

    # -- summary ----------------------------------------------------------------------------------------
    items = [
        _row("Rates shown for system state", d.state or "Base", "",
             note="A block that isn't On in this state makes and passes no data."),
        _row("Utilisation margin", margin * 100, "%", note="Warn above this share of a capacity."),
        _row("Mission duration", d.mission_h / 8760, "years", f"{d.mission_h:,.0f} h / 8760"),
        _row("Data produced now", d.total_produced / 8e6, "MB/s", "sum of the producers' channels"),
        _row("Data into storage now", d.total_stored / 8e6, "MB/s"),
        _row("Data stored over the mission", d.mission_stored / dr.GBYTE / 1024, "TB",
             "storage inputs averaged over the mission profile x mission time"),
        _row("Data produced per day", d.day_produced / dr.GBYTE, "GB/day", "producers, mission average x 24 h"),
        _row("Data downlinked per day", d.day_downlinked / dr.GBYTE if d.day_downlinked else "no downlink",
             "GB/day" if d.day_downlinked else "", "downlinks, mission average x 24 h"),
    ]
    if d.paths:
        def step(h: dict) -> str:
            note = f" [{h['note']}]" if h["note"] else ""
            return f"{h['name']}{note} {h['rate'] / 8e6:,.4g} MB/s"
        # a path's beginning that is the same as the one above shows as "⋯": branches read as branches
        rows = []
        for i, path in enumerate(d.paths):
            k = 0
            if i:
                prev = d.paths[i - 1]
                while (k < min(len(prev), len(path)) - 1 and prev[k]["block_id"] == path[k]["block_id"]
                       and prev[k]["name"] == path[k]["name"]):
                    k += 1
            rows.append([path[0]["name"] if not k else "", (f"⋯ {path[k - 1]['name']}  →  " if k else "")
                         + "  →  ".join(step(h) for h in path[k:])])
        items += [_head("Data lifecycle (rate arriving at each step, now)"),
                  {**_table(["From", "Path"], rows), "wrap": True}]
    # the control side: links with traffic of their own (commands, telemetry, configuration), not from the data
    # path, and the buses they share
    ctl = [l for l in d.links if l.own_fwd or l.own_back or l.bus]
    if ctl:
        items += [_head("Control and housekeeping links (own traffic, now)"),
                  _table(["From", "To", "Interface", "Own →", "Own ←", "Data →", "Duplex / bus", "Busy"],
                         [[l.src_name, l.dst_name, l.standard, f"{l.own_fwd / 1e3:,.4g} kbit/s",
                           f"{l.own_back / 1e3:,.4g} kbit/s", f"{(l.rate - l.own_fwd) / 1e6:,.4g} Mbit/s",
                           f"bus {l.bus} ({l.bus_links} links)" if l.bus else "half" if l.half_duplex else "full",
                           f"{(l.util or 0) * 100:.1f} %"] for l in ctl],
                         [_busy(l.util, margin) for l in ctl]),
                  _row("Own traffic now", sum(l.own_fwd + l.own_back for l in ctl) / 1e3, "kbit/s",
                       "all control links, both ways")]
    found = sorted(d.issues, key=lambda i: {"error": 0, "warn": 1}.get(i.severity, 2))  # the worst first
    checks = [[i.severity.upper(), i.message] for i in found]
    if checks:
        items += [_head("Findings"), _table(["", "Finding"], checks,
                                            [i.severity if i.severity != "info" else None for i in found])]
    else:
        items.append(_row("Findings", "all checks pass", status="ok"))
    add("summary", "Summary", "summary", items)

    # -- orbit / mission, for imagers whose line rate comes from the orbit -------------------------------
    for b in project.blocks.values():
        p = b.params
        if b.get("data_role", "none") != "producer" or p.get("line_rate_mode") != "orbit":
            continue
        h, gsd = dr._f(p, "orbit_alt"), dr._f(p, "gsd")
        v = dr.ground_speed(h)
        period = 2 * math.pi * math.sqrt((RE + h) ** 3 / (G * RE**2))
        duty = _duty(project, b.id)
        chans = [c for c in (p.get("data_channels") or []) if c.get("type", "image") == "image"]
        swath = max((dr._f(c, "pixels") * gsd * dr._f(c, "line_div") for c in chans), default=0.0)
        items = [
            _head("Constants"),
            _row("g", G, "m/s²"), _row("Earth radius Re", RE, "m"),
            _head("Orbit"),
            _row("Altitude h", h / 1e3, "km"),
            _row("Ground sample distance", gsd, "m", note="worst case (largest) pixel footprint"),
            _row("Ground speed", v, "m/s", "√(g Re⁴ / (Re + h)³)"),
            _row("Orbital period", period / 60, "min", "2π √((Re + h)³ / (g Re²))"),
            _row("Orbits per day", 86400 / period, "", "24 h / period"),
            _row("Swath", swath / 1e3, "km", "pixels per row x GSD (widest channel)",
                 note="counts every pixel read out, dummy ones too"),
            _row("Lines covered per second", v / gsd if gsd else 0, "lines/s", "ground speed / GSD"),
            _head("Imaging time"),
            _row("Share of the mission imaging", duty * 100, "%", "mission profile: states where it is On"),
            _row("Imaging time per orbit", duty * period / 60, "min", "share x orbital period"),
            _row("Imaging time per day", duty * 24 * 60, "min"),
            _row("Total imaging time", duty * d.mission_h * 60, "min", "share x mission time"),
            _row("Ground distance per run", v * d.run_s / 1e3 if d.run_s else "–", "km",
                 f"ground speed x longest run ({d.run_s:g} s)" if d.run_s else "set the longest run (Data tab)"),
        ]
        add(f"orbit-{b.id}", f"Orbit & mission - {b.name}", "orbit", items, b.id)

    for b in d.blocks:
        blk = project.blocks[b.block_id]
        p = blk.params
        if b.role == "producer":
            add(f"block-{b.block_id}", f"Producer - {b.name}", "producer", _producer(b, p, d), b.block_id)
        elif b.role == "processor":
            add(f"block-{b.block_id}", f"Processor - {b.name}", "processor", _processor(b, p, margin, project.settings),
                b.block_id)
        elif b.role == "memory":
            add(f"block-{b.block_id}", f"External memory - {b.name}", "memory", _memory(b, p, margin), b.block_id)
        elif b.role == "storage":
            add(f"block-{b.block_id}", f"Storage - {b.name}", "storage", _storage(project, b, p, d, margin),
                b.block_id)
        elif b.role == "downlink":
            add(f"block-{b.block_id}", f"Downlink - {b.name}", "downlink", _downlink(project, b, p, margin),
                b.block_id)
        elif b.role == "config":
            add(f"block-{b.block_id}", f"Configuration memory - {b.name}", "config", _config(b, p, margin),
                b.block_id)

    links = {l["id"]: l for l in project.signal_links}
    for l in d.links:
        add(f"link-{l.link_id}", f"Link - {l.src_name} → {l.dst_name}{f' ({l.label})' if l.label else ''}", "link",
            _link(l, links[l.link_id], blocks.get(l.provider), project, margin), link_id=l.link_id)
    return sections


def _producer(b: dr.DataBlock, p: dict, d: dr.DataResult) -> list[dict]:
    items = []
    if b.line_rate is not None:
        items.append(_row("Line rate", b.line_rate, "lines/s",
                          "ground speed / GSD (see Orbit & mission)" if p.get("line_rate_mode") == "orbit"
                          else "entered"))
    lr = dr.line_rate_of(p)
    rows, total_px = [], 0.0
    for ch in p.get("data_channels") or []:
        c = dr.channel(ch, lr)
        total_px += c["pixel_rate"]
        rows.append([c["name"], {"image": "line scan", "frame": "frame camera", "samples": "samples",
                                 "fixed": "fixed rate"}.get(c["type"], c["type"]), c["geometry"],
                     c["unit_bits"] / 8 if c["unit_bits"] is not None else "–",
                     f"{_num(c['repeat'])} {c['repeat_unit']}" if c["repeat"] is not None else "–",
                     c["pixel_rate"] / 1e6 if c["pixel_rate"] else "–", c["raw"] / 8e6,
                     dr._f(ch, "overhead") * 100, c["rate"] / 8e6])
    items += [
        _head("Channels"),
        _table(["Channel", "Type", "Each line / frame / sample set", "Bytes each", "Repeats at",
                "Pixel rate [Mpixel/s]", "Raw [MB/s]", "Overhead [%]", "Data rate [MB/s]"], rows),
        _row("", "data rate = bytes each x repeat rate x (1 + overhead)"),
        _head("Output"),
    ]
    out = sum(c["rate"] for c in b.produced)
    if total_px:
        items.append(_row("Pixel rate", total_px / 1e6, "Mpixel/s", "Σ pixels x repeat rate"))
    items += [
        _row("Data rate", out / 8e6, "MB/s", "Σ channels"),
        _row("", out / 1e9, "Gbit/s"),
        _row("Mission average", b.mission_avg_out / 8e6, "MB/s", "over the mission profile"),
        _row("Per day", b.mission_avg_out / 8 * 86400 / dr.GBYTE, "GB/day", "mission average x 24 h"),
    ]
    if d.run_s:
        items.append(_row("Data in the longest run", out / 8 * d.run_s / dr.GBYTE, "GB",
                          f"data rate x {d.run_s:g} s"))
    if b.state != "on":
        items.append(_row("State", b.state, note="makes no data in this state", status="warn"))
    return items


def _processor(b: dr.DataBlock, p: dict, margin: float, settings: dict) -> list[dict]:
    raw = b.raw_out
    items = [
        _head("Throughput"),
        _row("Data in", b.rate_in / 8e6, "MB/s", "Σ incoming data links"),
        _row("Into the pipeline", raw / 8e6, "MB/s", "data in (+ any own channels)"),
    ]
    if b.stages:
        rows, status = [], []
        for k, st in enumerate(b.stages, 1):
            does = {"pass": "passes on", "discard": f"drops {st['pct'] * 100:.4g} %",
                    "reduce": f"÷ {st['ratio']:.4g}", "add": f"adds {st['pct'] * 100:.4g} %",
                    "control": "control IP (own traffic)"}.get(st["kind"], "")
            rows.append([k, st["name"], st["area"], does, st["rate_in"] / 8e6, st["rate_out"] / 8e6,
                         st["core_rate"] / 1e6 if st["core_rate"] else "–",
                         st["rate_in"] / 8 / st["core_rate"] if st["core_rate"] else "–", st["needed"] or "–",
                         st["fitted"] or "–", st["util"] * 100 if st["util"] is not None else "–",
                         st["core_ram"] / dr.KBIT * st["cores"] if st["cores"] and st["core_ram"] else "–"])
            status.append(_busy(st["util"], margin))
        items += [
            _head("Functions inside"),
            _table(["#", "Function", "Area", "Does", "In [MB/s]", "Out [MB/s]", "Per instance [MB/s]", "Needed (exact)",
                    "Needed", "Fitted", "Busy [%]", "RAM [kbit]"], rows, status),
            _row("", "out = in x (1 − dropped) / ratio x (1 + added); in = Σ what the links and routes bring"),
        ]
        if b.routes:
            names = {st["id"]: st["name"] for st in b.stages}
            items += [_head("Routes between the functions"),
                      _table(["From", "To", "Share [%]", "Rate [MB/s]"],
                             [[names.get(r["from"], r["from"]), names.get(r["to"], r["to"]), r["share"] * 100,
                               r["rate"] / 8e6] for r in b.routes])]
    items.append(_row("Data out", b.rate_out / 8e6, "MB/s", "after the last stage"))
    if b.areas and (len(b.areas) > 1 or any(a["lut"] for a in b.areas)):
        items += [_head("Areas of the design (each managed on its own)"),
                  _table(["Area", "Functions", "Links", "In [Mbit/s]", "Out [Mbit/s]", "LUTs", "Flip-flops", "DSP",
                          "IP RAM [kbit]"],
                         [[a["name"], ", ".join(a["functions"]), a["links"], a["rate_in"] / 1e6, a["rate_out"] / 1e6,
                           a["lut"], a["ff"], a["dsp"], a["ram"] / dr.KBIT] for a in b.areas])]
    if b.resources:
        items.append(_head("FPGA logic (Σ functions x instances)"))
        for x in b.resources:
            items.append(_row(x["what"], x["need"], "", f"of {x['avail']:,}" if x["avail"] else "available not set",
                              note=f"{x['util'] * 100:.1f} % used" if x["util"] is not None else "",
                              status=_busy(x["util"], margin)))
    if b.controllers:
        items += [_head("Controllers and interfaces inside"),
                  _table(["Block", "For", "Count", "Detail"],
                         [[c["what"], c["to"], c["count"], c["detail"]] for c in b.controllers])]
    if b.proc_capacity:
        clk, width = dr._f(p, "proc_clock"), dr._f(p, "proc_width")
        items += [
            _head("Processing clock"),
            _row("Clock", clk / 1e6, "MHz"),
            _row("Datapath width", width, "bit/clock"),
            _row("Datapath throughput", b.proc_capacity / 8e6, "MB/s", "clock x width / 8"),
            _row("Busy", (b.proc_util or 0) * 100, "%", "through the datapath / throughput",
                 status=_busy(b.proc_util, margin)),
        ]
    block = dr._f(p, "ram_block")
    rows = []
    for x in b.buffers:
        exact = x.bits / block if block > 0 and x.place == "internal" else None
        rows.append([x.name, x.basis, x.copies, x.bits / dr.MBIT, exact if exact is not None else "–",
                     x.blocks if block > 0 and x.place == "internal" else "–", x.allocated / dr.MBIT, x.place])
    items += [
        _head("Buffers (RAM)"),
        _row("RAM block size", block / dr.KBIT if block else "none", "kbit" if block else "",
             note="UltraRAM 4096 x 72 = 288 kbit, BRAM 36 kbit, PolarFire LSRAM 20 kbit"),
        _table(["Buffer", "Sized as", "Copies", "Size [Mbit]", "RAM blocks (exact)", "RAM blocks", "Allocated [Mbit]",
                "Where"], rows),
        _row("Internal RAM needed", b.ram_int_need / dr.MBIT, "Mbit", "Σ internal buffers, in whole RAM blocks"),
    ]
    if b.ram_int:
        items += [
            _row("Internal RAM available", b.ram_int / dr.MBIT, "Mbit"),
            _row("Used", b.ram_int_need / b.ram_int * 100, "%", status=_busy(b.ram_int_need / b.ram_int, margin)),
        ]
        if block:
            items.append(_row("RAM blocks", f"{b.ram_blocks_need} of {b.ram_blocks}", "",
                              status=_busy(b.ram_blocks_need / b.ram_blocks if b.ram_blocks else None, margin)))
    if b.ram_ext_need:
        items.append(_row("External buffers", b.ram_ext_need / dr.GBIT, "Gbit", "sent to the external memory"))
    if b.io_detail:
        items += [
            _head("I/O and transceivers"),
            _table(["Connection", "Interface", "I/O pins", "Transceivers", "How"],
                   [[x["what"], x["standard"], x["pins"], x["xcvr"], x["note"]] for x in b.io_detail]),
            _row("I/O pins needed", b.io_need, "", status=("error" if b.io_avail and b.io_need > b.io_avail
                                                           else "ok" if b.io_avail else None),
                 note=f"{b.io_avail} available" if b.io_avail else "set I/O available to check"),
            _row("Transceivers needed", b.xcvr_need, "",
                 status=("error" if b.xcvr_avail and b.xcvr_need > b.xcvr_avail else "ok" if b.xcvr_avail else None),
                 note=f"{b.xcvr_avail} available" if b.xcvr_avail else "set transceivers available to check"),
        ]
    # every catalogue FPGA against this design's needs (FPGA_Option sheet)
    seu_cfg = dr._f(settings, "seu_config", dr.SEU_CONFIG_PER_BIT_DAY)
    seu_uram = dr._f(settings, "seu_uram", dr.SEU_URAM_PER_BIT_DAY)
    rows, status = [], []
    for f in dr.FPGA_CATALOG:
        need = b.ram_int_need
        if block and abs(block - 288 * dr.KBIT) < 1 and f.uram == 0:
            need = sum(x.bits for x in b.buffers if x.place == "internal")  # no UltraRAM: in BRAM unrounded
        ram_u = need / f.ram_bits if f.ram_bits else None
        x_ok = b.xcvr_need <= f.xcvr
        io_ok = not f.io or b.io_need <= f.io
        cfg = f.config_bits * seu_cfg
        uram = f.uram * dr.URAM_BITS * seu_uram
        rows.append([f.family, f.name, f.ram_bits / dr.MBIT, f.uram or "–", (ram_u or 0) * 100,
                     f"{b.xcvr_need} / {f.xcvr}", f"{b.io_need} / {f.io}" if f.io else "–",
                     1 / cfg if cfg else "–", 1 / uram if uram else "–",
                     "yes" if ram_u is not None and ram_u <= 1 and x_ok and io_ok else "no"])
        status.append("ok" if rows[-1][-1] == "yes" and (ram_u or 0) <= margin else
                      "warn" if rows[-1][-1] == "yes" else "error")
    items += [
        _head("FPGA candidates"),
        _row("Fits", "internal RAM, transceivers and (where listed) I/O",
             note=f"SEU rates (Data tab settings): configuration {seu_cfg:.3g}, UltraRAM {seu_uram:.3g} "
                  "upsets/bit/day - workbook default: GEO solar minimum behind 100 mil Al, 16 nm UltraScale+ "
                  "(Lee et al.); use your orbit's and the family's figures"),
        _table(["Family", "Device", "RAM [Mbit]", "UltraRAM", "RAM used [%]", "Transceivers", "I/O",
                "Days between config upsets", "Days between URAM upsets", "Fits"], rows,
               [x if x != "error" else None for x in status], info=True),
    ]
    return items


def _memory(b: dr.DataBlock, p: dict, margin: float) -> list[dict]:
    mts, width, bl = dr._f(p, "mem_mts"), int(dr._f(p, "mem_width")), int(dr._f(p, "mem_burst"))
    eff, acc = dr._f(p, "mem_eff"), dr._f(p, "mem_access")
    word = width * bl
    items = [
        _head(f"{p.get('mem_standard', 'DDR4')} interface"),
        _row("Transfer rate", mts, "MT/s", note="the controller/IP limit if lower than the device's"),
        _row("Data width", width, "bit"),
        _row("Burst length", bl, ""),
        _row("Bits per burst", word, "bit", "width x burst length"),
        _row("Peak bandwidth", b.mem_peak / 1e6, "MB/s", "MT/s x width / 8"),
    ]
    if b.pixel_bits:
        used = math.floor(word / b.pixel_bits)
        items += [
            _head("Pixel packing"),
            _row("Pixel depth", b.pixel_bits, "bit"),
            _row("Pixels per burst (max)", word / b.pixel_bits, "", "bits per burst / pixel depth"),
            _row("Pixels per burst (used)", used, "", "whole pixels only"),
            _row("Pixels per transfer", used / bl, "", "used / burst length"),
            _row("Packing efficiency", b.mem_packing * 100, "%", "used x depth / bits per burst"),
            _row("Pixel speed", mts * used / bl, "Mpixel/s", "MT/s x pixels per transfer"),
            _row("after efficiency", mts * used / bl * eff, "Mpixel/s", f"x {eff:g}"),
            _row("per pixel stored", mts * used / bl * eff / acc, "Mpixel/s",
                 f"/ {acc:g} accesses (write + read)" if acc == 2 else f"/ {acc:g} accesses"),
            _row("Pixels to store", b.rate_in / b.pixel_bits / 1e6, "Mpixel/s", "data in / pixel depth"),
        ]
    items += [
        _head("Bandwidth"),
        _row("Efficiency", eff * 100, "%", note="refresh, bank conflicts, read/write turnaround"),
        _row("Usable", b.mem_usable / 1e6, "MB/s", "peak x efficiency x packing"),
        *([_row("Written", b.rate_in / 8e6, "MB/s"), _row("Read back", b.mem_read / 8e6, "MB/s",
                                                           "along its outgoing links"),
           _row("Demand", b.mem_demand / 1e6, "MB/s", "written + read back")] if b.mem_read else
          [_row("Accesses per byte", acc, "", note="2 = written and read back on one bus; QDR: 1 (separate ports)"),
           _row("Demand", b.mem_demand / 1e6, "MB/s", "data in x accesses")]),
        _row("Busy", (b.util or 0) * 100, "%", "demand / usable", status=_busy(b.util, margin)),
        *_buffering(b, p, margin),
        _head("Capacity"),
        _row("Capacity", b.mem_size / dr.GBIT, "Gbit"),
        _row("External buffers", b.mem_need / dr.GBIT, "Gbit", "from the processor's external buffers",
             status="error" if b.mem_need > b.mem_size > 0 else "ok" if b.mem_need else None),
    ]
    rows, status = [], []
    for name, (m, w, burst, e, a, _gb) in dr.MEMORY_STANDARDS.items():
        if name == "Custom":
            continue
        wd = w * burst
        pack = (math.floor(wd / b.pixel_bits) * b.pixel_bits / wd) if b.pixel_bits and b.pixel_bits <= wd else 1.0
        usable = m * 1e6 * w / 8 * e * pack / a
        u = b.rate_in / 8 / usable if usable else None
        rows.append([name, m, w, burst, pack * 100, e * 100, a, usable / 1e6, (u or 0) * 100,
                     math.ceil(u - 1e-9) if u else 0])
        status.append(_busy(u, margin))
    items += [_head("Alternatives (one device at typical speed)"),
              _table(["Standard", "MT/s", "Width", "BL", "Packing [%]", "Efficiency [%]", "Accesses",
                      "Usable per byte stored [MB/s]", "Busy [%]", "Devices in parallel"], rows, status, info=True)]
    return items


def _buffering(b: dr.DataBlock, p: dict, margin: float) -> list[dict]:
    """A memory as a buffer: read back no faster than what follows takes, it fills while more comes in."""
    if b.drain is None and b.drain_eol is None and not b.mem_read:
        return []
    mode = p.get("mem_drain_mode", "what follows")
    items = [
        _head("As a buffer (in the longest run)"),
        _row("Read back as fast as", mode, note="what follows: the NAND / eMMC write speed, links and fitted "
                                                "instances behind it, through the functions on the way"),
        _row("Comes in", b.rate_in / 8e6, "MB/s"),
        _row("Can be read back, typical", b.drain / 8e6 if b.drain is not None else "as fast as written",
             "MB/s" if b.drain is not None else ""),
        _row("Can be read back, end of life", b.drain_eol / 8e6 if b.drain_eol is not None else "as fast as written",
             "MB/s" if b.drain_eol is not None else "", note="storage at its slowest program time"),
        _row("Fills at, typical", b.fill_rate / 8e6, "MB/s", "comes in − read back"),
        _row("Fills at, end of life", b.fill_rate_eol / 8e6, "MB/s"),
        _row("Free for it", b.mem_free / dr.GBYTE, "GB", "capacity − fixed external buffers"),
    ]
    items += [
        _row("Full after, typical", b.overflow_s if b.overflow_s is not None else "never", "s" if b.overflow_s else "",
             "free / fills at", status="ok" if b.overflow_s is None else None),
        _row("Full after, end of life", b.overflow_eol_s if b.overflow_eol_s is not None else "never",
             "s" if b.overflow_eol_s else "", "free / fills at"),
        _row("Held at the end of the run, typical", b.run_fill / dr.GBYTE, "GB", "fills at x longest run",
             status=("error" if b.run_fill > b.mem_free else "ok") if b.fill_rate else None),
        _row("Held at the end of the run, end of life", b.run_fill_eol / dr.GBYTE, "GB",
             status=("warn" if b.run_fill_eol > b.mem_free else "ok") if b.fill_rate_eol else None),
        _row("Read empty after the run", b.empty_s if b.empty_s is not None else "–", "s" if b.empty_s else "",
             "held / read-back rate"),
    ]
    return items


def _storage(project: Project, b: dr.DataBlock, p: dict, d: dr.DataResult, margin: float) -> list[dict]:
    items = []
    bps = b.rate_in / 8
    if p.get("sto_type", "NAND") == "NAND":
        mts, width = dr._f(p, "nand_mts"), dr._f(p, "nand_width")
        page, spare, cmd = dr._f(p, "nand_page"), dr._f(p, "nand_spare"), dr._f(p, "nand_cmd")
        luns, ifs = int(dr._f(p, "nand_luns")), int(dr._f(p, "nand_ifs"))
        bus = mts * width / 8  # MB/s = B/us
        t_if = (page + spare + cmd) / bus if bus else 0
        items += [
            _head(f"NAND page ({p.get('nand_if', 'NV-DDR3')})"),
            _row("Page data", page, "bytes"), _row("Spare / ECC", spare, "bytes"),
            _row("Commands", cmd, "bytes", note="rough estimate of command/address cycles"),
            _row("Total per page", page + spare + cmd, "bytes"),
            _row("Interface rate", mts, "MT/s", note="double data rate: 2 transfers per clock"),
            _row("Clock period", 2000 / mts if mts else 0, "ns", "2 / MT/s"),
            _row("Bus width", width, "bit"),
            _row("Command & data time", t_if, "µs", "total per page / (MT/s x width / 8)"),
            _row("LUNs per interface", luns, ""),
            _row("Loading the other LUNs", (luns - 1) * t_if, "µs",
                 "(LUNs − 1) x command & data time: the controller fills them while this one programs"),
        ]
        rows = []
        for label, key in (("Typical", "nand_tprog"), ("End of life (max)", "nand_tprog_eol")):
            tprog = dr._f(p, key) * 1e6  # µs
            prog = max(tprog, (luns - 1) * t_if)
            per_lun = (t_if + prog) / luns
            speed = page / per_lun if per_lun else 0.0  # B/µs = MB/s
            rows.append([label, tprog, prog, t_if + prog, per_lun, speed, speed * ifs])
        items += [
            _table(["", "tPROG [µs]", "Program (or wait) [µs]", "Page total [µs]", "Per LUN [µs]",
                    "Per interface [MB/s]", f"Per device ({ifs} interfaces) [MB/s]"], rows),
            _row("Note", "the larger of tPROG and the time to load the other LUNs is used",
                 note="NV-DDR2 at a slow clock can be interface-bound rather than program-bound"),
        ]
    else:
        items.append(_row("Write speed per device", b.sto_write_typ / 1e6, "MB/s", "entered"))
    items += [
        _head("Speed"),
        _row("Data in", bps / 1e6, "MB/s"), _row("", bps * 8 / 1e9, "Gbit/s"),
        _row("Devices fitted", b.devices, "", note="the block's Quantity; data striped across them"),
        _row("Write speed, typical", b.devices * b.sto_write_typ / 1e6, "MB/s", "devices x per device"),
        _row("Devices needed, typical", b.devices_typ, "", "data in / per-device speed",
             status="error" if b.devices_typ > b.devices else "ok"),
        _row("Busy, typical", (b.util or 0) * 100, "%", "write share + read share", status=_busy(b.util, margin)),
        _row("Devices needed, end of life", b.devices_eol, "", "slowest program time",
             status="warn" if b.devices_eol > b.devices else "ok"),
        _row("Played back now", b.rate_out / 8e6, "MB/s", "pulled by the downlinks"),
        _row("Read speed per device", b.sto_read / 1e6 if b.sto_read else "not counted", "MB/s" if b.sto_read else "",
             "entered" if dr._f(p, "sto_read") else "NAND: interface rate x interfaces" if b.sto_read else ""),
        _row("Read share", (b.read_util or 0) * 100, "%", "played back / (devices x read speed)"),
        _row("Busy, end of life", (b.util_eol or 0) * 100, "%", "write share at end of life + read share",
             note="programming slows as the device wears", status="warn" if (b.util_eol or 0) > 1 else "ok"),
        _head("Capacity"),
        _row("Per device", dr._f(p, "sto_size") / dr.GBYTE, "GB", note="in the mode used (SLC = TLC / 3)"),
        _row("Total", b.capacity / dr.GBYTE, "GB"), _row("", b.capacity * 8 / 1024**4, "Tbit"),
        _row("Time to fill", (b.fill_s or 0) / 60 if b.fill_s else "–", "min", "capacity / data in"),
    ]
    if d.run_s:
        items += [
            _row("Longest run", d.run_s, "s"),
            _row("Needed for it", b.run_need / dr.GBYTE, "GB", "data in x longest run",
                 status="error" if b.run_need > b.capacity else "ok"),
        ]
    gain = b.day_in - b.day_out
    items += [
        _head("Daily balance"),
        _row("Written per day", b.day_in / dr.GBYTE, "GB/day", "mission average in x 24 h"),
        _row("Playback capacity per day", b.day_out / dr.GBYTE, "GB/day", "mission average out x 24 h",
             note="downlink contact time comes from the mission profile (states where the downlink is On)"),
        *([_table(["Played back through", "To", "Rate during contact [Mbit/s]", "Contact per day [min]",
                   "Per day [GB]"],
                  [[" → ".join(_via(project, b.block_id, v["downlink"])), v["name"], v["rate"] / 1e6,
                    v["contact_s"] / 60, v["rate"] * v["contact_s"] / 8 / dr.GBYTE] for v in b.playback_via],
                  info=True)] if b.playback_via else []),
        _row("Played back per day", min(b.day_in, b.day_out) / dr.GBYTE, "GB/day", "the smaller of the two"),
        _row("Backlog growth", gain / dr.GBYTE, "GB/day", "written − played back",
             status=("warn" if gain > 1e-9 and b.day_out > 0 else "ok" if b.day_out > 0 else None)),
        _row("Full after", b.days_to_full if b.days_to_full is not None else "never (emptied as fast as filled)",
             "days" if b.days_to_full is not None else "", "capacity / backlog growth"),
        _head("Mission wear"),
        _row("Mission average in", b.mission_avg_in / 8e6, "MB/s", "data in per state x share of the mission"),
        _row("as a share of the rate now", b.mission_avg_in / b.rate_in * 100 if b.rate_in else "–", "%",
             note="e.g. the imaging duty"),
        _row("Data written over the mission", b.mission_bytes / dr.GBYTE / 1024, "TB",
             f"average x {d.mission_h:,.0f} h"),
        _row("Full writes of the storage", b.mission_writes, "", "data written / total capacity"),
    ]
    if b.endurance:
        items += [_row("Endurance", b.endurance, "P/E cycles"),
                  _row("Use factor", b.mission_writes / b.endurance * 100, "%", "writes / endurance",
                       status=_busy(b.mission_writes / b.endurance, margin))]
    rows = [[f"{p.get('sto_type', 'NAND')} (this block)", b.sto_write_typ / 1e6, dr._f(p, "sto_size") / dr.GBYTE,
             b.devices_typ, math.ceil(b.devices_typ - 1e-9), math.ceil(b.devices_typ - 1e-9) * dr._f(p, "sto_size")
             / dr.GBYTE, ""]]
    for name, (w, size, note) in dr.STORAGE_REFERENCE.items():
        n = bps / w
        rows.append([name, w / 1e6, size / dr.GBYTE, n, math.ceil(n - 1e-9), math.ceil(n - 1e-9) * size / dr.GBYTE,
                     note])
    items += [_head("Alternatives"),
              _table(["Storage", "Write per device [MB/s]", "Size per device [GB]", "Devices needed",
                      "Rounded up", "Installed [GB]", "Note"], rows, info=True)]
    return items


def _via(project: Project, src: str, dst: str) -> list[str]:
    """The blocks a storage's playback goes through to a downlink (the first path found over data links)."""
    links = [l for l in dr._data_links(project) if dr.carries_data(l, project)]
    todo, seen = [[src]], {src}
    while todo:
        path = todo.pop(0)
        for l in links:
            if l["provider"] == path[-1] and l["dependent"] not in seen:
                if l["dependent"] == dst:
                    return [project.blocks[x].name for x in path[1:]] or ["direct"]
                seen.add(l["dependent"])
                todo.append(path + [l["dependent"]])
    return ["–"]


def _carries(payload: str, params: dict) -> str:
    if payload.startswith("stage:"):
        k = int(payload.split(":")[1]) if payload.split(":")[1].isdigit() else 0
        st = dr.stages(params)
        return f"after stage {k}" + (f" ({st[k - 1].get('name', '')})" if 0 < k <= len(st) else "")
    return payload


def _downlink(project: Project, b: dr.DataBlock, p: dict, margin: float) -> list[dict]:
    eff = dr._f(p, "dl_eff")
    items = [_head("Link")]
    if p.get("dl_mode") == "modcod":
        mod = str(p.get("dl_mod", "QPSK"))
        items += [
            _row("Symbol rate", dr._f(p, "dl_symrate") / 1e6, "Msym/s"),
            _row("Modulation", mod, note=f"{dr.MODULATIONS.get(mod, 2)} bits per symbol"),
            _row("Code rate", dr._f(p, "dl_code"), "", note="information bits per coded bit"),
            _row("Information rate", b.dl_info_rate / 1e6, "Mbit/s", "symbol rate x bits per symbol x code rate"),
        ]
    else:
        items.append(_row("Information rate", b.dl_info_rate / 1e6, "Mbit/s", note="after channel coding"))
    passes = p.get("dl_contacts") == "passes"
    contacts = ([_row("Passes per day", dr._f(p, "dl_passes"), "", note="over all ground stations"),
                 _row("Usable minutes per pass", dr._f(p, "dl_pass_min"), "min")] if passes else
                [_row("Share of the mission transmitting", b.contact_s / 864, "%",
                      "mission profile: states where it is On")])
    return items + [
        _row("Efficiency", eff * 100, "%", note="transfer frame headers, idle frames"),
        _row("Usable", b.dl_capacity / 1e6, "Mbit/s", "rate x efficiency"),
        _head("Now"),
        _row("Live data", b.dl_live / 1e6, "Mbit/s", "from processors / relays, sent first"),
        _row("Played back from storage", b.dl_playback / 1e6, "Mbit/s", "the capacity left"),
        _row("Live share", (b.util or 0) * 100, "%", "live / usable", status=_busy(b.util, margin),
             note="playback takes the rest, until the storage is empty"),
        _head("Contacts"),
        *contacts,
        _row("Contact time per day", b.contact_s / 60, "min",
             "passes x minutes per pass" if passes else "share x 24 h"),
        _row("Capacity per day", b.day_capacity / dr.GBYTE, "GB/day",
             "usable x contact time per day", note="what it can send; the storage's daily balance says what it does"),
    ]


def _config(b: dr.DataBlock, p: dict, margin: float) -> list[dict]:
    images = max(int(dr._f(p, "cfg_images")), 1)
    items = [_head("Bitstreams held"),
             _table(["FPGA", "Interface", "Bitstream [Mbit]", "Read rate [Mbit/s]", "Configuration time [s]"],
                    [[x["name"], x["standard"], x["bits"] / dr.MBIT, x["rate"] / 1e6,
                      x["time"] if x["time"] is not None else "–"] for x in b.cfg_for]),
             _row("Images", images, "", note="golden + update (+ spares)"),
             _row("Needed", b.cfg_need / dr.MBIT, "Mbit", "images x Σ bitstreams"),
             _row("Flash size", b.cfg_size / dr.MBIT, "Mbit"),
             _row("Used", (b.util or 0) * 100, "%", "needed / size", status=_busy(b.util, margin))]
    limit = dr._f(p, "cfg_max_s")
    if b.cfg_time is not None:
        items.append(_row("Configuration time", b.cfg_time, "s", "bitstream / (lane rate x lanes x efficiency)",
                          note=f"allowed {limit:g} s" if limit else "",
                          status=("error" if limit and b.cfg_time > limit else "ok" if limit else None)))
    return items


def _link(l: dr.DataLink, link: dict, src: dr.DataBlock | None, project: Project, margin: float) -> list[dict]:
    std = l.standard
    note = dr.LINK_STANDARDS.get(std, dr.LINK_STANDARDS["Custom"])[3]
    items = [_row("Interface", std, note=note)]
    if l.standby:
        items += [_row("Redundant (standby)", "carries nothing until the main fails"),
                  _row("Load if it takes over", l.failover_load / 1e6, "Mbit/s",
                       "what the active links between the same blocks carry"),
                  _row("Busy if it takes over", (l.failover_util or 0) * 100, "%", "that load / usable capacity",
                       status=_busy(l.failover_util, margin))]
    if std == dr.BLOCK_CHECKED:
        items += [_row("Carries", l.payload, note="raw = before compression"),
                  _row("Rate", l.rate / 1e6, "Mbit/s"), _row("", l.rate / 8e6, "MB/s"),
                  _row("Capacity", "checked on the memory / storage block")]
        return items
    lane, lanes = dr._f(link, "lane_rate"), max(int(dr._f(link, "lanes")), 1)
    eff = dr._f(link, "efficiency")
    if dr.is_ethernet(link):
        mtu, proto = dr._f(link, "eth_mtu"), str(link.get("eth_proto", "UDP/IPv4"))
        hdr = dr.ETH_PROTO_HEADERS.get(proto, 28)
        eff = dr.ethernet_efficiency(link)
        items += [
            _head("Ethernet framing"),
            _row("MTU", mtu, "bytes", note="1500 standard, 9000 jumbo"),
            _row("Protocol headers", hdr, "bytes", proto, note="UDP + IPv4 28, TCP + IPv4 40 (ACKs not counted)"),
            _row("Payload per frame", mtu - hdr, "bytes", "MTU − headers"),
            _row("On the wire per frame", mtu + dr.ETH_FRAME_OVERHEAD, "bytes",
                 "MTU + 38 (preamble 8, header 14, FCS 4, gap 12)"),
            _row("Frames per second", lane * lanes / 8 / (mtu + dr.ETH_FRAME_OVERHEAD), "frames/s",
                 "MAC rate / bytes per frame"),
            _head("Capacity"),
        ]
    items += [
        _row("Lane rate", lane / 1e6, "Mbit/s", note="line rate of one lane (SPI: clock; UART: baud; Ethernet: MAC)"),
        _row("Lanes", lanes, ""),
        _row("Line rate", lane * lanes / 1e6, "Mbit/s", "lane rate x lanes"),
        _row("Efficiency", eff * 100, "%", "payload per frame / on the wire" if dr.is_ethernet(link) else "",
             note="" if dr.is_ethernet(link) else "line code (8b/10b = 80 %), framing, protocol"),
        _row("Usable capacity", l.capacity / 1e6, "Mbit/s", "line rate x efficiency"),
        _row("", l.capacity / 8e6, "MB/s"),
    ]
    # pixel depth of what it carries: the provider's image channels, or the image data it passes on
    prov = project.blocks[l.provider]
    depths = [int(dr._f(c, "bits")) for c in (prov.params.get("data_channels") or [])
              if prov.get("data_role", "none") == "producer" and c.get("type", "image") == "image"]
    if not depths:
        res = dr._flow(project, project.settings.get("active_system_state") or None)[0]
        depths = [x.pixel_bits for x in res.get(l.provider, {}).get("streams_in", [])]
    depth = min(depths) if depths else 0
    if depth:
        items.append(_row("Pixel capacity", l.capacity / depth / 1e6, "Mpixel/s",
                          f"usable / {depth} bit per pixel ({l.capacity / depth / lanes / 1e6:.4g} per lane)"))
    data = l.rate - l.own_fwd
    back = l.back_rate + l.own_back
    if l.payload == "none":
        items.append(_row("Carries", "own traffic only", note="a control line: nothing from the data path"))
    else:
        items += [
            _row("Carries", _carries(l.payload, project.blocks[l.provider].params),
                 note="raw = what the provider receives; processed = after its last stage"),
            _row("Share of the stream", dr._f(link, "share") * 100, "%"),
            _row("Data path →", data / 1e6, "Mbit/s", "provider output x share"),
        ]
    fwd_set, back_set = max(dr._f(link, "own_fwd"), 0.0), max(dr._f(link, "own_back"), 0.0)
    if fwd_set or back_set:
        off = not (l.own_fwd or l.own_back)
        items += [
            _head("Own traffic (control, housekeeping)"),
            _row("Own traffic →", fwd_set / 1e3, "kbit/s", note=(
                "joins the data at the dependent" if link.get("own_join") else "ends at the dependent")),
            _row("Own traffic ←", back_set / 1e3, "kbit/s", note="commands / replies back to the provider"),
        ]
        if off:
            items.append(_row("Now", "not sent", note="only while both ends are On - one is Off in this state"))
    if l.back_rate:
        items.append(_row("Read back ←", l.back_rate / 1e6, "Mbit/s", "written x read-back share"))
    load = l.rate + back if l.half_duplex else max(l.rate, back)
    items += [
        _head("Load"),
        _row("Rate →", l.rate / 1e6, "Mbit/s", "data path + own traffic →" if l.own_fwd else ""),
        _row("", l.rate / 8e6, "MB/s"),
    ]
    if back:
        items += [
            _row("Rate ←", back / 1e6, "Mbit/s", "read back + own traffic ←" if l.back_rate and l.own_back else ""),
            _row("Duplex", "half" if l.half_duplex else "full",
                 note="both directions share the line" if l.half_duplex else "each direction has the capacity"),
            _row("Load", load / 1e6, "Mbit/s", "→ + ←" if l.half_duplex else "the busier direction"),
        ]
    if l.bus:
        items += [
            _row("Shared bus", l.bus, note=f"{l.bus_links} links take turns on it"),
            _row("Bus load", l.bus_rate / 1e6, "Mbit/s", "every link on the bus, both ways"),
            _row("Busy", (l.util or 0) * 100, "%", "bus load / usable capacity", status=_busy(l.util, margin)),
            _row("Headroom", (l.capacity - l.bus_rate) / 1e6, "Mbit/s"),
        ]
    else:
        items += [
            _row("Busy", (l.util or 0) * 100, "%", "load / usable capacity" if back else "rate / usable capacity",
                 status=_busy(l.util, margin)),
            _row("Headroom", (l.capacity - load) / 1e6, "Mbit/s"),
        ]
    items.append(_row("Mission average", l.mission_avg / 1e6, "Mbit/s", "→, over the mission profile"))
    return items
