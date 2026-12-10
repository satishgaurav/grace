import { create } from "zustand";
import { persist } from "zustand/middleware";
import { newProject } from "./project";
import type { FileHandle } from "./files";
import { setRateUnit } from "./format";
import { itemsOf, rootItem, showBoard } from "./system";
import type { Project } from "./types";

const HISTORY = 100;

// Grace was PowerTree: carry the project and view saved under the old names over (once, kept for the old app)
try {
  for (const k of ["project", "view"]) {
    const old = localStorage.getItem(`powertree-${k}`);
    if (old !== null && localStorage.getItem(`grace-${k}`) === null)
      localStorage.setItem(`grace-${k}`, old);
  }
} catch {
  // no storage (private window): nothing to carry over
}

interface State {
  project: Project;
  fileName: string | null;
  /** the open file, where the browser lets Save write back to it (not persisted) */
  fileHandle: FileHandle | null;
  dirty: boolean;
  past: Project[];
  future: Project[];
  selected: string[]; // block ids
  selectedEdge: string | null; // edge id, see edgeId()
  /** counts the projects loaded (the canvas frames each new one; not persisted) */
  loads: number;
  /** Apply an edit (undoable). */
  edit: (fn: (p: Project) => Project) => void;
  /** Show another item's board in the editor (see system.showBoard): not an edit, so no undo step. */
  swapBoard: (item: string | null) => void;
  /** Replace the whole project (new / open / import) - clears history. */
  load: (p: Project, fileName?: string | null, handle?: FileHandle | null) => void;
  markSaved: (fileName: string, handle: FileHandle | null) => void;
  undo: () => void;
  redo: () => void;
  select: (ids: string[]) => void;
  selectEdge: (id: string | null) => void;
}

export const edgeId = (c: { src: string; src_port: number; dst: string; dst_port: number }) =>
  `${c.src}:${c.src_port}->${c.dst}:${c.dst_port}`;

export const useStore = create<State>()(
  persist(
    (set, get) => ({
      project: newProject(),
      fileName: null,
      fileHandle: null,
      dirty: false,
      past: [],
      future: [],
      selected: [],
      selectedEdge: null,
      loads: 0,
      edit: (fn) => {
        const before = get().project;
        const after = fn(before);
        if (after === before) return;
        set({
          project: after,
          dirty: true,
          past: [...get().past.slice(-HISTORY + 1), before],
          future: [],
        });
      },
      swapBoard: (item) => {
        const p = get().project;
        const q = showBoard(p, item);
        if (q !== p) set({ project: q, selected: [], selectedEdge: null, loads: get().loads + 1 });
      },
      load: (p, fileName = null, handle = null) => {
        // a project opens at its top: the satellite's diagram, or the board when it has no product tree
        const items = itemsOf(p);
        useView.getState().go(rootItem(items), items.length ? "diagram" : "board");
        useSatellite.getState().select(null);
        set({
          project: p,
          fileName,
          fileHandle: handle,
          dirty: false,
          past: [],
          future: [],
          selected: [],
          selectedEdge: null,
          loads: get().loads + 1,
        });
      },
      markSaved: (fileName, handle) => set({ fileName, fileHandle: handle, dirty: false }),
      undo: () => {
        const { past, project, future } = get();
        if (!past.length) return;
        set({
          project: past[past.length - 1],
          past: past.slice(0, -1),
          future: [project, ...future],
          dirty: true,
        });
      },
      redo: () => {
        const { past, project, future } = get();
        if (!future.length) return;
        set({ project: future[0], future: future.slice(1), past: [...past, project], dirty: true });
      },
      select: (ids) => set({ selected: ids, selectedEdge: null }),
      selectEdge: (id) => set({ selectedEdge: id, selected: [] }),
    }),
    {
      name: "grace-project", // the open project survives a reload (browser storage only)
      partialize: (s) => ({ project: s.project, fileName: s.fileName, dirty: s.dirty }),
    },
  ),
);

// rates read in the project's chosen unit (format.bitRate / byteRate), set before anything renders them
setRateUnit(useStore.getState().project.settings.rate_unit);
useStore.subscribe((s) => setRateUnit(s.project.settings.rate_unit));

export type Pane = "minimap" | "palette" | "results" | "properties" | "arrange";

/** "system" follows the device's light / dark setting. */
export type WireMode = "both" | "power" | "signal" | "data";

export type Theme = "system" | "light" | "dark";

/** What the main area shows of the item navigated to: its diagram (its parts and the lines between them),
 * a discipline's own model of it - its board (electrical: power tree, reliability, data rates), its thermal
 * network - or its product tree as a table; or the mission (orbit, thermal cases, modes), the same for all. */
export type Tab = "diagram" | "board" | "thermal" | "table" | "mission";

