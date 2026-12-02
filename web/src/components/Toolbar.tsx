import { useQueryClient } from "@tanstack/react-query";
import {
  BookmarkPlus,
  AlignHorizontalDistributeCenter,
  Cpu,
  Info,
  Map as MapIcon,
  Moon,
  Sun,
  PanelBottom,
  PanelLeft,
  PanelRight,
  FilePlus2,
  FileSpreadsheet,
  FolderOpen,
  Globe,
  Redo2,
  Save,
  SaveAll,
  Sparkles,
  Undo2,
} from "lucide-react";
import { useRef, type ReactNode } from "react";
import { api } from "../api";
import { canWriteFiles, exportResults, openWithPicker, parseProject, saveProject } from "../files";
import { text } from "../format";
import { newProject } from "../project";
import { useStore, useView, type Pane } from "../store";

const btn =
  "flex items-center gap-1 rounded px-2 py-1 text-xs text-slate-700 hover:bg-slate-200 disabled:opacity-40";
const field = "rounded border border-slate-300 bg-white px-1 py-0.5 text-xs";

function ToolButton({
  icon,
  label,
  onClick,
  disabled,
  title,
}: {
  icon: ReactNode;
  label?: string;
  onClick: () => void;
  disabled?: boolean;
  title: string;
}) {
  return (
    <button className={btn} onClick={onClick} disabled={disabled} title={title}>
      {icon}
      {label && <span className="hidden xl:inline">{label}</span>}
    </button>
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

/** Show / hide panes; an active button means the pane is shown. */
function ViewToggles() {
  const shown = useView((s) => s.shown);
  const toggle = useView((s) => s.toggle);
  const theme = useView((s) => s.theme);
  const toggleTheme = useView((s) => s.toggleTheme);
  return (
    <div className="flex items-center gap-0.5" role="group" aria-label="Show or hide panes">
      {PANES.map(({ pane, icon, label }) => (
        <button
          key={pane}
          aria-pressed={shown[pane]}
          title={`${shown[pane] ? "Hide" : "Show"} ${label.toLowerCase()}`}
          onClick={() => toggle(pane)}
          className={
            shown[pane]
              ? "rounded bg-slate-200 p-1 text-slate-800 hover:bg-slate-300"
              : "rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
          }
        >
          {icon}
        </button>
      ))}
      <button
        title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
        aria-label={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
        onClick={toggleTheme}
        className="ml-1 rounded p-1 text-slate-600 hover:bg-slate-200 hover:text-slate-900"
      >
        {theme === "light" ? <Moon size={14} /> : <Sun size={14} />}
      </button>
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
  const fileInput = useRef<HTMLInputElement>(null);
  const s = project.settings;
  const set = (key: string, v: unknown) =>
    edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }));
  const confirmDiscard = () => !dirty || confirm("Discard unsaved changes to the current project?");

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

  const missionYears = s.mission_unit === "y";
  const mission = Number(s.mission_h ?? 8760) / (missionYears ? 8760 : 1);
  return (
    <header className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-slate-50 px-2 py-1">
      <div className="mr-2 flex items-center gap-1.5 font-semibold text-slate-800">
        <img src="/favicon.svg" alt="" className="h-5 w-5" /> PowerTree
        <span
          className="max-w-40 truncate text-xs font-normal text-slate-500"
          title={fileName ?? "untitled"}
        >
          {fileName ?? "untitled"}
          {dirty && " *"}
        </span>
      </div>
      <ToolButton
        icon={<FilePlus2 size={14} />}
        label="New"
        title="New project"
        onClick={() => confirmDiscard() && load(newProject())}
      />
      <ToolButton
        icon={<FolderOpen size={14} />}
        label="Open"
        title="Open a project .json"
        onClick={() =>
          confirmDiscard() &&
          void openWithPicker().then((used) => used || fileInput.current?.click())
        }
      />
      <input
        ref={fileInput}
        type="file"
        accept=".json"
        className="hidden"
        onChange={(e) => void openFile(e.target.files?.[0]).finally(() => (e.target.value = ""))}
      />
      <ToolButton
        icon={<Save size={14} />}
        label="Save"
        title={
          !canWriteFiles()
            ? "Save - this browser can only download the project .json (Ctrl/⌘+S)"
            : fileHandle
              ? `Save to ${fileHandle.name} (Ctrl/⌘+S)`
              : "Save - not a file yet, so the first Save asks where (Ctrl/⌘+S)"
        }
        onClick={() => void saveProject()}
      />
      <ToolButton
        icon={<SaveAll size={14} />}
        label="Save as…"
        title="Save as a new file (Ctrl/⌘+Shift+S)"
        onClick={() => void saveProject({ as: true })}
      />
      <ToolButton
        icon={<Sparkles size={14} />}
        label="Example"
        title="Load the example project"
        onClick={() => confirmDiscard() && void api.example().then((p) => load(p, "example.json"))}
      />
      <ToolButton
        icon={<FileSpreadsheet size={14} />}
        label="CSV"
        title="Export every results table (power, connections, reliability, FMECA, issues) as one CSV file"
        onClick={() => void exportResults("csv")}
      />
      <ToolButton
        icon={<FileSpreadsheet size={14} />}
        label="Excel"
        title="Export the results as an Excel workbook - a sheet per table"
        onClick={() => void exportResults("xlsx")}
      />
      <span className="mx-1 h-5 w-px bg-slate-300" />
      <ToolButton
        icon={<Cpu size={14} />}
        label="Import KiCad"
        title="Build the power tree from a KiCad schematic"
        onClick={onImportKicad}
      />
      <ToolButton
        icon={<Globe size={14} />}
        label="Look up parts"
        title="Look up part data online (Claude)"
        onClick={onLookup}
      />
      <ToolButton
        icon={<BookmarkPlus size={14} />}
        label="Save part"
        title="Save the selected block as a library part"
        onClick={() => void saveToLibrary()}
        disabled={selected.length !== 1}
      />
      <span className="mx-1 h-5 w-px bg-slate-300" />
      <ToolButton
        icon={<Undo2 size={14} />}
        title="Undo (Ctrl+Z)"
        onClick={undo}
        disabled={!past}
      />
      <ToolButton
        icon={<Redo2 size={14} />}
        title="Redo (Ctrl+Shift+Z)"
        onClick={redo}
        disabled={!future}
      />
      <span className="mx-1 h-5 w-px bg-slate-300" />
      <ViewToggles />
      <ToolButton
        icon={<Info size={14} />}
        label="About"
        title="About PowerTree - version and open-source software"
        onClick={onAbout}
      />
      <div
        className="flex basis-full flex-wrap items-center gap-2 text-xs text-slate-600"
        style={{ paddingLeft: Math.max(canvasLeft - 8, 0) }} // minus the header's own 8 px padding
      >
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
        <label className="flex items-center gap-1" title="Voltage uncontrolled sources output">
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
              set("mission_h", Math.max(Number(e.target.value), 0.01) * (missionYears ? 8760 : 1))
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
        <label className="flex items-center gap-1" title="Thermal derating of MTBF/FIT (Arrhenius)">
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
        <div className="ml-auto pl-4">{summary}</div>
      </div>
    </header>
  );
}
