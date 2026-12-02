import { useQueryClient } from "@tanstack/react-query";
import {
  BookmarkPlus,
  Cpu,
  FilePlus2,
  FolderOpen,
  Globe,
  Redo2,
  Save,
  Sparkles,
  Undo2,
} from "lucide-react";
import { useRef, type ReactNode } from "react";
import { api } from "../api";
import { text } from "../format";
import { newProject } from "../project";
import { useStore } from "../store";
import type { Project } from "../types";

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

export function Toolbar({
  onImportKicad,
  onLookup,
  canvasLeft,
}: {
  onImportKicad: () => void;
  onLookup: () => void;
  /** x of the canvas's left edge: the settings row lines up with it */
  canvasLeft: number;
}) {
  const project = useStore((s) => s.project);
  const fileName = useStore((s) => s.fileName);
  const dirty = useStore((s) => s.dirty);
  const past = useStore((s) => s.past.length);
  const future = useStore((s) => s.future.length);
  const selected = useStore((s) => s.selected);
  const { edit, load, undo, redo, markSaved } = useStore.getState();
  const qc = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const s = project.settings;
  const set = (key: string, v: unknown) =>
    edit((p) => ({ ...p, settings: { ...p.settings, [key]: v } }));
  const confirmDiscard = () => !dirty || confirm("Discard unsaved changes to the current project?");

  const open = async (f: File | undefined) => {
    if (!f) return;
    try {
      const p = JSON.parse(await f.text()) as Project;
      if (!Array.isArray(p.blocks)) throw new Error("not a PowerTree project");
      if (!/^[0-9a-f]{32}$/.test(p.id ?? "")) p.id = newProject().id;
      load(p, f.name);
    } catch (e) {
      alert(`Cannot open ${f.name}: ${(e as Error).message}`);
    }
  };

  const save = () => {
    const name = fileName ?? "project.json";
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(project, null, 2)], { type: "application/json" }),
    );
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    a.click();
    URL.revokeObjectURL(url);
    markSaved(name);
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
        title="Open a project .json (desktop app files too)"
        onClick={() => confirmDiscard() && fileInput.current?.click()}
      />
      <input
        ref={fileInput}
        type="file"
        accept=".json"
        className="hidden"
        onChange={(e) => void open(e.target.files?.[0]).finally(() => (e.target.value = ""))}
      />
      <ToolButton
        icon={<Save size={14} />}
        label="Save"
        title="Download the project .json"
        onClick={save}
      />
      <ToolButton
        icon={<Sparkles size={14} />}
        label="Example"
        title="Load the example project"
        onClick={() => confirmDiscard() && void api.example().then((p) => load(p, "example.json"))}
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
      </div>
    </header>
  );
}
