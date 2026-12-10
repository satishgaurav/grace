// Open / Save / Save as for project files. Where the browser has the File System Access API (Chrome, Edge),
// Save writes straight back to the open file; elsewhere (Firefox, Safari) saving downloads the file.
import { api } from "./api";
import { newProject } from "./project";
import { untangleImport } from "./untangle";
import { useNotice, useStore } from "./store";
import type { Project } from "./types";

// The parts of the File System Access API used here (not in TypeScript's DOM typings).
interface Writable {
  write(data: Blob | string): Promise<void>;
  close(): Promise<void>;
}
export interface FileHandle {
  readonly name: string;
  getFile(): Promise<File>;
  createWritable(): Promise<Writable>;
  // after a reload the browser asks again before a remembered file may be written
  queryPermission?(o: { mode: "readwrite" }): Promise<PermissionState>;
  requestPermission?(o: { mode: "readwrite" }): Promise<PermissionState>;
}
interface PickerOptions {
  suggestedName?: string;
  types?: { description: string; accept: Record<string, string[]> }[];
  multiple?: boolean;
}
type PickerWindow = Window & {
  showSaveFilePicker?: (o: PickerOptions) => Promise<FileHandle>;
  showOpenFilePicker?: (o: PickerOptions) => Promise<FileHandle[]>;
};

const picker = () => window as PickerWindow;
const TYPES = [{ description: "Grace project", accept: { "application/json": [".json"] } }];

/** True where Save can write back to the open file instead of downloading a copy. */
export const canWriteFiles = () => typeof picker().showSaveFilePicker === "function";

const cancelled = (e: unknown) => e instanceof DOMException && e.name === "AbortError";

export function parseProject(text: string): Project {
  const p = JSON.parse(text) as Project;
  if (!Array.isArray(p.blocks)) throw new Error("not a Grace project");
  if (!/^[0-9a-f]{32}$/.test(p.id ?? "")) p.id = newProject().id;
  // files from older versions lack the lists added since (system states, signal links, redundancy groups)
  const fresh = newProject();
  return { ...fresh, ...p, settings: { ...fresh.settings, ...p.settings } };
}

/** Open with the browser's file picker (remembering the file for Save). Returns false where that picker isn't
 * available, so the caller falls back to an <input type="file">. */
export async function openWithPicker(): Promise<boolean> {
  const show = picker().showOpenFilePicker;
  if (!show) return false;
  try {
    const [handle] = await show({ types: TYPES });
    const p = parseProject(await (await handle.getFile()).text());
    useStore.getState().load(p, handle.name, handle);
  } catch (e) {
    if (!cancelled(e)) alert(`Cannot open the file: ${(e as Error).message}`);
  }
  return true;
}

function download(name: string, data: string | Blob) {
  const blob = typeof data === "string" ? new Blob([data], { type: "application/json" }) : data;
  const url = URL.createObjectURL(blob);
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  URL.revokeObjectURL(url);
}

const withJson = (name: string) => (/\.json$/i.test(name) ? name : `${name}.json`);

// -- remembering the open file across reloads ----------------------------------------------------------
// The project itself is kept in localStorage (store.ts); its file handle can't be, but IndexedDB can hold it.
const DB = "grace";
const STORE = "files";

function withStore<T>(
  mode: IDBTransactionMode,
  fn: (s: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onerror = () => reject(req.error);
    req.onsuccess = () => {
      const r = fn(req.result.transaction(STORE, mode).objectStore(STORE));
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    };
  });
}

const hasIdb = () => typeof indexedDB !== "undefined";

/** Keep the open file's handle in IndexedDB so Save still writes to it after a reload. */
export function rememberOpenFile(): () => void {
  return useStore.subscribe((s, prev) => {
    if (s.fileHandle === prev.fileHandle || !hasIdb()) return;
    const h = s.fileHandle;
    const write = h
      ? withStore("readwrite", (st) => st.put(h, "current"))
      : withStore("readwrite", (st) => st.delete("current"));
    void write.catch(() => {}); // not essential - Save would just ask where to save
  });
}

