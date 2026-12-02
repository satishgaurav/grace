# PowerTree

Tool for (1) steady-state power / heat estimation of an electronics power architecture and
(2) system reliability (MTBF, ECSS-Q-ST-30 severity levels, FMECA) from component MTBF/FIT data.
Two front ends share one Python engine and the same project files: a Qt desktop app and a web app
(React + React Flow, built with Vite+, served by a FastAPI server - see [Web app](#web-app)).

```
uv sync                                    # install deps into .venv
uv run powertree                           # GUI  (File > Load example to start)
uv run powertree-cli examples/example_project.json --scenario max --ambient 70   # headless
uv run pytest tests                        # engine tests (no Qt needed)
```

## Web app

The browser UI in `web/` (React 19, TypeScript, React Flow, TanStack Query/Table, Radix UI, Tailwind,
ECharts; toolchain: Vite+) talks to `powertree.server` (FastAPI), which runs the same engine as the
desktop app. The project lives in the browser (autosaved locally; Open/Save use the same `.json` as the
desktop app) and is sent to the server for every analysis; part libraries and the Anthropic key for part
lookup stay on the server.

Development (two terminals):

```
uv sync --extra web
uv run powertree-web --reload          # API on http://127.0.0.1:8765
cd web && vp install && vp dev         # UI with hot reload; /api is proxied to the server
```

**About** (toolbar, web app): PowerTree's version, the server's version and Python, a link to the source, and
every open-source package used - web app, build/test tools (incl. what Vite+ bundles) and the Python server and
engine - with its version, licence and project link. The lists are read from the installed packages (npm ones
when the UI is built, Python ones by `/api/about`), so they stay current.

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

Production: `cd web && vp build`, then `uv run powertree-web --host 0.0.0.0 --port 8080` serves the API
and the built UI from one process. Or as a container (two-stage `Dockerfile`: Node builds the UI, a slim
Python image runs the server - without Qt):

```
docker build -t powertree .
docker run -p 8080:8080 -v powertree-data:/data -e ANTHROPIC_API_KEY=... powertree
```

Environment: `POWERTREE_LIBRARY_DIR` (part library folder; `/data/library` in the container),
`POWERTREE_WEB_DIST` (built UI), `POWERTREE_LOOKUP=0` (turn the paid online part lookup off),
`ANTHROPIC_API_KEY`. The server has no login of its own - put a hosted instance behind your platform's
authentication or an authenticating proxy, or anyone who can reach it can use (and pay for) part lookup
and edit the shared global part library.

## Using the GUI
* Drag parts from **Parts** onto the canvas (or double-click). Drag from a round port to another port to wire
  (output -> input) - the drop snaps onto a nearby compatible port (highlighted green) so it doesn't need to
  be pixel-exact, and dragging near the viewport edge auto-scrolls the canvas to follow, for wiring blocks
  that are far apart. Select + Delete removes; Ctrl+C/Ctrl+V (or the Edit menu) copies/pastes selected blocks.
  Closed side panels can be brought back from the View menu.
* **Resize a block**: select it, then drag the small handle at its bottom-right corner (bigger text and ports,
  for readability or presentation - purely cosmetic, persisted per block). Edit > Reset block size puts the
  selected block(s) back to the default size, where height just follows the number of inputs/outputs.
* **Reconnect a wire**: select it, then drag the small square handle near the end you want to move onto a
  different port; dropping on empty space or an invalid target cancels and leaves the original wire untouched.
* **Zoom to a section**: select the block(s)/wire(s) of interest, then View > Zoom to selection (Ctrl+9) to
  frame just that area - handy for a large tree. Ctrl+0 still fits the whole canvas; Ctrl+wheel zooms at the
  cursor. Trackpad: pinch to zoom (anchored under your fingers), two-finger scroll to pan smoothly on both
  axes, two-finger double-tap for a quick fit-all.
* **Analyse just a section**: select 2+ blocks (rubber-band or Ctrl/Shift-click) to see that subset's own
  power balance (power in/out across its boundary, heat, load power, efficiency) and reliability (FIT, MTBF,
  R(mission), per-block breakdown) on the right, without needing a separate project. A redundant source pair
  only gets its standby/shared MTBF benefit when *both* members are in the selection; otherwise each is
  treated as a plain series part (noted in the full project's Limits).
* **Reorder a block's rails/outputs**: select the block, then "↑ Move up"/"↓ Move down" in its ports table
  (next to Add/Remove) swaps the selected rail with its neighbor - existing wires follow the rail they were
  attached to, nothing gets rewired. Each rail shows a serial number (left of the table).
* **Group rails fed from the same source**: select 2+ adjacent rails (e.g. several reset/control lines that
  are really just one shared supply split into named connections) and "Group selected" names them as one
  group - they then share one value in the table's separate "Grp #" column (the plain per-row serial number
  keeps counting every row individually), with a summary below the table (e.g. "Groups: VRST_HIGH (4
  rails)"). "Ungroup selected" undoes it. Move up/down first if the rails
  to group aren't already adjacent.
* **Reuse a component across blocks**: select an already-configured block, Edit > Copy properties, then
  select one or more other blocks of the *same kind* and Edit > Paste properties - copies component info,
  electrical/thermal settings and reliability data (not State, name, position or ports/rails/wiring) onto
  every selected target. For the same physical part used in several already-wired places, this avoids
  deleting and re-wiring a duplicate just to match its settings.
* **Set state for many blocks**: with 2+ blocks selected, the Properties panel's *Set state for all selected
  blocks* box sets their base State (On/Idle/Off) and, per system state, their override (or *base* to clear it)
  in one go. A row shows *(mixed)* when the selected blocks currently differ.
* **Part number on the block**: a block with a Part number shows it at the right of its header in place of
  the kind label (View > Show part numbers on blocks toggles this; saved with the project).
* **Import a KiCad schematic** (File > Import KiCad schematic…, Ctrl+I; KiCad 6-10 `.kicad_pro`/`.kicad_sch`, or
  KiCad's `.net`/`.xml` netlist): builds the power tree from the design - no KiCad install needed. It follows
  the sheet hierarchy and wiring, then finds regulators (power_out pins, or a SW/PH/LX switch node reaching a
  rail through an inductor), load switches / eFuses, series and ORing diodes, op-amp-buffered rails, and every
  IC drawing power as a load (one input per rail); inductors, ferrites, fuses, fitted jumpers and resistors
  under 1 ohm (shunts, 0R links) pass a rail through. Rails nobody drives become sources (a connector, or
  flagged). Voltages come from rail names (3V3, 1V8, -2V7, 2.15V) or, for LT3042/45/93/94 SET-pin LDOs,
  from the SET resistor; other adjustable regulators get their feedback ratio in the report. Part numbers come
  from the MPN field (or Value); a saved library part with the same number fills in its data. A report lists
  what to check (unknown voltages, undriven rails - with likely label mismatches - multiple drivers, loads
  without currents) and can send the part numbers without data to the online lookup. CLI:
  `uv run powertree-import board.kicad_pro -o board.json`.
* **From inside KiCad** (KiCad 8-10):
  * PCB editor: `uv run powertree-kicad install` adds an *Open in PowerTree* toolbar button (action plugin
    in `~/Documents/KiCad/<version>/scripting/plugins`); it opens the board's project in PowerTree.
    `uv run powertree-kicad uninstall` removes it.
  * Schematic editor (no plugin buttons before KiCad 11): Tools > Generate BOM (*Generate Legacy BOM…*) >
    "+" > `kicad_plugin/powertree_bom.py`. Running it hands KiCad's own netlist to PowerTree.
* **Look up parts online** (Parts > Look up parts online…): paste part numbers or datasheet URLs, one per line
  (or "PART URL"). Claude (`claude-opus-5-5`, with Anthropic's server-side web search/fetch) reads the
  manufacturer's datasheet and reliability data and returns kind, rails and voltages, Iq, efficiency, dropout,
  θJA, MTBF/FIT with its reference temperature, confidence level and method, and failure modes when a source
  gives them - each value with a source URL and quote. Results are shown for review (with a "check" list:
  adjustable outputs, missing reference temperature, ...) and only the ones you tick are saved, to the global
  or project library. Missing values are left at the tool's defaults, never guessed. Each part takes ~1-3 min;
  the estimated cost is shown per part. Needs Anthropic API credentials: `ANTHROPIC_API_KEY`, or
  `ant auth login`. Batch from the command line: `uv run powertree-parts LT3045 TPS7H4003 --json parts.json`.
* **Shared reliability data per part number**: blocks with the same Part number share their MTBF/FIT value,
  unit, data source, reference temperature and Ea - edit them on one block and every other block with that
  part number follows; a block that is given an existing part number picks the data up. Tick *Override shared
  part data* on a block to give it its own values. Redundancy (k-of-n) and *Include in reliability* stay per block.
* Select a block to edit it on the right: component (manufacturer/part number/datasheet link), **State**
  (On/Idle/Off), Iq, efficiency or efficiency curve, dropout, loads' typ/max/idle current or power, theta_JA,
  MTBF (h or Mh)/FIT with its reference temperature and a free-text data-source note, Ea, k-of-n redundancy, and (on a regulator/switch's VIN or a load's rail) a multi-source redundancy
  mode. A source can also be **controlled** (fixed Voltage) or **uncontrolled**, an unregulated bus given as a
  Min/Typ/Max range (e.g. a 28 V bus specified 22-38 V) - see the toolbar. If the project has any **system
  states** defined (below), a "Per-state overrides" box lets this block use a different On/Idle/Off for each
  one ("base" = no override, use the State field above). Results update live.
* **System states** (operating modes, e.g. STANDBY/DATA_TRANSFER/IMAGING/CALIBRATION): toolbar "Manage
  states…" creates/renames/removes them; the "System state" combo picks which one is active (or "Base" for
  no override). Only blocks that actually differ between modes need a per-block override - everything else
  just keeps using its normal State. `powertree-cli --system-state NAME` does the same headlessly.
* Select a wire feeding a redundant port to edit its priority (standby modes) or share weight (shared mode) on
  the right.
* Each block shows heat dissipated vs. power passed on, efficiency, Tj and a heat bar (dimmed when Off/Idle);
  each wire shows V / I / P, plus primary/standby or share info on a redundant rail.
* Results dock: per-block power table (with State column), reliability table + an R(t) plot rendered with
  matplotlib (real axis ticks/gridlines, mission-time marker, MTBF in the title).
* Toolbar: typical/maximum load scenario, **source voltage corner** (Min/Typical/Max, for uncontrolled sources),
  ambient temperature, mission time (in hours or years, 1 y = 8760 h), Arrhenius derating on/off.
* **Export** (File menu): results as CSV or a multi-sheet Excel workbook (Power/Connections/Reliability/Issues);
  the canvas as PNG, vector SVG or vector PDF (same content as on screen, just redrawn losslessly instead of
  rasterized for SVG/PDF); the reliability R(t) chart on its own as PNG/PDF/SVG.

## Model
Block roles: **source** (outputs only) -> **regulator** (1 input, N outputs; each output switching or linear) /
**switch** (diode, load switch, ferrite) -> **load** (N input rails). Any block in the middle is both a load to the
stage above and a source to the stage below.

| Element | Equations |
|---|---|
| Switching output | `Iin = \|Vout\|*Iout / (eta(Iout) * \|Vin\|)` |
| Linear output | `Iin = Iout`, heat `(\|Vin\|-\|Vout\|)*Iout`; output sags toward 0 when headroom is short (flagged) |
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

**Redundancy groups (parallel paths)**: when whole chains back each other up - e.g. two motor drives
(load switch -> driver -> motor + encoder), either of which can do the job - select both chains in the web app;
the right panel shows the branches found from the wiring (blocks wired to each other form one branch). Choose
how many must work (1 of 2, 2 of 3, ...) and the mode - *active* (all run, and age, the whole time) or *standby*
(a spare is switched in when the running branch fails) - and *Make redundancy group*. A branch works while all
its blocks do; the group works while k branches do (active: exact k-of-n over the branches' R(t), different
branches allowed; standby: the cold-standby formula). Anything outside the group that the branches share (their
supply) stays in series, and propagating failure modes (shorts) still defeat the redundancy. Members are shown
as `R` (not single points) and the group as an outline on the canvas with its R(mission); groups are saved in
the project file (`redundancy_groups`) and computed by the desktop app too, which can't create them yet. A block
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

### Controlled vs. uncontrolled sources
A source's **Regulation** is `controlled` (always outputs its Voltage, e.g. a regulated rail) or
`uncontrolled` (an unregulated bus given as Voltage min/typ/max, e.g. a 28 V bus specified 22-38 V). An
uncontrolled source outputs whichever corner the toolbar's **Source voltage** control (or the CLI's
`--source-corner`) is set to; controlled sources are unaffected. Run the analysis once per corner you care
about (same way the existing Typical/Maximum load scenario already works) to check a regulator's `Vin
min/max` and headroom across the whole unregulated range.

## Limits to be aware of
* Steady state only (no transients, no inrush, no duty-cycled loads) and DC only; switching efficiency is a
  fraction (optionally an Iout-dependent curve) rather than a loss model.
* Reliability is a series parts-count prediction: any failure takes the system down (no dependency-aware
  failure propagation or repair). Constant failure rate.
* Source-group math assumes perfect, instantaneous switchover (no sensing/switching failures) and identical
  voltage across a shared rail's live branches (mismatches are flagged as a warning, not resolved electrically).
  A member's displayed per-row FIT/share is its own un-pooled rate, apportioned from the group's exact combined
  rate - a display approximation; the headline system MTBF/R(t) use the exact group formula.
* **Library values are placeholders.** Replace with datasheet / FIDES / Telcordia / MIL-HDBK-217 data.
  **Save your own parts**: configure a block (part number, Iq, efficiency, θJA, MTBF/FIT, ports/rails, ...),
  select it and choose Edit > Save block as library part. Give it a palette name and category (default
  *My parts*) and pick a library:
  * **Global library** - `library/library.json`; shows in the Parts palette of **every** project.
  * **Project library** (local) - `library/projects/<project id>.json`; shows only while that project is
    open. The project file stores just its id, so renaming or moving the project keeps its parts; send a
    colleague that file along with the project if they need its local parts.

  Both libraries live in this tool's own `library/` folder (next to `src/`) - parts are never written into
  project files or your home folder. Set `POWERTREE_LIBRARY_DIR` to keep them somewhere else.

  Saved parts appear at the top of the palette under their library's heading. Right-click one to copy it to
  the other library or delete it. Saving under a name that already exists in that library asks before
  replacing it. State, system-state overrides, position and wiring aren't saved with a part. Placed blocks
  are copies, so editing or deleting a library part never changes blocks already in a project.
* The GUI was written for PySide6 >= 6.5 (PyQt6 also imports through `gui/qt.py`) and has not yet been run.

## Licence

MIT - see [LICENSE](LICENSE). The open-source packages PowerTree uses keep their own licences; the web
app's About dialog lists each one with its version, licence and project link.
