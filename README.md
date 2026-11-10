# PowerTree

Python + Qt desktop tool for (1) steady-state power / heat estimation of an electronics power
architecture and (2) system reliability (MTBF) from component MTBF/FIT data.

```
uv sync                                    # install deps into .venv
uv run powertree                           # GUI  (File > Load example to start)
uv run powertree-cli examples/example_project.json --scenario max --ambient 70   # headless
uv run pytest tests                        # engine tests (no Qt needed)
```

## Using the GUI
* Drag parts from **Parts** onto the canvas (or double-click). Drag from a round port to another port to wire
  (output -> input; an input accepts one driver, loops are refused). Select + Delete removes.
* Select a block to edit it on the right (Iq, efficiency or efficiency curve, dropout, loads' typ/max current or
  power, theta_JA, MTBF/FIT, Ea, k-of-n redundancy ...). Results update live.
* Each block shows heat dissipated vs. power passed on, efficiency, Tj and a heat bar; each wire shows V / I / P.
* Results dock: per-block power table, reliability table + R(t) plot, issues list (click to jump to the block).
* Toolbar: typical/maximum load scenario, ambient temperature, mission time, Arrhenius derating on/off.

## Model
Block roles: **source** (outputs only) -> **regulator** (1 input, N outputs; each output switching or linear) /
**switch** (diode, load switch, ferrite) -> **load** (N input rails). Any block in the middle is both a load to the
stage above and a source to the stage below.

| Element | Equations |
|---|---|
| Switching output | `Iin = Vout*Iout / (eta(Iout) * Vin)` |
| Linear output | `Iin = Iout`, heat `(Vin-Vout)*Iout`; output sags to `Vin - dropout` (flagged) |
| Quiescent current | `+ Iq` on the input of every regulator/switch, heat `Vin*Iq` (shown separately) |
| Series switch | `Vout = Vin - Vdrop - I*Ron` |
| Heat / passed | `Pdiss = Pin - Pout`; loads: all of `Pin` is heat |
| Tj | `Tamb + Pdiss * theta_JA` |
| Reliability | lambda = 1/MTBF or FIT*1e-9; `AF = exp(Ea/k * (1/Tref - 1/Tj))`; series sum; k-of-n groups; loads' quantity |

Currents are solved by alternating voltage (downstream) and current (upstream) passes to convergence, so series
drops, constant-power loads and efficiency curves are handled. Energy balance is tested: total heat == source power.

## Limits to be aware of
* Steady state only (no transients, no inrush, no duty-cycled loads) and DC only; switching efficiency is a
  fraction (optionally an Iout-dependent curve) rather than a loss model.
* Reliability is a series parts-count prediction: any failure takes the system down (no dependency-aware
  failure propagation or repair). Constant failure rate.
* **Library values are placeholders.** Replace with datasheet / FIDES / Telcordia / MIL-HDBK-217 data.
  Add your own parts via `~/.powertree/library.json` (list of {key, category, label, kind, name, params, ports}).
* The GUI was written for PySide6 >= 6.5 (PyQt6 also imports through `gui/qt.py`) and has not yet been run.
