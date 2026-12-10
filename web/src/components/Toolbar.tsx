import { useQueryClient } from "@tanstack/react-query";
import {
  BookmarkPlus,
  ChevronDown,
  ChevronsLeft,
  ChevronsRight,
  CircuitBoard,
  AlignHorizontalDistributeCenter,
  Cpu,
  Info,
  Map as MapIcon,
  Monitor,
  Moon,
  MoreHorizontal,
  SlidersHorizontal,
  Sun,
  PanelBottom,
  PanelLeft,
  PanelRight,
  FilePlus2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Globe,
  Redo2,
  Satellite,
  Save,
  SaveAll,
  Sparkles,
  Undo2,
} from "lucide-react";
import {
  createContext,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { api } from "../api";
import { TAGLINE } from "../brand";
import { canWriteFiles, exportResults, openWithPicker, parseProject, saveProject } from "../files";
import { text } from "../format";
import { useCompact, useLookupEnabled, useResolvedTheme } from "../hooks";
import { newProject } from "../project";
import { usePanels, useStore, useView, type Pane } from "../store";
import { Tip, TipProvider } from "./Tip";

const btn =
  "flex items-center gap-1 rounded px-2 py-1 text-xs text-slate-700 hover:bg-slate-200 disabled:opacity-40";
const field = "rounded border border-slate-300 bg-white px-1 py-0.5 text-xs";

/** Whether toolbar buttons show their labels (false when the toolbar is folded to icons). */
const Labels = createContext(true);

function ToolButton({
  icon,
  label,
  name = label,
  onClick,
  disabled,
  title,
}: {
  icon: ReactNode;
  /** text on the button (hidden when the toolbar is folded) */
  label?: string;
  /** the operation's name in the tooltip; defaults to the label */
  name?: string;
  onClick: () => void;
  disabled?: boolean;
  /** what it does, after the name in the tooltip */
  title: string;
}) {
  const labels = useContext(Labels);
  return (
    <Tip name={(name ?? "").replace(/…$/, "")} detail={title}>
      <button className={btn} onClick={onClick} disabled={disabled} aria-label={name}>
        {icon}
        {label && labels && <span>{label}</span>}
      </button>
    </Tip>
  );
}

interface Action {
  icon: ReactNode;
  label: string;
  title: string;
  run: () => void;
  disabled?: boolean;
}

/** A labelled toolbar button opening a menu of actions (each with its name and what it does). */
function ToolMenu({ icon, label, actions }: { icon: ReactNode; label: string; actions: Action[] }) {
  const labels = useContext(Labels);
  return (
    <DropdownMenu.Root>
      <Tip name={label} detail={actions.map((a) => a.label.replace(/…$/, "")).join(", ")}>
        <DropdownMenu.Trigger className={btn} aria-label={label}>
          {icon}
          {labels && <span>{label}</span>}
          <ChevronDown size={12} className="text-slate-500" />
        </DropdownMenu.Trigger>
      </Tip>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={4}
          className="z-50 min-w-56 rounded-md border border-slate-200 bg-white p-1 text-xs text-slate-700 shadow-lg"
        >
          {actions.map((a) => (
            <DropdownMenu.Item
              key={a.label}
              onSelect={a.run}
              disabled={a.disabled}
              className="flex cursor-default items-start gap-2 rounded px-2 py-1.5 outline-none data-[disabled]:opacity-40 data-[highlighted]:bg-slate-100"
            >
              <span className="mt-px text-slate-500">{a.icon}</span>
              <span>
                <span className="block font-medium text-slate-800">{a.label}</span>
                <span className="block max-w-64 text-[11px] text-slate-500">{a.title}</span>
              </span>
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

const PANES: { pane: Pane; icon: ReactNode; label: string }[] = [
  { pane: "palette", icon: <PanelLeft size={14} />, label: "Parts library" },
  { pane: "results", icon: <PanelBottom size={14} />, label: "Results (bottom)" },
  { pane: "properties", icon: <PanelRight size={14} />, label: "Properties (right)" },
  { pane: "minimap", icon: <MapIcon size={14} />, label: "Minimap" },
  {
    pane: "arrange",
    icon: <AlignHorizontalDistributeCenter size={14} />,
    label: "Arrange toolbar",
  },
];

/** The board (power tree, reliability, data) or the whole satellite (product tree, models). */
function WorkspaceSwitch() {
  const workspace = useView((s) => s.workspace);
  const setWorkspace = useView((s) => s.setWorkspace);
  const labels = useContext(Labels);
  const options = [
    {
      id: "board",
      icon: <CircuitBoard size={14} />,
      label: "Board",
      tip: "Power tree, reliability, FMECA and data rates",
    },
    {
      id: "satellite",
      icon: <Satellite size={14} />,
      label: "Satellite",
      tip: "Product tree of the whole spacecraft, its budgets and development models",
    },
  ] as const;
  return (
    <div
      className="mr-1 flex rounded border border-slate-300 bg-white p-0.5"
      role="group"
      aria-label="Workspace"
    >
      {options.map((o) => (
        <Tip key={o.id} name={o.label} detail={o.tip}>
          <button
            aria-pressed={workspace === o.id}
            aria-label={o.label}
            onClick={() => setWorkspace(o.id)}
            className={
              workspace === o.id
                ? "flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-xs text-white"
                : "flex items-center gap-1 rounded px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-100"
            }
          >
            {o.icon}
            {labels && o.label}
          </button>
        </Tip>
      ))}
    </div>
  );
}

/** Show / hide panes; an active button means the pane is shown. */
function ViewToggles() {
  const shown = useView((s) => s.shown);
  const toggle = useView((s) => s.toggle);
  const theme = useView((s) => s.theme);
  const resolved = useResolvedTheme();
  const toggleTheme = useView((s) => s.toggleTheme);
  const compact = useCompact();
  const drawer = usePanels((s) => s.drawer);
  const toggleDrawer = usePanels((s) => s.toggleDrawer);
  const next = ({ system: "light", light: "dark", dark: "system" } as const)[theme];
  const themeName = { system: `Auto (${resolved} now)`, light: "Light", dark: "Dark" }[theme];
  return (
    <div className="flex items-center gap-0.5" role="group" aria-label="Show or hide panes">
      {PANES.filter(({ pane }) => !(compact && pane === "minimap")).map(({ pane, icon, label }) => {
        // small screens: the library and properties are drawers over the canvas (see usePanels)
        const drawerPane = compact && (pane === "palette" || pane === "properties");
        const on = drawerPane ? drawer === pane : shown[pane];
        return (
          <Tip key={pane} name={`${on ? "Hide" : "Show"} ${label.toLowerCase()}`}>
            <button
              aria-pressed={on}
              aria-label={`${on ? "Hide" : "Show"} ${label.toLowerCase()}`}
              onClick={() =>
                drawerPane ? toggleDrawer(pane as "palette" | "properties") : toggle(pane)
              }
              className={
                on
                  ? "rounded bg-slate-200 p-1 text-slate-800 hover:bg-slate-300"
                  : "rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
              }
            >
              {icon}
            </button>
          </Tip>
        );
      })}
      <Tip
        name={`Theme: ${themeName}`}
        detail={`Click for ${next === "system" ? "auto (follow this device)" : next}`}
      >
        <button
          aria-label={`Theme: ${themeName}. Switch to ${next === "system" ? "auto" : next}`}
          onClick={toggleTheme}
          className="ml-1 rounded p-1 text-slate-600 hover:bg-slate-200 hover:text-slate-900"
        >
          {theme === "system" ? (
            <Monitor size={14} />
          ) : theme === "light" ? (
            <Sun size={14} />
          ) : (
            <Moon size={14} />
          )}
        </button>
      </Tip>
    </div>
  );
}

export function Toolbar({
  onImportKicad,
  onLookup,
  onAbout,
  canvasLeft,
  summary,
}: {
  onImportKicad: () => void;
  onLookup: () => void;
  onAbout: () => void;
  /** x of the canvas's left edge: the settings row lines up with it */
  canvasLeft: number;
  /** always-visible headline numbers (total power, reliability), shown at the end of the settings row */
  summary?: ReactNode;
}) {
  const project = useStore((s) => s.project);
  const fileName = useStore((s) => s.fileName);
  const fileHandle = useStore((s) => s.fileHandle);
  const dirty = useStore((s) => s.dirty);
  const past = useStore((s) => s.past.length);
  const future = useStore((s) => s.future.length);
  const selected = useStore((s) => s.selected);
  const { edit, load, undo, redo } = useStore.getState();
  const qc = useQueryClient();
  const s = project.settings;
  const set = (key: string, v: unknown) =>
    edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }));
  const confirmDiscard = () => !dirty || confirm("Discard unsaved changes to the current project?");

  // where the browser has no file picker API: a temporary file input
  const chooseFile = () => {
    const input = Object.assign(document.createElement("input"), { type: "file", accept: ".json" });
    input.onchange = () => void openFile(input.files?.[0]);
    input.click();
  };

  const openFile = async (f: File | undefined) => {
    if (!f) return;
    try {
      load(parseProject(await f.text()), f.name);
    } catch (e) {
      alert(`Cannot open ${f.name}: ${(e as Error).message}`);
    }
  };

  const saveToLibrary = async () => {
    const b = project.blocks.find((x) => x.id === selected[0]);
    if (!b || selected.length !== 1)
      return alert("Select exactly one block to save as a library part.");
    const label = prompt("Part name in the palette", text(b.params.mpn) || b.name);
    if (!label) return;
    const local = confirm(
      "Save to this project's library?\n\nOK = project library, Cancel = global library (all projects)",
    );
    const { state: _state, severity: _sev, ...params } = b.params;
    void _state;
    void _sev;
    const res = await api.savePart(
      {
        label,
        category: "My parts",
        kind: b.kind,
        name: b.name,
        params,
        ports: b.ports,
        scope: local ? "project" : "global",
      },
      project.id,
    );
    await qc.invalidateQueries({ queryKey: ["library"] });
    alert(
      `${res.replaced ? "Replaced" : "Saved"} "${label}" in the ${local ? "project" : "global"} library.`,
    );
  };

  // The toolbar shrinks in stages so names stay visible as long as possible: every button labelled ->
  // file and export actions grouped into labelled menus -> icons only. A stage is skipped while its row
  // would wrap; the width where that happened is remembered, so it comes back once there is room again.
  // The fold button forces icons only.
  const compact = useCompact(); // phones: icons only, grouped into menus; the settings row folds away
  const settingsOpen = usePanels((p) => p.settings);
  const toggleSettings = usePanels((p) => p.toggleSettings);
  const fold = useView((v) => v.foldToolbar) || compact;
  const toggleFold = useView((v) => v.toggleFoldToolbar);
  const header = useRef<HTMLElement>(null);
  const lastButton = useRef<HTMLDivElement>(null);
  const [wrapsAt, setWrapsAt] = useState<[number, number]>([0, 0]); // widths at which stage 0 / 1 wrapped
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = header.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const stage: 0 | 1 | 2 = fold ? 2 : width > wrapsAt[0] ? 0 : width > wrapsAt[1] ? 1 : 2;
  useLayoutEffect(() => {
    const el = header.current;
    const last = lastButton.current;
    if (stage === 2 || !el || !last) return;
    // wrapped: the last button of the first row sits lower than the logo
    const first = el.firstElementChild as HTMLElement | null;
    if (first && last.offsetTop > first.offsetTop + first.offsetHeight / 2)
      setWrapsAt((w) => (stage === 0 ? [el.clientWidth, w[1]] : [w[0], el.clientWidth]));
  }, [stage, width]);

  const fileActions: Action[] = [
    {
      icon: <FilePlus2 size={14} />,
      label: "New",
      title: "Start an empty project",
      run: () => confirmDiscard() && load(newProject()),
    },
    {
      icon: <FolderOpen size={14} />,
      label: "Open",
      title: "Open a project .json",
      run: () => confirmDiscard() && void openWithPicker().then((used) => used || chooseFile()),
    },
    {
      icon: <Save size={14} />,
      label: "Save",
      title: !canWriteFiles()
        ? "This browser can only download the project .json (Ctrl/⌘+S)"
        : fileHandle
          ? `Write to ${fileHandle.name} (Ctrl/⌘+S)`
          : "Not a file yet, so the first Save asks where (Ctrl/⌘+S)",
      run: () => void saveProject(),
    },
    {
      icon: <SaveAll size={14} />,
      label: "Save as…",
      title: "Save to a new file (Ctrl/⌘+Shift+S)",
      run: () => void saveProject({ as: true }),
    },
    {
      icon: <Sparkles size={14} />,
      label: "Example",
      title: "Load the example project",
      run: () => confirmDiscard() && void api.example().then((p) => load(p, "example.json")),
    },
    {
      icon: <Sparkles size={14} />,
      label: "Satellite example",
      title:
        "Load a whole Earth-observation satellite: its RC telescope, platform and payload electronics, and its development models (BBM, EM, QM, FM)",
      run: () =>
        confirmDiscard() &&
        void api.example("satellite").then((p) => {
          load(p, "satellite-example.json");
          useView.getState().setWorkspace("satellite");
        }),
    },
    {
      icon: <Sparkles size={14} />,
      label: "Data example",
      title:
        "Load a data-rate example: a push-broom imager's sensor → FPGA → DDR4 + NAND path. The Data tab offers a second one: frame camera + SDR → eMMC → X-band downlink",
      run: () =>
        confirmDiscard() && void api.example("data").then((p) => load(p, "data-example.json")),
    },
  ];
  const exportActions: Action[] = [
    {
      icon: <FileSpreadsheet size={14} />,
      label: "CSV",
      title:
        "Export every results table (power, connections, reliability, FMECA, data rates, issues) as one CSV file",
      run: () => void exportResults("csv"),
    },
    {
      icon: <FileSpreadsheet size={14} />,
      label: "Excel",
      title: "Export the results as an Excel workbook - a sheet per table",
      run: () => void exportResults("xlsx"),
    },
  ];
  const lookupOn = useLookupEnabled(); // off on the public site: nobody spends the owner's API credit
  const moreActions: Action[] = [
    {
      icon: <Cpu size={14} />,
      label: "Import KiCad",
      title: "Build the power tree from a KiCad schematic",
      run: onImportKicad,
    },
    ...(lookupOn
      ? [
          {
            icon: <Globe size={14} />,
            label: "Look up parts",
            title: "Look up part data online (Claude)",
            run: onLookup,
          },
        ]
      : []),
    {
      icon: <BookmarkPlus size={14} />,
      label: "Save part",
      title: "Save the selected block as a library part",
      run: () => void saveToLibrary(),
      disabled: selected.length !== 1,
    },
  ];
  const button = (a: Action) => (
    <ToolButton key={a.label} icon={a.icon} label={a.label} title={a.title} onClick={a.run} />
  );
  const save = fileActions[2];

  const missionYears = s.mission_unit === "y";
  const mission = Number(s.mission_h ?? 8760) / (missionYears ? 8760 : 1);
  return (
    <TipProvider>
      <Labels.Provider value={stage < 2}>
        <header
          ref={header}
          className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-slate-50 px-2 py-1"
        >
          <div
            className="mr-2 flex min-w-0 items-center gap-1.5 font-semibold text-slate-800"
            title={`Grace - ${TAGLINE}`}
          >
            <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="h-5 w-5" />{" "}
            {!compact && "Grace"}
            <span
              className={`${compact ? "max-w-24" : "max-w-40"} truncate text-xs font-normal text-slate-500`}
              title={fileName ?? "untitled"}
            >
              {fileName ?? "untitled"}
              {dirty && " *"}
            </span>
          </div>
          <WorkspaceSwitch />
          {compact ? (
            <>
              <ToolMenu icon={<FileText size={14} />} label="File" actions={fileActions} />
              <ToolMenu
                icon={<FileSpreadsheet size={14} />}
                label="Export"
                actions={exportActions}
              />
              <ToolMenu icon={<MoreHorizontal size={14} />} label="More" actions={moreActions} />
            </>
          ) : stage === 1 ? (
            <>
              <ToolMenu
                icon={<FileText size={14} />}
                label="File"
                actions={fileActions.filter((a) => a !== save)}
              />
              {button(save)}
              <ToolMenu
                icon={<FileSpreadsheet size={14} />}
                label="Export"
                actions={exportActions}
              />
            </>
          ) : (
            [...fileActions, ...exportActions].map(button)
          )}
          {!compact && (
            <>
              <span className="mx-1 h-5 w-px bg-slate-300" />
              {moreActions.map((a) => (
                <ToolButton
                  key={a.label}
                  icon={a.icon}
                  label={a.label}
                  title={a.title}
                  onClick={a.run}
                  disabled={a.disabled}
                />
              ))}
            </>
          )}
          <span className="mx-1 h-5 w-px bg-slate-300" />
          <ToolButton
            icon={<Undo2 size={14} />}
            name="Undo"
            title="Ctrl/⌘+Z"
            onClick={undo}
            disabled={!past}
          />
          <ToolButton
            icon={<Redo2 size={14} />}
            name="Redo"
            title="Ctrl/⌘+Shift+Z"
            onClick={redo}
            disabled={!future}
          />
          <span className="mx-1 h-5 w-px bg-slate-300" />
          <ViewToggles />
          {/* pinned to the right end of the row (ml-auto takes only spare space, so wrapping is still measured) */}
          <div ref={lastButton} className="ml-auto flex items-center gap-0.5">
            {compact && (
              <Tip
                name={settingsOpen ? "Hide settings" : "Settings"}
                detail="Scenario, ambient, mission…"
              >
                <button
                  className={`rounded p-1 ${settingsOpen ? "bg-slate-200 text-slate-800" : "text-slate-500 hover:bg-slate-200"}`}
                  aria-pressed={settingsOpen}
                  aria-label="Settings"
                  onClick={toggleSettings}
                >
                  <SlidersHorizontal size={14} />
                </button>
              </Tip>
            )}
            {!compact && (
              <Tip
                name={fold ? "Unfold toolbar" : "Fold toolbar"}
                detail={
                  fold
                    ? "Show the button labels"
                    : stage === 2
                      ? "Icons only - folded for now because the labels don't fit"
                      : "Icons only; hover a button for its name"
                }
              >
                <button
                  className="rounded p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
                  aria-pressed={fold}
                  aria-label={fold ? "Unfold toolbar" : "Fold toolbar"}
                  onClick={toggleFold}
                >
                  {fold ? <ChevronsRight size={14} /> : <ChevronsLeft size={14} />}
                </button>
              </Tip>
            )}
            <ToolButton
              icon={<Info size={14} />}
              label="About"
              title="Version, licence and the open-source software Grace uses"
              onClick={onAbout}
            />
          </div>
          <div
            className="flex basis-full flex-wrap items-center gap-2 text-xs text-slate-600"
            style={{ paddingLeft: Math.max(canvasLeft - 8, 0) }} // minus the header's own 8 px padding
          >
            {(!compact || settingsOpen) && (
              <>
                <label className="flex items-center gap-1">
                  Scenario
                  <select
                    className={field}
                    value={text(s.scenario, "typ")}
                    onChange={(e) => set("scenario", e.target.value)}
                  >
                    <option value="typ">typical</option>
                    <option value="max">max</option>
                  </select>
                </label>
                <label
                  className="flex items-center gap-1"
                  title="Voltage uncontrolled sources output"
                >
                  Source corner
                  <select
                    className={field}
                    value={text(s.source_corner, "typ")}
                    onChange={(e) => set("source_corner", e.target.value)}
                  >
                    <option>min</option>
                    <option>typ</option>
                    <option>max</option>
                  </select>
                </label>
                <label className="flex items-center gap-1">
                  System state
                  <select
                    className={field}
                    value={text(s.active_system_state)}
                    onChange={(e) => {
                      if (e.target.value === "__add") {
                        const n = prompt("New system state (operating mode), e.g. STANDBY")?.trim();
                        if (n && !project.system_states.includes(n))
                          edit((p) => ({
                            ...p,
                            system_states: [...p.system_states, n],
                            settings: { ...p.settings, active_system_state: n },
                          }));
                      } else set("active_system_state", e.target.value || null);
                    }}
                  >
                    <option value="">Base</option>
                    {project.system_states.map((st) => (
                      <option key={st}>{st}</option>
                    ))}
                    <option value="__add">+ Add state…</option>
                  </select>
                </label>
                <label className="flex items-center gap-1">
                  Ambient
                  <input
                    className={`${field} w-14 text-right`}
                    type="number"
                    step="1"
                    value={Number(s.ambient_c ?? 25)}
                    onChange={(e) => set("ambient_c", Number(e.target.value))}
                  />
                  °C
                </label>
                <label className="flex items-center gap-1">
                  Mission
                  <input
                    className={`${field} w-20 text-right`}
                    type="number"
                    step={missionYears ? 0.5 : 100}
                    value={Number(mission.toFixed(missionYears ? 2 : 0))}
                    onChange={(e) =>
                      set(
                        "mission_h",
                        Math.max(Number(e.target.value), 0.01) * (missionYears ? 8760 : 1),
                      )
                    }
                  />
                  <select
                    className={field}
                    value={missionYears ? "y" : "h"}
                    onChange={(e) => set("mission_unit", e.target.value)}
                  >
                    <option value="h">hours</option>
                    <option value="y">years</option>
                  </select>
                </label>
                <label
                  className="flex items-center gap-1"
                  title="Thermal derating of MTBF/FIT (Arrhenius)"
                >
                  <input
                    type="checkbox"
                    checked={s.thermal_derating !== false}
                    onChange={(e) => set("thermal_derating", e.target.checked)}
                  />
                  Arrhenius
                </label>
                <label className="flex items-center gap-1" title="Show part numbers on blocks">
                  <input
                    type="checkbox"
                    checked={s.show_mpn !== false}
                    onChange={(e) => set("show_mpn", e.target.checked)}
                  />
                  Part nos.
                </label>
              </>
            )}
            <div className={compact ? "w-full" : "ml-auto pl-4"}>{summary}</div>
          </div>
        </header>
      </Labels.Provider>
    </TipProvider>
  );
}
