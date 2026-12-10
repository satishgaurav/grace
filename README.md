<p align="center"><img src="web/public/favicon.svg" width="88" alt="Grace logo"></p>

<h1 align="center">Grace</h1>

<p align="center"><em>Mother Tree for System Architecture</em></p>

Grace helps you check an electronics system before it is built. Draw its blocks - supplies, regulators,
FPGAs, sensors, memories, transmitters - and wire them up. Grace then answers three questions as you edit:

* **Power and heat** - how much power each block draws, where it turns into heat, how efficient the tree is
  and how hot each part runs.
* **Reliability** - how long the system is likely to last (MTBF, R(t)), which parts end the mission when they
  fail, and a full FMECA following ECSS-Q-ST-30.
* **Data rates** - whether every link, memory, storage device and downlink keeps up with the data your
  instruments produce, from the sensor to the ground.
* **The whole satellite** - every subsystem, assembly and part across electronics, mechanical, optics and
  thermal: the mass with margins, power, reliability and temperature margins of the spacecraft, through each
  development model from breadboard to flight.

**Try it now at [satishgaurav.com/grace](https://satishgaurav.com/grace)** - nothing to install. Your project
stays in your browser; Save writes it to a `.json` file on your computer.

![The power tree of the example: supply, regulators and loads, with power, heat and temperature on every block](docs/images/power.png)

## Getting started

1. Open Grace and click **Example** in the toolbar for a small power tree, **Data example** for an imaging
   payload's data path, or **Satellite example** for a whole spacecraft.
2. Drag parts from the **Parts** list on the left onto the canvas.
3. Wire them: drag from a block's output dot to another block's input dot.
4. Click a block to edit it on the right - voltages, currents, efficiency, part number, MTBF.
5. Read the results at the bottom. They update as you type: **Power & heat**, **Reliability**, **FMECA**,
   **Data** and **Issues** (anything out of range, overloaded or miswired).

**Save** / **Open** keep projects as `.json` files, and **CSV** / **Excel** export every results table.
Undo, copy, paste and duplicate work as you'd expect (Cmd/Ctrl+Z, C, V, D).

## What you can do

### Power and heat

Sources, regulators (switching, linear, multi-rail PMICs), load switches, diodes and loads, wired as on the
board. Each block shows what it draws and passes on, its heat and junction temperature; each wire shows
voltage, current and power. Switch between typical and maximum load, set the ambient temperature, and define
**system states** (standby, imaging, ...) so each mode is checked on its own. Redundant supplies, negative
rails and op-amp outputs that sink current are all handled.

### Reliability and FMECA

Give each part its MTBF or FIT (from the datasheet, FIDES, MIL-HDBK-217...). Grace adjusts them for
temperature and works out the system's MTBF and its chance of lasting the mission. It also shows which parts
matter most.

![Reliability results: loss-of-mission MTBF, each block's share and the R(t) curve over the mission](docs/images/reliability.png)

* **Severity**: mark what each failure costs - loss of mission, major or minor degradation. Grace carries it
  through the wiring, so a regulator feeding a non-essential section counts as non-essential too.
* **Redundancy**: parallel paths, hot and cold spares, k-of-n groups.
* **Failure modes**: a short pulls down a whole rail and can defeat redundancy - Grace follows it.
* **FMECA** worksheet with critical items and a criticality matrix, ready to export.

### Data-rate budget

Follow the data from the instrument to the ground: sensors and ADCs, the processing inside an FPGA
(compression, buffering, packetising), RAM buffers, NAND or eMMC storage, Ethernet to the on-board computer
and the downlink bands. Every link is checked against the interface you choose - SpaceWire, Ethernet, LVDS,
JESD204, SPI, CAN and many more.

![The Data view: an imager's sensor, FPGA functions, DDR4 and NAND, Ethernet PHYs, OBC and two downlinks](docs/images/data.png)

The **Data** view lays the system out around its processors, shows each FPGA's functions grouped by area
(data path, housekeeping, OBC communication), and flags anything over the margin. It tells you:

* whether the RAM buffer keeps up or overflows during a long imaging run,
* how much the storage fills each day against what the ground passes can download,
* the FPGA's pins, transceivers and logic,
* the control lines (SPI, UART, CAN) beside the data.

Rates show in Gbit/s or MB/s - your choice. A **Calculation sheet** shows every step of the sums.

### The whole satellite

Describe the spacecraft as a product tree: the satellite, its subsystems (payload, structure, power, on-board
computer, TT&C, AOCS, thermal ...), their assemblies and parts, down to the fasteners. Every item has its own
**diagram** of what it is made of: the satellite's shows its subsystems, double-click one to go inside, and
the bar on top shows where you are. Join items with **power, data, mechanical and thermal lines**; a line to
something outside the item you're in shows as a port on the left, so the telescope's diagram shows its focal
plane sending video to the data handling unit next door.

Give each item its quantity, material, mass, power, temperature limits and reliability - a failure rate, or a
chance of success for one-off events such as a hold-down release or a deployment - and say how many of its
units it needs (3 of 4 reaction wheels, hot or cold spares). The **Table** view lists the whole product tree
with its figures.

Each discipline models an item in its own way, in its own tab, and Grace passes what one works out to the
others:

* **Electrical**: an electronics unit's board - the power tree you draw there brings the unit its power and
  failure rates, and its supply is checked against the power line feeding it.
* **Thermal**: a lumped network of nodes (units, panels, radiators, mirrors) joined by conductive and radiative
  links. Grace solves it for the mission's hot and cold cases, heats each node with the power its units draw
  in that case's mode, and sizes the heaters. The temperatures go back to the product tree, where they are
  checked against each item's limits, and to the boards, whose failure rates are taken at them.
* **Mission**: the orbit, the hot and cold cases (sun, albedo, Earth IR, eclipse), and the operating modes -
  what is on in standby, imaging, downlink or safe mode, and for how much of the mission. The power budget
  averages over the modes, and the thermal cases take the modes that dissipate most and least.

![The satellite's diagram: subsystems joined by power, data, mechanical and thermal lines, each with its mass, power and reliability, and the budgets below](docs/images/satellite.png)

Grace adds it all up as you edit: mass with maturity and system margins against allocations, orbit-average
power, the chance the satellite lasts the mission and which parts are most likely to end it, and every
predicted temperature against its limits.

A satellite is built more than once - breadboard, engineering, qualification and flight models, each with
revisions. Grace keeps each **model** with its own product tree, boards and lines: freeze one and carry on in the next
revision, switch between them, and compare any two to see what changed and what it did to mass, power and
reliability. **Satellite example** (File menu) is a small Earth-observation satellite with a
Ritchey-Chrétien telescope, from its breadboard to its flight model. **2.4 m telescope example** is a large
one after the architecture of NASA's Roman Space Telescope, turned towards the Earth: a 2.4 m telescope held
warm by heaters, an 18-detector push-broom imager, a cryocooled infrared imager, a Ka-band downlink, seven
modes and a 23-node thermal network (placeholder figures, not the real observatory's).

### Bring your own design

* **Import KiCad** (toolbar): open a KiCad 6-10 project or netlist and Grace builds the power tree from the
  schematic - regulators, switches, loads and rail voltages - with a list of what to check.
* **Save your parts** to a library, for this project or for all of them.
* **Look up parts online** (when Grace runs on your own computer): paste part numbers and Grace reads the
  datasheets for their electrical and reliability data, each value with its source, for you to review.

## Run Grace on your own computer

You need [uv](https://docs.astral.sh/uv/) (Python) and [pnpm](https://pnpm.io) (to build the interface once):

```
git clone https://github.com/satishgaurav/grace.git
cd grace
uv sync
cd web && pnpm install && pnpm exec vp build && cd ..
uv run grace                 # opens Grace in your browser
uv run grace board.kicad_pro # ... straight into a KiCad design
```

On your own computer you also get:

* the online part lookup (it needs an Anthropic API key),
* an **Open in Grace** button inside KiCad (`uv run grace-kicad install`),
* a command line for batch runs (`uv run grace-cli project.json --export results.xlsx`).

## Good to know

* Grace looks at **steady state**: average power and data rates, not start-up surges or bursts.
* Reliability is a **parts-count prediction** with constant failure rates. It is only as good as the numbers
  you give it - the built-in parts carry placeholder values, so replace them with your own.
* The public site has no login and keeps nothing for you: projects stay in your browser, parts saved to its
  library are gone when it restarts, and the online part lookup is off.

## Learn more

The **[reference](docs/REFERENCE.md)** describes every feature in detail: the equations, the severity rules,
every data-rate setting, the limits, how to develop Grace and how to host it yourself.

## Why "Grace"

Grace was called PowerTree until December 2026. That name was common and said only what the tool did on its
first day. Grace is named in honour of Grace Hopper, mathematician and computer scientist, who made computers
easier for people to understand. The tree in the logo is the "mother tree": one trunk feeding every branch -
power, reliability and data.

The last PowerTree version stays online at
[satishgaurav.com/tool/powertree](https://satishgaurav.com/tool/powertree). PowerTree project files open in
Grace as they are.

## Licence

Apache License 2.0 - see [LICENSE](LICENSE) and [NOTICE](NOTICE). Releases up to 0.2.0 were published under
the MIT licence and stay available under it.