interface ViewState {
  shown: Record<Pane, boolean>;
  theme: Theme;
  /** toolbar folded to icons only (labels in the tooltips) */
  foldToolbar: boolean;
  /** which wires the canvas shows in full; the others fade (see WireView) */
  wires: WireMode;
  setWires: (w: WireMode) => void;
  /** the item navigated to (null: the top) and what is shown of it */
  nav: { item: string | null; tab: Tab };
  go: (item: string | null, tab?: Tab) => void;
  toggle: (pane: Pane) => void;
  toggleTheme: () => void;
  toggleFoldToolbar: () => void;
}

/** Which panes are visible - a per-browser preference, kept apart from the project. */
export const useView = create<ViewState>()(
  persist(
    (set) => ({
      shown: { minimap: true, palette: true, results: true, properties: true, arrange: true },
      theme: "system",
      foldToolbar: false,
      wires: "both",
      setWires: (wires) => set({ wires }),
      nav: { item: null, tab: "board" },
      go: (item, tab) => set((v) => ({ nav: { item, tab: tab ?? v.nav.tab } })),
      toggle: (pane) => set((v) => ({ shown: { ...v.shown, [pane]: !v.shown[pane] } })),
      toggleTheme: () =>
        set((v) => ({
          theme: ({ system: "light", light: "dark", dark: "system" } as const)[v.theme],
        })),
      toggleFoldToolbar: () => set((v) => ({ foldToolbar: !v.foldToolbar })),
    }),
    {
      name: "grace-view",
      // version 0 always stored "light" (the old default), so it can't be told from a choice: follow the
      // device instead; a stored "dark" was picked on purpose and stays
      version: 1,
      migrate: (saved, version) => {
        const s = (saved ?? {}) as Partial<ViewState>;
        return (version < 1 && s.theme === "light" ? { ...s, theme: "system" } : s) as ViewState;
      },
      // a saved preference from before a pane existed keeps that pane at its default (shown)
      merge: (saved, current) => {
        const s = (saved ?? {}) as Partial<ViewState>;
        return { ...current, ...s, shown: { ...current.shown, ...s.shown } };
      },
    },
  ),
);

interface NoticeState {
  text: string | null;
  tone: "ok" | "warn";
  show: (text: string, tone?: "ok" | "warn") => void;
}

let noticeTimer: ReturnType<typeof setTimeout> | undefined;

/** A short message after an action (e.g. where Save wrote the file); clears itself. */
export const useNotice = create<NoticeState>()((set) => ({
  text: null,
  tone: "ok",
  show: (text, tone = "ok") => {
    clearTimeout(noticeTimer);
    set({ text, tone });
    noticeTimer = setTimeout(() => set({ text: null }), tone === "warn" ? 8000 : 3500);
  },
}));

/** The data-rate calculation sheet: open or not, and the section to show (a block's or link's, or the top). */
export const useCalcSheet = create<{
  open: boolean;
  focus: string | null;
  show: (focus?: string | null) => void;
  close: () => void;
}>()((set) => ({
  open: false,
  focus: null,
  show: (focus = null) => set({ open: true, focus }),
  close: () => set({ open: false }),
}));

/** The product-tree item, or the pair of items' lines, selected on a diagram or in the table (not persisted). */
export const useSatellite = create<{
  selected: string | null;
  /** the line pair selected on a diagram (see system.diagramLines) */
  pair: string | null;
  select: (id: string | null) => void;
  selectPair: (key: string | null) => void;
}>()((set) => ({
  selected: null,
  pair: null,
  select: (selected) => set({ selected, pair: null }),
  selectPair: (pair) => set({ pair, selected: null }),
}));

/** The node or link selected on a thermal network (not persisted). */
export const useThermalSel = create<{
  node: string | null;
  link: string | null;
  selectNode: (id: string | null) => void;
  selectLink: (id: string | null) => void;
}>()((set) => ({
  node: null,
  link: null,
  selectNode: (node) => set({ node, link: null }),
  selectLink: (link) => set({ link, node: null }),
}));

/** Whether the review of a KiCad import's signal-link suggestions is open (see LinkSuggestionsDialog). */
export const useLinkReview = create<{ open: boolean; setOpen: (open: boolean) => void }>()(
  (set) => ({
    open: false,
    setOpen: (open) => set({ open }),
  }),
);

/** Small screens: the parts library and properties slide over the canvas instead of taking its width, and the
 * settings row folds away. Not persisted - each visit starts with the canvas clear. */
export const usePanels = create<{
  drawer: "palette" | "properties" | null;
  settings: boolean;
  toggleDrawer: (d: "palette" | "properties") => void;
  closeDrawer: () => void;
  toggleSettings: () => void;
}>()((set) => ({
  drawer: null,
  settings: false,
  toggleDrawer: (d) => set((s) => ({ drawer: s.drawer === d ? null : d })),
  closeDrawer: () => set({ drawer: null }),
  toggleSettings: () => set((s) => ({ settings: !s.settings })),
}));
