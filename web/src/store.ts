import { create } from "zustand";
import { persist } from "zustand/middleware";
import { newProject } from "./project";
import type { Project } from "./types";

const HISTORY = 100;

interface State {
  project: Project;
  fileName: string | null;
  dirty: boolean;
  past: Project[];
  future: Project[];
  selected: string[]; // block ids
  selectedEdge: string | null; // edge id, see edgeId()
  /** Apply an edit (undoable). */
  edit: (fn: (p: Project) => Project) => void;
  /** Replace the whole project (new / open / import) - clears history. */
  load: (p: Project, fileName?: string | null) => void;
  markSaved: (fileName: string) => void;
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
      dirty: false,
      past: [],
      future: [],
      selected: [],
      selectedEdge: null,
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
      load: (p, fileName = null) =>
        set({
          project: p,
          fileName,
          dirty: false,
          past: [],
          future: [],
          selected: [],
          selectedEdge: null,
        }),
      markSaved: (fileName) => set({ fileName, dirty: false }),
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
      name: "powertree-project", // the open project survives a reload (browser storage only)
      partialize: (s) => ({ project: s.project, fileName: s.fileName, dirty: s.dirty }),
    },
  ),
);
