# Grace reference

The full reference for Grace: how to install and develop it, every feature, the model and its equations,
and the limits. New to Grace? Start with the [README](../README.md).

Grace covers (1) steady-state power / heat estimation of an electronics power architecture,
(2) system reliability (MTBF, ECSS-Q-ST-30 severity levels, FMECA) from component MTBF/FIT data and
(3) the data-rate budget: link, RAM, external memory and storage throughput and capacity and (4) the whole
satellite: its product tree across disciplines, mass / power / reliability / temperature roll-ups and its
development models (BBM, EM, QM, FM ...) with their revisions.
The app runs in the browser (React + React Flow, built with Vite+) on a local or hosted FastAPI server that
runs the Python engine; there is also a CLI. (The Qt desktop app was retired in 0.2.0 - see
[Changes in 0.2.0](#changes-in-020).)

```
uv sync                                    # install deps into .venv
cd web && vp install && vp build && cd ..  # build the UI once (and after UI changes)
uv run grace                           # start the server if needed and open the app in the browser
uv run grace board.json                # ... with a project, or a KiCad .kicad_pro/.kicad_sch/.net/.xml
uv run grace-cli examples/example_project.json --scenario max --ambient 70   # headless
uv run grace-cli board.json --export results.xlsx                           # results as Excel/CSV
uv run pytest tests                        # engine tests
```

## Web app

The browser UI in `web/` (React 19, TypeScript, React Flow, TanStack Query/Table, Radix UI, Tailwind,
ECharts; toolchain: Vite+) talks to `grace.server` (FastAPI), which runs the engine. The project lives in
the browser (autosaved locally; Open/Save use the project `.json`) and is sent to the server for every
analysis; part libraries and the Anthropic key for part lookup stay on the server.

`uv run grace [file]` uses the server already running on port 8765 or starts one in the background
(`--port` for another), then opens the app. A file given to it - a project, or a KiCad project, schematic or
netlist, imported first - opens straight away: it is handed to the server once and the browser picks it up from
the `?open=` link. This is also how the KiCad launchers open a design (see below).

Development (two terminals):

```
uv sync
uv run grace-web --reload          # API on http://127.0.0.1:8765
cd web && vp install && vp dev         # UI with hot reload; /api is proxied to the server
```

**About** (toolbar, web app): Grace's version, the server's version and Python, a link to the source, and
every open-source package used - web app, build/test tools (incl. what Vite+ bundles) and the Python server and
engine - with its version, licence and project link. The lists are read from the installed packages (npm ones
when the UI is built, Python ones by `/api/about`), so they stay current.

**Arrange (web app)**: the toolbar floating at the top of the canvas aligns blocks (left / centre / right edges,
top / middle / bottom) to their bounding box, or distributes them with equal gaps horizontally or vertically
(first and last block stay put; overlapping blocks are spread 20 px apart). It acts on the selection, or on every
block when nothing is selected - its label says which. Each action is one undo step.

**Keyboard (web app)**: Cmd/Ctrl+C / X / V copy, cut and paste the selected blocks with the wires between them
(pasted copies get new names, are offset and selected; a fully copied redundancy group is grouped again),
Cmd/Ctrl+D duplicates, Cmd/Ctrl+Z / Shift+Z undo / redo, Cmd/Ctrl+S / Shift+S save / save as, Delete removes.
In text fields these keys keep their normal text behaviour.

**Section metrics**: select several blocks (drag a box on the canvas, or Shift/Cmd-click) and the right panel
shows that section on its own - power in (and its share of the system's input), power passed on and used by
loads inside, heat and its share of system heat, section efficiency, Iq loss, the hottest block and the smallest
margin below Tj max, the rails crossing into and out of the section, its loss-of-mission MTBF / FIT / R(mission)
and share of the system's failure rate, critical items, its issues, and a per-block table - above the controls
that set State / severity for all selected blocks.

Checks: `cd web && vp check && vp test` (format, lint, type-check, unit tests) and `uv run pytest`.

Production: `cd web && vp build`, then `uv run grace-web --host 0.0.0.0 --port 8080` serves the API
and the built UI from one process. Or as a container (two-stage `Dockerfile`: Node builds the UI, a slim
Python image runs the server):

```
docker build -t grace .
docker run -p 8080:8080 -v grace-data:/data -e ANTHROPIC_API_KEY=... grace
```

Environment: `GRACE_LIBRARY_DIR` (part library folder; `/data/library` in the container),
`GRACE_WEB_DIST` (built UI), `GRACE_LOOKUP=0` (turn the paid online part lookup off),
`ANTHROPIC_API_KEY`. The server has no login of its own - put a hosted instance behind your platform's
authentication or an authenticating proxy, or anyone who can reach it can use (and pay for) part lookup
and edit the shared global part library.

## Using the app
* Drag parts from the **Parts** palette onto the canvas. Drag from an output port to an input port to wire
  them. Select + Delete removes; box-select (drag on empty canvas) or Shift/Cmd-click selects several.
  The toolbar's view buttons hide/show the parts palette, results, properties, minimap and the Arrange toolbar.
* Select a block to edit it on the right: component (manufacturer, part number, datasheet link), **State**
  (On/Idle/Off), Iq, efficiency, dropout, loads' typ/max/idle current or power, theta_JA, MTBF (h or Mh)/FIT
  with its reference temperature and a data-source note, Ea, k-of-n redundancy, failure modes (FMEA), and
  on a regulator/switch's VIN or a load's rail a multi-source redundancy mode; its ports/rails are edited in
  the same panel. A source is **controlled** (fixed Voltage) or **uncontrolled** (an unregulated bus given as
  a Min/Typ/Max range). Results update live. *Reset size* puts a resized block back to the default size.
* Select a wire feeding a redundant port to edit its priority (standby modes) or share weight (shared mode).
* **Set state / severity for many blocks**: with 2+ blocks selected, the right panel sets their base State and
  per-system-state overrides, and their failure severity, in one go (*(mixed)* where they differ).
* **Part number on the block**: a block with a Part number shows it in its header (toggle in the toolbar).
* **System states** (operating modes, e.g. STANDBY/IMAGING): define them in the toolbar and pick the active one
  (or "Base"); only blocks that differ between modes need a per-state override. CLI: `--system-state NAME`.
* Each block shows heat vs. power passed on, efficiency, Tj and a heat bar (dimmed when Off/Idle); each wire
  shows V / I / P.
* Results (bottom): power table, reliability table with the R(t) chart, FMECA, data rates and issues.
* Toolbar settings: typical/maximum load scenario, **source voltage corner** (Min/Typical/Max, for uncontrolled
  sources), ambient temperature, mission time (hours or years, 1 y = 8760 h), Arrhenius derating on/off.
  The power and loss-of-mission reliability summary stays visible at the right.
* **Export** (toolbar *CSV* / *Excel*): every results table - Power, Connections, Reliability, FMECA, Data links/blocks, Issues - as
  one CSV file or an Excel workbook with a sheet per table. CLI: `grace-cli board.json --export FILE`.
* **Shared reliability data per part number**: blocks with the same Part number share their MTBF/FIT value,
  unit, data source, reference temperature, Ea and failure modes - edit them on one block and the others
  follow. Tick *Override shared part data* on a block to give it its own values.
* **Import a KiCad schematic** (toolbar *Import KiCad*: a `.kicad_pro` with its `.kicad_sch` files, a `.zip` of
  the project folder, or KiCad's `.net`/`.xml` netlist; KiCad 6-10): builds the power tree from the design - no
  KiCad install needed. It follows the sheet hierarchy and wiring, then finds regulators (power_out pins, or a
  SW/PH/LX switch node reaching a rail through an inductor), load switches / eFuses, series and ORing diodes,
  op-amp-buffered rails, and every IC drawing power as a load (one input per rail); inductors, ferrites, fuses,
  fitted jumpers and resistors under 1 ohm (shunts, 0R links) pass a rail through. Rails nobody drives become
  sources (a connector, or flagged). Voltages come from rail names (3V3, 1V8, -2V7, 2.15V) or, for
  LT3042/45/93/94 SET-pin LDOs, from the SET resistor; other adjustable regulators get their feedback ratio in
  the report. Part numbers come from the MPN field (or Value); a saved library part with the same number fills
  in its data. A report lists what to check (unknown voltages, undriven rails - with likely label mismatches -
  multiple drivers, loads without currents) and can send the part numbers without data to the online lookup.
  CLI: `uv run grace-import board.kicad_pro -o board.json`; or `uv run grace board.kicad_pro` to open it.
* **From inside KiCad** (KiCad 8-10) - both run `python -m grace` from this folder's `.venv`, which imports
  the design and opens it in the browser (starting the server if needed):
  * PCB editor: `uv run grace-kicad install` adds an *Open in Grace* toolbar button (action plugin
    in `~/Documents/KiCad/<version>/scripting/plugins`); it opens the board's project in Grace.
    `uv run grace-kicad uninstall` removes it. Re-run `install` after moving this folder.
  * Schematic editor (no plugin buttons before KiCad 11): Tools > Generate BOM (*Generate Legacy BOM…*) >
    "+" > `kicad_plugin/grace_bom.py`. Running it hands KiCad's own netlist to Grace.
* **Look up parts online** (toolbar *Look up parts*): paste part numbers or datasheet URLs, one per line
  (or "PART URL"). Claude (`claude-opus-5-5`, with Anthropic's server-side web search/fetch) reads the
  manufacturer's datasheet and reliability data and returns kind, rails and voltages, Iq, efficiency, dropout,
  θJA, MTBF/FIT with its reference temperature, confidence level and method, and failure modes when a source
  gives them - each value with a source URL and quote. Results are shown for review (with a "check" list:
  adjustable outputs, missing reference temperature, ...) and only the ones you tick are saved, to the global
  or project library. Missing values are left at the tool's defaults, never guessed. Each part takes ~1-3 min;
  the estimated cost is shown per part. Needs Anthropic API credentials on the server: `ANTHROPIC_API_KEY`, or
  `ant auth login`. Batch from the command line: `uv run grace-parts LT3045 TPS7H4003 --json parts.json`.

## Model
Block roles: **source** (outputs only) -> **regulator** (1 input, N outputs; each output switching, linear or push-pull) /
**switch** (diode, load switch, ferrite) -> **load** (N input rails). Any block in the middle is both a load to the
stage above and a source to the stage below.

| Element | Equations |
|---|---|
| Switching output | `Iin = \|Vout\|*Iout / (eta(Iout) * \|Vin\|)` |
| Linear output | `Iin = Iout`, heat `(\|Vin\|-\|Vout\|)*Iout`; output sags toward 0 when headroom is short (flagged) |
| Push-pull output (op-amp, VTT) | sourcing: as linear; sinking (`Iout < 0`): nothing from Vin, heat `\|Vout\|*\|Iout\|` to ground |
| Quiescent current | `+ Iq` on the input of every regulator/switch, heat `\|Vin\|*Iq` (shown separately) |
| Series switch | `Vout = Vin - Vdrop - I*Ron` (or `Vin + Vdrop + I*Ron` on a negative rail) |
| Heat / passed | `Pdiss = Pin - Pout`; loads: all of `Pin` is heat |
| Tj | `Tamb + Pdiss * theta_JA` |
| Reliability | lambda = 1/MTBF (h or Mh) or FIT*1e-9; `AF = exp(Ea/k * (1/Tref - 1/Tj))`; series sum; k-of-n groups; loads' quantity |

**Failure severity (ECSS-Q-ST-30C)**: not every block's failure ends the mission - e.g. losing an MS-only
sensor rail degrades the instrument while the PAN section keeps working. Each block has a *Failure severity*
(Reliability group, or set it on many blocks at once from a multi-selection) using the Table 5-1 categories:
1 Catastrophic (its failure propagates), 2 Critical (loss of mission), 3 Major and 4 Minor mission degradation.
* **Auto** (default) takes the worst level of what the block feeds (ECSS 5.4.1f), so marking the rail
  regulators of a non-essential section level 3 is enough - a pre-regulator feeding only them becomes level 3
  too. A block feeding nothing is level 2, so existing projects keep their previous numbers.
* An explicit level is raised when the block is the input of a more severe regulator/switch/single-rail load
  (losing it takes that block out); the Note column says so. Supply loss to a level-1 block counts as level 2.
* The headline **loss-of-mission** MTBF/R(t) counts severity 1-2 blocks only; *no major degradation* (1-3)
  and *full capability* (all blocks) are shown below it when they differ (ECSS 5.3.1b success levels).
* Severity ignores redundancy (ECSS 5.3.2b); the Severity column adds **SP** (single point) or **R**
  (redundant), and ⚠ marks **dependability critical items** - single point with severity 1-3, or any
  severity 1 (ECSS 6.5a). CSV/Excel exports carry the severity, the critical-item flag and all success levels.

**Requirement, switch-over and derating** (top of the Reliability tab, saved in the project):
* *Requirement R ≥* - the loss-of-mission R(mission) the design must meet; the result and the headline bar
  show whether it does, and the exports carry a REQUIREMENT row.
* *Dormant rate* - the failure rate of an unpowered part as a share of its reference rate (default 10 %):
  while it is off in the mission profile, and while a cold spare waits to be switched in (a spare that fails
  waiting is skipped). Cold standby is then solved exactly over the states (unit running, spares still
  alive); 0 gives the textbook formula where spares can't fail.
* *Switch-over success* - the probability that switching to a standby supply or branch works (sensing and
  switching failures). Cold standby: R = sum over j of p^j (S_j+1(t) - S_j(t)), S_j the survival of the first
  j units in turn; hot standby: R1 + p (1-R1) R2 + ... . A standby redundancy group can set its own figure.
* *Derating* (design rule, e.g. ECSS-Q-ST-30-11) - a warning in Issues when a block runs hotter than *Tj ≤*
  (default 110 °C) or a current is above *I ≤* (default 75 %) of its rating (port or block Imax). 0 turns a
  check off.

**Mission profile** (Reliability tab, with system states defined): the share of the mission spent in each
system state, Base included (normalised, so they needn't add to 100). The design is analysed in every state;
a block's failure rate is the time-weighted mix of its rate at that state's junction temperature while it is
on or idle, and a *dormant rate* (default 10 % of its reference rate, no thermal acceleration) while it is
off. The Note column says how much of the mission a block operates. With no shares set, the whole mission is
spent in the active state, as before.

**FMECA worksheet**: a block's *Function* (Component section) and, per failure mode, *Failure cause*,
*Local effect*, *Compensating provisions* and *Remarks* (under *FMECA worksheet* in the mode) fill the
ECSS-Q-ST-30-02 worksheet columns of the FMECA table and the CSV/Excel export. The FMECA tab can show
*critical items only* and a *criticality matrix* (severity number × probability number, red where
CN = SN × PN ≥ 6); clicking a cell lists its failure modes.

**Redundancy groups (parallel paths)**: when whole chains back each other up - e.g. two motor drives
(load switch -> driver -> motor + encoder), either of which can do the job - select both chains in the web app;
the right panel shows the branches found from the wiring (blocks wired to each other form one branch). Choose
how many must work (1 of 2, 2 of 3, ...) and the mode - *active* (all run, and age, the whole time) or *standby*
(a spare is switched in when the running branch fails) - and *Make redundancy group*. A branch works while all
its blocks do; the group works while k branches do (active: exact k-of-n over the branches' R(t), different
branches allowed; standby: the cold-standby formula). Anything outside the group that the branches share (their
supply) stays in series, and propagating failure modes (shorts) still defeat the redundancy. Members are shown
as `R` (not single points) and the group as an outline on the canvas with its R(mission); groups are saved in
the project file (`redundancy_groups`). A block
can be in one group only, and a partly selected group counts in series in the section figures.

**FMEA / FMECA and failure propagation (ECSS-Q-ST-30C 6.4.2.2)**: a part doesn't only fail "open". In a
block's Reliability section, *Failure modes (FMEA)* splits its failure rate over modes (shares from e.g.
FMD-2016 or the manufacturer), each with an effect and its detection / compensating provisions:
* **loss of output** - the block's own severity; redundancy (k-of-n, source groups) can mask it.
* **short on input rail / short on output rail** - collapses that whole rail (every supplier and consumer
  wired to it) and climbs upstream through any regulator/switch that doesn't *contain downstream shorts*
  (Electrical section: on by default for regulators - current limit/foldback - off for switches, since a
  plain load switch or ORing diode passes a short straight to its input; sources always stop it).
* **overvoltage on output** - damages every consumer on the output rail (passed on through switches),
  multi-rail loads included.
* **degraded** - the severity you give the mode.

A mode's severity is the worst of the block's own loss and what it takes out, found from the wiring; it's
counted at that level in the success figures and, being one event, **defeats redundancy** (a shorted leg of
a hot-shared pair pulls the shared rail down for both). Shares left below 100 % are loss of output; no modes
at all = one *loss of function* mode, so existing projects are unchanged. Failure modes are part data, so
blocks with the same Part number share them.

The **FMECA** results tab (and CLI `--fmeca`, CSV/Excel *FMECA* section/sheet) lists every mode: share, mode
FIT, end effect, severity (SP/R), probability over the mission, probability number PN, criticality number
CN = SN × PN and the critical-item flag (severity 1, single point with severity 1-3, CN ≥ 6, or failure
propagation - ECSS-Q-ST-30C 6.5a). SN is 4..1 for severity 1..4 and PN is 4 (P > 1e-1), 3 (> 1e-3),
2 (> 1e-5) or 1 per ECSS-Q-ST-30-02 - that standard isn't in `standards/`, so check these bands against it.

**Signal links (non-power dependencies)**: a block can need another one without drawing power from it - a
sensor and its oscillator, an ADC and its voltage reference, an enable or reset from a supervisor, a control or
data link. Draw a link from the provider's bottom ◆ to the top ◆ of the block that needs it (dashed violet,
right-angled), or use *+ Needs a signal from…* in the block's *Signal links* section; select a link to give it a
label (CLK, REF, EN) or remove it. A link means: if the provider fails, the dependent loses its function.
* An *auto* provider takes the dependent's severity, like a supplier does (an oscillator clocking a level-3
  sensor is level 3, not loss of mission); an explicit lower severity is raised, with the reason in the Note.
* Losing a block takes out a chain: what it powers or signals, then what those power or signal, and so on,
  until a redundant supply takes over. Its loss-of-output FMECA line lists it ("loss of MCU; takes out LOAD_SW →
  NAND (VCC)"), a load that loses only some of its rails shows which, and the Reliability section of a selected
  block shows the same chain with the severity that follows from it. A lost signal does not defeat redundancy the
  way a short does, and shorts still travel only along power wires.
* Link only what really stops working: a NAND that stores the FPGA's data is not a dependency of the FPGA if the
  FPGA keeps running without it - give the NAND its own severity (e.g. 3, loss of data storage) instead.
* A severity you set on a block feeding one rail of a multi-rail load is kept (losing that rail may only degrade
  the load, like one channel of an instrument), with a note asking you to check it.
* Redundancy groups: blocks joined by a link count as one branch, so each sensor's own oscillator belongs to its
  branch; a clock shared by both branches stays a single point in series.
* No current flows on a link, so the power analysis is unchanged. Links are saved in the project file
  (`signal_links`), copied with copy/paste, and removed with either block.
* A link covers "loses its function". Partial effects (a drifting clock degrading the sensor) still go through the
  provider's failure modes with a severity you set.
* **From a KiCad import**: the importer looks for clock, reference, enable and reset nets (by pin or net name, or
  an oscillator's output) that run from one block's output to another block's input - directly, through a
  series resistor up to 100 ohm or through an AC-coupling capacitor. It doesn't add them: after opening, a
  *Signal links found in the schematic* list lets you tick the real ones and add them (undoable). Close it to
  decide later - they stay with the project (`link_suggestions`) and *review…* under the panel's empty
  selection reopens it. Data buses and nets with several drivers are not suggested.

**Negative-voltage rails** (inverting charge pumps, negative LDOs like the LT3094, negative load
rails) are supported directly - just enter a negative Voltage/Vout/Vnom. A regulator's own output
polarity is read from its Vout's sign, so one block can be an inverting charge pump (positive Vin,
switching, negative Vout) or a negative LDO (negative Vin, linear, negative Vout) with no separate
"polarity" setting. Power/heat are always reported as positive magnitudes regardless of rail
polarity; dropout/headroom sag moves the output *toward* 0 (reducing magnitude) on either polarity.

Currents are solved by alternating voltage (downstream) and current (upstream) passes to convergence, so series
drops, constant-power loads and efficiency curves are handled. Energy balance is tested: total heat == source power.

### Block state: On / Idle / Off
Every block has a **State**. Off removes it from the power flow entirely (zero current/heat, as if
disconnected - any rail it was driving shows as unpowered downstream). Idle uses a separate Idle current/power
value (loads) or Idle quiescent current (regulators/switches) instead of the typ/max scenario value, for modelling
sleep/power-gated parts without deleting them.

### Redundant sources
A regulator/switch's VIN or a load's rail normally accepts exactly one driver. Setting its **redundancy mode**
away from `single` allows 2+ sources to feed it, combined per connection `priority`/`share` (edit these by
selecting the wire):
* **cold standby** / **hot standby** - exactly one live source (lowest `priority`) supplies all the current;
  the rest carry none. Reliability differs between the two: hot standby's backup is treated as continuously
  energized/stressed for the whole mission (active-parallel, "at least one survives" - same math as shared);
  cold standby's backup is assumed unstressed until switched in, so it gets the standby-redundancy
  (hypoexponential/Erlang) formula instead, which gives it a longer MTBF for the same parts.
* **hot shared** - all live sources share the current proportionally to `share` (equal `share` = even split);
  reliability uses the same active-parallel formula as hot standby.

A source group's MTBF contribution to the headline system figure is computed from its exact `R(t)`
(numerically integrated); the per-block table shows each member's FIT/share for reference, but that per-row
number is an approximation (see Limits).

### Op-amps: outputs that source and sink
A regulator output of Type **push-pull** is an op-amp or VTT buffer: linear when it sources current, and it can
also *sink* current pushed into its output. The *Op-amps* palette group has a generic op-amp buffer, a rail
splitter (virtual ground) and a DDR VTT termination regulator; set *Sink limit* for the most it may sink.
* A load rail's Typical/Maximum/Idle can be **negative**: the device returns that current into the rail.
  *Termination network (VDDQ to VTT)* in *Loads* is the usual case - it draws from VDDQ and pushes the same
  current into VTT, and its own heat is the difference.
* The rail's current is the sum of what its loads draw, so a VTT rail with some lines high and some low nets
  out; edges show a negative current where it flows back.
* A sunk current goes to ground through the buffer: nothing is taken from its input, all of it is heat in the
  buffer (the block shows *Sinks ... W*), and its efficiency is left blank.
* Sinking current into a switching or linear output is an error (they can only source); current back into a
  source is a warning (a battery being charged, say). A sink current above *Sink limit* is an error.
* Single-supply only: a sunk current goes to ground, not to a negative supply rail.

### Controlled vs. uncontrolled sources
A source's **Regulation** is `controlled` (always outputs its Voltage, e.g. a regulated rail) or
`uncontrolled` (an unregulated bus given as Voltage min/typ/max, e.g. a 28 V bus specified 22-38 V). An
uncontrolled source outputs whichever corner the toolbar's **Source voltage** control (or the CLI's
`--source-corner`) is set to; controlled sources are unaffected. Run the analysis once per corner you care
about (same way the existing Typical/Maximum load scenario already works) to check a regulator's `Vin
min/max` and headroom across the whole unregulated range.

## Data-rate budget
How fast data is made, how it is buffered, compressed, stored and downlinked, and whether every link, RAM,
memory, storage device and downlink keeps up - for any instrument: line scanners, frame cameras, ADC/SDR/radar
streams and fixed-rate telemetry, in any combination. Two worked examples (Data tab, or toolbar *Data
example*): a push-broom imager (a TDI sensor at 450 km / 0.5 m GSD over 20 x 2 Gbit/s 8b/10b lanes into an
FPGA, raw pixels through a x16 DDR4-2400, 1.5:1 compression into three NV-DDR3 SLC NAND devices - its numbers
match the CIS125 sizing workbook: 1937 MB/s, link 48 % busy, DDR4 96 %, NAND 516 / 168 MB/s per device), and
a small satellite (a frame camera over Camera Link and a two-channel SDR over JESD204B into a Zynq UltraScale+
with LPDDR4, 2:1 compression and packetisation into two eMMC devices, played back over an X-band downlink
during ground contacts).

* **Data role** (properties panel, *Data*, on a load):
  * *producer* - a sensor or instrument, with channels of four kinds: *line scan* (pixels x rows read out -
    TDI sections, bands - x bits at the line rate, ÷ a factor per channel; the line rate fixed or from the orbit:
    ground speed sqrt(g Re⁴ / (Re + h)³) / GSD), *frame* (width x height x bits at a frame rate), *samples*
    (ADC / SDR / radar: channels x bits at a sample rate) and *fixed* rate (telemetry, housekeeping). Each
    channel can add a packet overhead (headers, framing, timestamps).
  * *processor* - an FPGA or MCU with a **pipeline**: any number of stages in order, each one dropping a share
    (*discard*: dummy / filler pixels, overscan, headers - the imager example drops CIS125's 5 dummy pixels per
    416-pixel segment), dividing by a ratio (*reduce*: compression, binning, decimation, products) or adding a
    share (*add*: packetisation, CCSDS headers, ECC), with a throughput and RAM per core (cores needed are
    counted). A data link out of it can carry its input (*raw*), its output (*processed*) or the data after any
    stage. In the Data view the block shows the stages with the rate after each, and its controllers: a memory
    controller per memory, a NAND controller per NAND interface (or the number set), an eMMC/SSD host per
    device, an interface core per link. Its *Buffers* (in lines, frames or milliseconds of an incoming channel,
    or kbit/Mbit, x copies) are each rounded up to
    whole RAM blocks (UltraRAM 288 kbit, BRAM 36, LSRAM 20) and checked against its *Internal RAM*; *external*
    buffers go to the memory it sends raw data to. A compressor throughput per core gives the cores needed
    (and their RAM).
  * *memory* - external RAM (DDR3/4/5, LPDDR4/4X/5, QDR-II+/IV, SDRAM, SRAM, HyperRAM, MRAM; picking one fills
    in typical values): usable bandwidth = MT/s x width x efficiency x pixel packing (whole pixels per
    width x burst bits: DDR4 x16 BL8 = 10 x 12-bit pixels in 128 bits); demand = data in x accesses per byte
    (2 = written and read back on one bus, 1 for QDR's separate ports). Capacity vs. the external buffers.
  * *storage* - NAND, eMMC, SSD: write speed per device (NAND: from the NV-DDR/NV-DDR2/NV-DDR3/Toggle interface
    rate, page + spare + command bytes and the page program time, with LUNs interleaved per interface -
    typical and at end of life), devices = the block's Quantity, devices needed, time to fill, the longest
    run, full-capacity writes over the mission vs. its P/E endurance, and the **daily balance**: data written
    per day vs. played back per day (mission profile), so whether the backlog grows and when it is full.
    Playback shares the devices with writing (*Read speed per device*; NAND: its interface rate).
  * *downlink* - a transmitter: information rate (entered, or symbol rate x bits per symbol - BPSK to 64APSK -
    x code rate) x framing efficiency. While it is On it takes live data first and plays back the storage
    feeding it with the capacity left. Contact time per day comes from the mission profile (states where it is
    On) or from *passes*: passes per day x usable minutes per pass; the storage's daily balance uses it.
* **Data links**: draw a signal link (bottom ◆ to top ◆) and tick *Data link*. Pick the interface -
  SpaceWire, SpaceFibre, CAN 2.0 / FD, UART, RS-422/485, SPI, I2C, MIL-STD-1553B, Ethernet 10M (T1S) / 100M /
  1G / 2.5G / 10G / 25G / 100G (efficiency worked out from the protocol - UDP, TCP or raw - and the MTU, 1500
  or 9000 jumbo: (MTU − headers) / (MTU + 38 bytes of preamble, header, FCS and gap)),
  LVDS, Camera Link, CoaXPress, JESD204B / C, MIPI CSI-2, WizardLink / TLK2711, USB 2.0 / 3.x, SERDES 8b/10b
  or 64b/66b, PCIe, a parallel bus, *Memory / NAND bus* (checked on the memory/storage block) or Custom -
  and its lane rate, lanes and efficiency (line code, framing, protocol) are filled in; edit them to suit.
  Usable capacity = lane rate x lanes x efficiency. A link carries the provider's output (after compression)
  or, with *Carries: raw*, what it receives (*auto*: raw into a memory), times its *Share of the stream*.
  A data link is still a signal link: the dependent loses its function when the provider fails.
* **Data view** (canvas, top left: Both / Power / Signal / **Data**): the data path on its own. Blocks off it
  fade; each data block shows its figures instead of power - a producer its channels and line rate, a
  processor in → out, compression, internal RAM, transceivers and I/O, a memory its bandwidth and buffers, a
  storage its write load (typical and end of life), time to fill and mission wear - with bars that turn amber
  above the margin and red over capacity. Links drawn here are data links. The properties panel shows only the
  data settings, and the results switch to the Data tab.
* **Calculation sheet** (Data view toolbar, the Data tab, or *Show the calculation step by step* on a block or
  link): every step of the budget, workbook style - Description | Value | Units | How | Comment, section by
  section: summary and findings; orbit and mission (ground speed, orbital period, swath, imaging time); each
  producer's channels; each processor's throughput, processing clock, compressor cores, buffer table rounded
  to RAM blocks, I/O and transceiver budget and the **FPGA candidates** (PolarFire, PolarFire SoC, Kintex
  UltraScale/UltraScale+ incl. XQRKU060, Virtex UltraScale+, Zynq UltraScale+, RT PolarFire: RAM, UltraRAM,
  transceivers, I/O, days between configuration and UltraRAM upsets at the SEU rates set in the Data tab -
  default the workbook's GEO figures; enter your orbit's) checked against the design; each memory's interface, pixel packing,
  bandwidth, capacity and the other memory standards for the same load; each storage's NAND page timing
  (typical and end of life), devices needed, capacity, longest run, mission wear and eMMC / M.2 SSD
  alternatives; each link's capacity, pixel capacity and load. The Excel/CSV export includes it.
* **Processor I/O budget** (FPGA_Connection): a data link's pins at the FPGA come from its interface -
  SpaceWire 4 LVDS pairs, CAN 3, UART 2, SPI clock + select + data lines, SERDES/SpaceFibre/PCIe one
  transceiver per lane, a DDR bus its DQ + DQS/DM + 28 address/command pins, NAND 20 pins per interface per
  device - plus *Other I/O used* (sensor control, sequencing, monitoring). Picking an *FPGA (catalogue)* fills in
  its RAM, block size, transceivers and I/O; a *Processing clock* x *Datapath width* checks the pixel datapath.
* **Results**: each data link shows its rate and how busy it is on the canvas (amber above the margin, red over
  capacity). The *Data* tab lists links and blocks and sets the margin (warn above 80 % busy by default) and
  the *Longest run* the storage must hold. Rates are for the active system state - a block that isn't On makes
  and passes no data - and mission averages / storage wear use the mission profile (Reliability tab).
* Units: each rate, size, sample rate and clock can be entered in the unit you have it in - bit/s, kbit/s,
  Mbit/s, Gbit/s, Tbit/s or B/s ... TB/s; kbit ... Tbit or kB ... TB; S/s ... GS/s; Hz ... GHz - picked beside
  the value (the project keeps the value in base units, and remembers the unit chosen). Rates are decimal
  (Mbit/s = 10⁶ bit/s, MB/s = 10⁶ B/s); RAM and storage sizes binary (1 Mbit = 1024² bit, 1 GB = 1024³ B), as
  FPGA, DRAM and NAND datasheets quote them.
  *Rates in* on the Data tab sets how results read everywhere on the page (canvas labels, tables, findings,
  data paths): *Auto* shows links and downlinks in bit/s (as networks quote them) and memory / storage in B/s
  (as storage and computers quote them); *bit/s* or *B/s* shows them all in one. It is saved with the project.
* **Functions inside a processor** (Data view): an FPGA's functions - a RAM or NAND controller, an interface
  (*pass*), preprocessing that drops dummy / filler data (*discard*), compression or binning (*reduce*),
  packetisation (*add*) - each with its throughput per instance and the instances fitted (load checked against
  them). On the Data view the processor is a box holding them: draw a route from one function's right square to
  another's left square, or a link between a function and a block outside (a sensor into a function, a function
  into a NAND, a RAM written by one function and read back into another). Several routes or links out of one
  function copy its data, or split it with a share each (50 % to NAND1, 50 % to NAND2); parallel paths join where
  routes meet. Without routes, the functions run in a chain in list order (older projects keep working); with
  routes, data arriving without a function named goes to the first function nothing feeds, and a function left
  unwired gets nothing. Functions start in one row, in list order - drag them where you like and wire them as
  you like. Copy / paste them like blocks (Cmd/Ctrl+C, V, D, or *Duplicate* on a selected function, also into
  another processor): each copy is a separate IP block with its own id, unwired, so two RAMs can each have their
  own RAM controller (instead of *Instances* of one). A
  memory read back along a link counts its bandwidth as writes + reads. The Data view lays the blocks out around each
  processor, apart from the power diagram: what feeds it on the left (sensors, ADCs), its RAM and storage above,
  where its data goes on the right in the order it goes (PHYs, then the OBC, then the transmitters), and the
  peripherals on its control lines below (a level shifter, the housekeeping ADCs behind it, the config flash),
  each over / under the function it is linked to (DDR4 above the RAM controller, NAND above its controller); several processors stand side by side, unlinked blocks go at the bottom,
  and without a processor the data path runs left to right. Dragging a block
  there keeps its place for that view only; *Lay out* in the arrange toolbar puts the selected blocks (or all)
  back, and align / distribute work on the Data view's places there. Blocks off the data path are hidden. Data in both directions between two blocks (written and read back) is two links, an arrow each
  way; every link has its own connection point, and lines leaving one side turn at different points.
* **RAM as a buffer**: tick *Two-way: read back* on a link into a memory and it is one bus both ways (an arrow at
  each end): the function writing it passes on what it reads back, so the data really goes through the memory.
  The memory is read back no faster than *what follows* can take - the NAND / eMMC write speed, fitted
  controllers, links and downlinks behind it, scaled through the functions on the way (2:1 compression lets
  twice as much through) - or as fast as it is written, or at a set rate. When more comes in than can be read
  back, it fills: the Data view and the calculation sheet show the fill rate, the volume held at the end of the
  longest run against the free capacity, the seconds until it overflows and the time to read it empty - typical
  and with the storage at end of life. The imager example keeps up typically but, at end of life, its DDR4 would
  need 395 GB for a 6-minute run.
* **Playback through the FPGA and the OBC**: a storage is read back as fast as what is downstream can take -
  which need not be a transmitter straight away, and works for any storage (NAND, eMMC, SSD), any number of
  them and any path. Tick *Two-way: read back* on the link from the controller function into the storage: the
  same controller writes it and plays it back (its instances carry both), and whatever it routes on to - an
  Ethernet MAC, a packetiser - gets the playback. (A separate link from the storage into another function works
  too.) Then the MAC to an Ethernet PHY, the PHY to the OBC (relays, data role none), and the OBC to one
  transmitter per band: the playback is pulled through all of it, limited by each link's free capacity (a 1G
  Ethernet caps a Ka-band link), the controller instances, the storage's read speed and each band's capacity. Tick *Share by capacity* on the OBC's links to the transmitters and the data is split between
  the bands in proportion to what each can send (a band that is Off takes none). The daily balance counts what
  reaches each band during its own passes (the sheet and the storage panel list them: rate x contact time per
  day). On the Data view a relay sits just before the blocks it feeds. The imager example works this way: the
  NAND controllers write the NAND and play it back to the 10G Ethernet MAC -> Ethernet PHY -> OBC -> Ka-band +
  X-band, with the OBC's commands and the payload's housekeeping on the Ethernet links.
* **The FPGA by area**: give each function an *Area* - data path, OBC communication, control & housekeeping,
  configuration, or your own - and the Data view draws one row of functions per area, each with its links,
  traffic in / out and logic; the calculation sheet adds them up area by area. A function of kind *control* is an
  interface or housekeeping IP off the data path (an SPI / I2C master to ADCs and sensors, UART, CAN, a SpaceWire
  codec for telecommands): its links carry their own traffic, and its load is that traffic against its
  throughput per core. A link into an ADC or a sensor, to or from a configuration memory, or on a control
  function is a control line by default - it never carries the FPGA's data stream.
* **FPGA logic**: LUTs, flip-flops and DSP blocks per instance of each function (from the IP's resource report),
  x instances, added up against the part's (filled in from the catalogue: Kintex / Virtex / Zynq UltraScale+,
  Kintex UltraScale, PolarFire / SoC) - shown on the processor, per area and in the sheet, flagged over the
  margin.
* **Buses and redundant links**: links given the same *Shared bus* share one capacity, and at the FPGA one master
  drives them (an SPI bus: SCLK, MOSI, MISO once, a chip select per device). Two blocks can have several data
  links: tick *Redundant (standby)* for the B side of a SpaceWire or Ethernet pair - it carries nothing and is
  checked to carry alone what the active ones carry; active links between the same blocks work in parallel and
  share the data by capacity (two ports into two PHYs: tick *Share by capacity*). Drawing a second link between
  the same blocks on the Data view makes it the redundant one. Standby links are grey with long dashes.
* **Configuration memory**: data role *config* (the palette's *Config flash (QSPI NOR)*) holds the FPGA's
  bitstream - images (golden + update) x bitstream size (filled in from the catalogue; 0 for flash-based
  PolarFire) against its size, and the time to configure over its link (Quad / Octal SPI, BPI x16, SelectMAP)
  against the time allowed. Its pins are the FPGA's dedicated configuration pins, not user I/O.
* **Wiring help on the Data view**:
  - **A new link's interface** is the one it most likely uses: the memory / NAND bus to a memory or storage;
    else what the function at either end is called (*10G Ethernet MAC* → Ethernet 10G, *HK SPI master* → SPI);
    else what the other links into the same block use; else what the rest of a relay's chain uses (a PHY
    between an Ethernet MAC and the OBC); else Quad SPI to a configuration memory, SPI into an ADC or sensor;
    out of a producer, what its channels usually come over (samples: LVDS, a frame camera: Camera Link, a line
    sensor: 8b/10b SERDES) - with enough lanes for what it sends now, inside the margin.
  - A link **over capacity** says how many lanes it would need, and - when what it joins points to another
    interface (an Ethernet MAC at one end, an Ethernet chain around it) - offers it with **Use**.
  - **Findings** at the top of the Data tab: errors, warnings and notes in one line that opens into the list;
    a finding selects its block. The calculation sheet lists them worst first.
  - **⇄ Reverse** on a link turns it round, with the functions on its ends - for one drawn from a NAND into its
    controller instead of the other way.
  - **A function's Out**: *copy to each* (every route / link out gets all of it), *split evenly* (two NAND
    controllers, two ports share it) or *split by capacity* (in proportion to instances x throughput, write
    speed, link capacity).
  - A relay that only control lines reach (a level shifter in front of housekeeping ADCs) passes a control line
    on.
  - **Checks** for wiring that is probably not meant: a memory or storage nothing writes (its only link goes
    out of it), a function nothing feeds, a route out of a control IP (it carries no data).
  - **Blocks never overlap**: a block dragged, dropped or pasted onto another (an FPGA box included - only its
    functions live inside it) moves to the nearest place just outside.
  - The **lifecycle** shows a path's shared beginning as "⋯", so branches read as branches; a few paths show at
    first, *show all* for the rest.
* **Magnetic links**: on the Data and Signal views a link dropped near a diamond or square snaps to it, and one
  dropped anywhere on a block or a function joins it there.
* **Data parts** (palette, *Data & interfaces*): Ethernet PHY and level shifter (relays: they pass data on),
  ADC (a producer: channels x sample rate x bits), DAC (takes data: it ends there) - with their rails, so the
  power tree has them too.
* **Control and housekeeping lines** (SPI, UART, CAN, SpaceWire, I2C, 1553...): any link can carry traffic of
  its own beside (or instead of) the data path - *Own traffic →* (telemetry, status, configuration from the
  provider) and *Own traffic ←* (telecommands, replies), counted while both ends are On. Set *Carries* to *none*
  for a pure control line: it stays out of the data flow, so an FPGA configuring its sensor over SPI isn't a
  loop. *Own traffic → is kept* lets housekeeping join the data where it arrives (stored, downlinked); otherwise
  it ends there. The link is checked both ways: full duplex (UART, SPI, SpaceWire, Ethernet) against the busier
  direction, half duplex (CAN, I2C, 1553, or set on the link) against both added; links given the same *Shared
  bus* name (units on one CAN bus) are checked together against one capacity. Their pins and interface cores
  count at the FPGA like any link. Control lines are drawn green and dotted with an arrow at each end, and the
  calculation sheet's summary lists them all. The small-sat example has a CAN bus to the transmitter and the
  SDR, UART to the camera and the OBC's commands on its Ethernet link; the imager configures its sensor over SPI.
* **Blocks outside the budget**: untick *In the data budget* to keep a block on the diagram (an OBC in a
  payload-only study) but leave it and its data out of the numbers; its links are
  drawn grey and dashed, and their pins still count at the FPGA.
* **Data lifecycle** (Data tab): every path from a producer to where its data ends up - processed, buffered,
  stored, downlinked - with the rate reaching each step; the links on the canvas carry arrows the same way, and
  each link has its own connection point on the side of each block facing the other.

## The whole satellite

Grace describes the spacecraft as a **product tree**: system > subsystem > assembly > part, each item in a
discipline (electronics, mechanical, optics, thermal, propulsion, harness, software, other). *File > Satellite
example* opens a whole Earth-observation satellite with a Ritchey-Chrétien telescope; *File > 2.4 m telescope
example* a large one after the Roman Space Telescope's architecture (`src/grace/example_large_eo.py`). The project file keeps
it under `system` (see `src/grace/system.py`).

**Finding your way.** The bar under the toolbar shows where you are (Grace EO-1 › RC telescope; click a step
to go back up) and what you see of that item:

* **Diagram**: the items inside it as boxes, with their mass, power, R(mission), what's inside and their
  board, and a dot when something in them has an issue. Double-click a box to go inside it (a part with
  nothing inside opens its board if it is electronics). **+ Item** adds one; drag a box to place it.
* **Electrical**: the item's own board, its power tree, edited exactly as a project's board (reliability,
  FMECA and data rates included). Each item keeps its own; the one shown is the project's top-level board
  while it is shown. A project without a product tree is just its board, as before, and the first item made
  takes it over.
* **Thermal**: the item's thermal network (see *Disciplines* below).
* **Table**: the item's product tree as a table, with every item's figures.
* **Mission**: the orbit, the thermal cases and the modes - the same whichever item you are in.

A dot on a discipline's tab says the item has a model of that kind.

**Lines** join two items anywhere in the tree: *power* (voltage, and the power it carries: what the item it
feeds uses unless given), *data* (standard, rate), *mechanical* (fasteners) and *thermal* (conductance). Pick
the type under *Draw* and drag from the edge of one box to another. A diagram shows each line between the
children holding its two ends, so the focal plane's video to the data handling unit shows as RC telescope -
PDHU at the top; a line to an item outside the one shown ends at a **port** on the left. Lines between the
same two boxes are drawn as one; click it to edit them in the panel on the right, and use *Show* and *labels*
to thin a busy diagram out. The **Lines** tab lists every line reaching the item shown, and how much power
each item supplies.

Checks: a power line's voltage against the supply drawn on the board of the item it feeds, and - once any
power line is drawn - every item that uses power (or has a board) needs a line into it or into something
holding it.

Each item has a quantity, part/drawing number, manufacturer, material, status (planned ... integrated) and:

* **Mass**: unit mass and maturity, which sets its margin - off-the-shelf 5 %, modified 10 %, new design 20 %
  (ESA margin philosophy). Masses roll up with quantities: an item's mass is `qty × (own mass + children)`, and
  the same with each item's margin. The **system margin** (default 20 %, satellite settings: select nothing in
  the tree) is added on top of the total. An *allocation* is checked against the item's mass with margins.
* **Power**: power while operating and the operating share of the mission give an orbit average. Of a
  redundant item only the units that run count: all of them for hot spares, `k` for cold ones. Once the
  mission has modes, the share is that of the modes the item is on in, and its own is not used.
* **Temperature**: operating limits, and the predicted range: from a thermal network node standing for it,
  else entered by hand. An item without either sees its nearest parent's. Grace reports the margin
  `min(pred_min − op_min, op_max − pred_max)`: below the project's *thermal margin* (default 10 °C) it warns,
  below zero it is an error. (Min = max means not given.)
* **Reliability**: a constant *failure rate* (MTBF or FIT; scaled by the operating share - no failures while
  off) for wear-out-free parts such as electronics, heaters and bearings over their design life, or a
  *one-shot* chance of success for events: a hold-down release, a deployment, a mirror surviving launch.
  The unit's survival is its own figure × its children's (in series) × its board's. Then `k` of
  its `qty` units must work:
  * hot: `R = Σ_{i≥k} C(n,i) R_u^i (1−R_u)^(n−i)`;
  * cold (spares off until needed, perfect switching): `R = R_k Σ_{i=0}^{n−k} x^i / i!` with `R_k = R_u^k` and
    `x = −ln R_k` - exact for constant failure rates.
* **Board**: an item's own board counts for it: its reliability at loss of mission (temperature-derated,
  with its redundancy groups and failure propagation, as on its Reliability tab) with the board's ambient
  set to the item's hottest predicted temperature, and the power its sources deliver unless the item has a
  power of its own. Blocks that are items of their own elsewhere in the tree
  (the example's detector, OBC and X-band transmitter on the PDHU board) can be left out of the board's
  reliability with *Include in reliability*, so they count once.

The results below the diagram or table are for the item shown: **Budgets** (its mass, with margin, allocation,
power, R(mission) and each item inside's share of the chance of failing; mass and power by discipline),
**Reliability** (the satellite's R(t) over twice the mission and the parts most likely to fail), **Issues**,
**Lines** and **Models**. With nothing selected, the panel on the right shows the item you're in (at the top,
with the satellite's margins). The toolbar shows the satellite's mass with all margins, orbit-average power
and R(mission) - or the board's own figures on the Board. Excel/CSV export adds *Product tree* and *Interfaces*
sheets.

### Disciplines and the mission

Each discipline models an item its own way and hands the others what they need, through the mission:

| from | to | what |
|---|---|---|
| electrical | modes | each item's power while on: entered, or what its board's sources deliver |
| modes | thermal | each item's dissipation in the hot case's mode and in the cold case's |
| thermal | product tree | each item's predicted temperatures (over any entered by hand), checked against its limits |
| thermal | electrical | a board's failure rates, taken at its item's hottest predicted temperature |
| thermal | power budget | the heater power each case needs |

**Mission** (tab in the navigation bar; `system.mission` in the file, `src/grace/mission.py`):

* **Orbit**: circular, its altitude giving the period, the view factor of a nadir face to the Earth
  `F = (R/(R+h))²` and the beta angle above which there is no eclipse, `β* = asin(R/(R+h))`.
* **Hot and cold cases**: beta angle, solar flux (1414 / 1322 W/m²), albedo (0.35 / 0.25), Earth IR (258 /
  218 W/m²) and the mode each runs in (by default the one dissipating most, and least). The eclipse share of
  the orbit is `acos(√(h² + 2Rh) / ((R+h) cos β)) / π` (cylindrical shadow).
* **Modes**: each a share of the mission and the items on in it, ticked in a table of everything that uses
  power. Each mode's power is shown; the shares should add up to 100 % (otherwise Grace averages over their
  total and warns). An item on in no mode draws nothing, and Grace lists those.

**Thermal network** (the Thermal tab of an item; its `thermal` in the file, `src/grace/thermal.py`): nodes and
the links between them. *Nodes for its parts* makes a node for each item inside the one shown.

* A **node** can stand for an item of the product tree (inside the network's item): the power of that item
  and of everything inside it with no node of its own heats the node, in the case's mode, and they all get the
  node's temperatures. It may have an *outside area* that radiates to space, with its solar absorptance α,
  IR emittance ε, the orbit-average share of it facing the sun (`f_sun`) and its view of the Earth (`f_earth`,
  1 for nadir). Under MLI use the blanket's effective emittance ε* (0.01-0.05) and absorptance
  ≈ ε* α_outer / ε_outer. A **heater** (power and set point) holds its node at the set point while its power
  allows. A **boundary** node is held at a fixed temperature.
* A **link** is conductive (W/K) or radiative (GR = ε_eff A F, m²).
* Each case balances every node:
  `Q_items + Q_heater + αA[S f_sun (1−e) + S ρ f_earth F cos β / π] + εA q_IR f_earth F = Σ links + εσA T⁴`,
  solved by Newton's method; the thermostats are settled by holding and releasing the heated nodes. A node
  with no way to lose heat (no outside area and no link to one) has no temperature, and Grace says so.
* The results: each node's temperature in both cases against its item's limits, its dissipation, what it
  absorbs, what it radiates and its heater power; each link's heat flow. The networks of deeper items are
  more detailed, and their temperatures take over from a parent's for what is inside them. Heater power in
  the cold case shows in the Budgets, on top of the orbit average.

It is an orbit-average steady state - a first-order sizing model for the early phases, as used in concurrent
design studies, not a replacement for a detailed transient model (ESATAN-TMS, Thermal Desktop).

### Development models

A satellite comes to life through models - breadboard (BBM), engineering (EM), structural-thermal (STM),
engineering qualification (EQM), qualification (QM), protoflight (PFM), flight (FM) and flight spare (FS) -
each with revisions. **Start model** (navigation bar, right) calls what is there now the first model. **New
revision** freezes the model shown and carries on in its next revision (EM rev A → EM rev B); **New model**
does the same into another level (EM → QM). Each model keeps its own product tree, every item's board and
thermal network, and the lines; the settings and the mission (orbit, cases, modes) are the project's.

Pick a model in the bar to show it: the one shown before is frozen as it is, the other comes back, boards and
lines included. The **Models** tab lists them with their status (planned, in build,
in test, complete, retired), date and what changed, and **compares** two: their mass, power, R(mission),
item and part counts, and every item added, removed or changed field by field, plus the lines and every board's
blocks added, removed or changed, and the items whose thermal network changed (moving a block, a box or a
node is not a change). Items whose status alone changed are counted, not
listed. Every step can be undone.

## Limits to be aware of
* The satellite's reliability treats items as independent: a part's failure doesn't propagate to its
  neighbours (only the board does that), one-shot items count once whatever the time, and wear-out (bearings,
  batteries, deployables' cycles) is only what its constant rate or chance of success says.
* Thermal networks are orbit-average steady states: no transients through eclipse, no thermal capacity, view
  factors and environment fluxes as first-order averages, and all electrical power is taken as heat in the
  unit (an RF transmitter's radiated power and a solar array's conversion are not taken off). The mission's
  modes and a board's own system states are not linked yet.
* Steady state only (no transients, no inrush, no duty-cycled loads) and DC only; switching efficiency is a
  fraction (optionally an Iout-dependent curve) rather than a loss model.
* Data rates are average throughput: no burst/latency or FIFO depth analysis, and memory efficiency is one
  figure rather than a DRAM controller model. Playback reaches a downlink directly or through relays (role
  *none*), not through a processor. The daily balance assumes the storage holds data from one contact to the
  next (it compares daily averages, not the order of passes).
* Reliability is a parts-count prediction with constant failure rates (time-weighted over the mission profile)
  and no repair; failure propagation
  follows the failure modes and wiring described above, not a circuit simulation.
* A switch-over to a standby supply or branch works with the probability set as *Switch-over success*
  (Reliability tab, or per redundancy group; 100 % = perfect), and is instantaneous. A shared rail's live
  branches are assumed to agree in voltage (mismatches are flagged as a warning, not resolved electrically).
  A member's displayed per-row FIT/share is its own un-pooled rate, apportioned from the group's exact combined
  rate - a display approximation; the headline system MTBF/R(t) use the exact group formula.
* **Library values are placeholders.** Replace with datasheet / FIDES / Telcordia / MIL-HDBK-217 data.
  **Save your own parts**: configure a block (part number, Iq, efficiency, θJA, MTBF/FIT, ports/rails, ...),
  select it and choose *Save part* in the toolbar. Give it a palette name and category (default
  *My parts*) and pick a library:
  * **Global library** - `library/library.json`; shows in the Parts palette of **every** project.
  * **Project library** (local) - `library/projects/<project id>.json`; shows only while that project is
    open. The project file stores just its id, so renaming or moving the project keeps its parts; send a
    colleague that file along with the project if they need its local parts.

  Both libraries live in this tool's own `library/` folder (next to `src/`) - parts are never written into
  project files or your home folder. Set `GRACE_LIBRARY_DIR` to keep them somewhere else.

  Saved parts appear at the top of the palette under their library's heading, where they can also be
  deleted. Saving under a name that already exists in that library asks before
  replacing it. State, system-state overrides, position and wiring aren't saved with a part. Placed blocks
  are copies, so editing or deleting a library part never changes blocks already in a project.

## Changes in 0.2.0

* **The Qt desktop app is retired**; the web app replaces it. `uv run grace` now opens the web app (starting
  the server if needed), with a project or KiCad design if one is given, and the KiCad launchers open designs
  there. PySide6 and matplotlib are no longer installed; the server (FastAPI, uvicorn) is now part of the
  normal install, so `uv sync --extra web` is no longer needed (the `web` extra is kept, empty).
* Its CSV/Excel results export moved into the engine: the web app's *CSV* / *Excel* buttons, `POST /api/export`
  and `grace-cli --export`.
* Not carried over from the desktop app: copy/paste of properties between blocks, reordering and grouping rails
  in a block's ports table, dragging a wire's end to another port (delete and re-wire instead), zoom to
  selection, and exporting the canvas or the R(t) chart as PNG/SVG/PDF.
* Project files and part libraries are unchanged; desktop-app projects open in the web app as they are.

## Licence

Apache License 2.0 - see [LICENSE](../LICENSE) and [NOTICE](../NOTICE). Releases up to and including 0.2.0 were
published under the MIT licence and stay available under it. The open-source packages Grace uses keep their own licences; the web
app's About dialog lists each one with its version, licence and project link.