/** On start-up: re-attach the file the remembered project came from (same name), so Save writes to it. */
export async function restoreOpenFile(): Promise<void> {
  if (!hasIdb() || !canWriteFiles()) return;
  try {
    const h = await withStore<FileHandle | undefined>("readonly", (st) => st.get("current"));
    const { fileName, fileHandle } = useStore.getState();
    if (h && !fileHandle && h.name === fileName) useStore.setState({ fileHandle: h });
  } catch {
    // no stored handle - fine
  }
}

/** Permission to write a remembered file (asked once per session by the browser); false if refused. */
async function mayWrite(h: FileHandle): Promise<boolean> {
  if (!h.queryPermission || (await h.queryPermission({ mode: "readwrite" })) === "granted")
    return true;
  return (await h.requestPermission?.({ mode: "readwrite" })) === "granted";
}

/** Save: write to the open file (asking where only the first time). Save as: always ask for a new file. */
export async function saveProject({ as = false } = {}): Promise<void> {
  const { project, fileName, fileHandle, markSaved } = useStore.getState();
  const text = JSON.stringify(project, null, 2);
  const show = picker().showSaveFilePicker;
  try {
    if (show) {
      const current = !as && fileHandle && (await mayWrite(fileHandle)) ? fileHandle : null;
      const handle =
        current ?? (await show({ suggestedName: fileName ?? "project.json", types: TYPES }));
      const out = await handle.createWritable();
      await out.write(text);
      await out.close();
      markSaved(handle.name, handle);
      useNotice.getState().show(current ? `Saved to ${handle.name}` : `Saved as ${handle.name}`);
      return;
    }
    const name = as || !fileName ? prompt("Save as", fileName ?? "project.json") : fileName;
    if (!name?.trim()) return;
    download(withJson(name.trim()), text);
    markSaved(withJson(name.trim()), null);
    useNotice
      .getState()
      .show(
        `Downloaded ${withJson(name.trim())} - this browser can't write back to a file, so Save and Save as both ` +
          "download. In Chrome or Edge, Save updates the open file in place.",
        "warn",
      );
  } catch (e) {
    if (!cancelled(e)) alert(`Cannot save: ${(e as Error).message}`);
  }
}

/** Download every results table (power, connections, reliability, FMECA, issues) as CSV or an Excel workbook. */
export async function exportResults(format: "csv" | "xlsx"): Promise<void> {
  const { project, fileName } = useStore.getState();
  const base = (fileName ?? "project").replace(/\.json$/i, "");
  try {
    download(`${base}-results.${format}`, await api.exportResults(project, format));
    useNotice.getState().show(`Exported ${base}-results.${format}`);
  } catch (e) {
    alert(`Cannot export: ${(e as Error).message}`);
  }
}

/** On start-up: open the project `grace <file>` (or a KiCad launcher) handed over in the ?open= link. */
/** On start-up: a project handed over by `grace <file>`, else the one open last time; with neither (a
 * first visit, or an empty canvas) the example, so there is something to look at. */
export async function openStartupProject(): Promise<void> {
  if (new URL(window.location.href).searchParams.has("open")) return openHandoff();
  if (useStore.getState().project.blocks.length) return;
  try {
    useStore.getState().load(await api.example(), "example.json");
  } catch {
    // server not reachable yet: stay on the empty canvas
  }
}

export async function openHandoff(): Promise<void> {
  const url = new URL(window.location.href);
  const token = url.searchParams.get("open");
  if (!token) return;
  url.searchParams.delete("open");
  history.replaceState(null, "", url); // the link works once; don't reopen it on a reload
  try {
    const { project, name, note } = await api.takeHandoff(token);
    if (useStore.getState().dirty && !confirm(`Discard unsaved changes and open ${name}?`)) return;
    const p = parseProject(JSON.stringify(project));
    // a KiCad design imported by `grace board.kicad_pro` (or a KiCad launcher): untangle its wiring
    useStore.getState().load(note.startsWith("Imported ") ? untangleImport(p) : p, name);
    useNotice.getState().show(note);
  } catch (e) {
    useNotice.getState().show(`Could not open the file: ${(e as Error).message}`, "warn");
  }
}
