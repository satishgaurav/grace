import { afterEach, beforeEach, describe, expect, it, vi } from "vite-plus/test";
import {
  openHandoff,
  openStartupProject,
  parseProject,
  saveProject,
  type FileHandle,
} from "./files";
import { newProject } from "./project";
import { useNotice, useStore } from "./store";
import type { Project } from "./types";

/** A stand-in for a file on disk, as the File System Access API hands it out. */
function fakeFile(name: string) {
  const writes: string[] = [];
  const handle: FileHandle = {
    name,
    getFile: async () => new File([writes.at(-1) ?? ""], name),
    createWritable: async () => {
      let buf = "";
      return {
        write: async (d) => void (buf += typeof d === "string" ? d : ""), // the app writes text
        close: async () => void writes.push(buf),
      };
    },
  };
  return { handle, writes };
}

type W = Window & { showSaveFilePicker?: unknown };

beforeEach(() => useStore.getState().load({ ...newProject(), system_states: ["A"] }));
afterEach(() => {
  delete (window as W).showSaveFilePicker;
  vi.restoreAllMocks();
});

describe("opening a project file", () => {
  it("fills in what files from older versions lack", () => {
    const old = { version: 1, settings: { ambient_c: 40 }, blocks: [], connections: [] };
    const p = parseProject(JSON.stringify(old));
    expect(p.signal_links).toEqual([]);
    expect(p.system_states).toEqual([]);
    expect(p.redundancy_groups).toEqual([]);
    expect(p.settings.ambient_c).toBe(40);
    expect(p.settings.mission_h).toBe(8760);
  });
});

describe("Save / Save as with the File System Access API", () => {
  it("Save asks where only the first time, then writes back to the same file", async () => {
    const a = fakeFile("board.json");
    const pick = vi.fn(async () => a.handle);
    (window as W).showSaveFilePicker = pick;
    useStore.getState().edit((p) => ({ ...p, system_states: ["A", "B"] }));
    await saveProject();
    expect(pick).toHaveBeenCalledTimes(1);
    expect(JSON.parse(a.writes[0]).system_states).toEqual(["A", "B"]);
    expect(useStore.getState()).toMatchObject({ fileName: "board.json", dirty: false });

    useStore.getState().edit((p) => ({ ...p, system_states: ["C"] }));
    expect(useStore.getState().dirty).toBe(true);
    await saveProject();
    expect(pick).toHaveBeenCalledTimes(1); // no dialog the second time
    expect(useNotice.getState().text).toBe("Saved to board.json");
    expect(JSON.parse(a.writes[1]).system_states).toEqual(["C"]);
    expect(useStore.getState().dirty).toBe(false);
  });

  it("Save as always asks, and Save then follows the new file", async () => {
    const a = fakeFile("board.json");
    const b = fakeFile("board-rev-b.json");
    const pick = vi
      .fn(async () => a.handle)
      .mockResolvedValueOnce(a.handle)
      .mockResolvedValueOnce(b.handle);
    (window as W).showSaveFilePicker = pick;
    await saveProject();
    await saveProject({ as: true });
    expect(pick).toHaveBeenCalledTimes(2);
    expect(pick.mock.calls[1]).toMatchObject([{ suggestedName: "board.json" }]);
    await saveProject();
    expect(pick).toHaveBeenCalledTimes(2);
    expect([a.writes.length, b.writes.length]).toEqual([1, 2]);
    expect(useStore.getState().fileName).toBe("board-rev-b.json");
    await saveProject({ as: true });
    expect(useNotice.getState().text).toBe("Saved as board.json"); // the dialog's third answer
  });

  it("cancelling the dialog changes nothing", async () => {
    (window as W).showSaveFilePicker = vi.fn(async () => {
      throw new DOMException("cancelled", "AbortError");
    });
    const alert = vi.spyOn(window, "alert").mockImplementation(() => {});
    useStore.getState().edit((p) => ({ ...p, system_states: ["X"] }));
    await saveProject();
    expect(useStore.getState()).toMatchObject({ fileName: null, dirty: true });
    expect(alert).not.toHaveBeenCalled();
  });
});

describe("Save where the browser can't write files (download)", () => {
  it("asks for a name the first time, then downloads under that name", async () => {
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicks.push(this.download);
    });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const ask = vi.spyOn(window, "prompt").mockReturnValue("sensor board");
    await saveProject();
    await saveProject();
    expect(ask).toHaveBeenCalledTimes(1);
    expect(clicks).toEqual(["sensor board.json", "sensor board.json"]);
    expect(useNotice.getState()).toMatchObject({ tone: "warn" });
    expect(useNotice.getState().text).toMatch(/can't write back to a file/);
    expect(useStore.getState()).toMatchObject({ fileName: "sensor board.json", dirty: false });
  });
});

describe("a remembered file after a reload", () => {
  it("asks the browser for permission once, then writes to the same file without a save dialog", async () => {
    const a = fakeFile("board.json");
    const ask = vi.fn(async () => "granted" as PermissionState);
    const handle = {
      ...a.handle,
      queryPermission: async () => "prompt" as PermissionState,
      requestPermission: ask,
    };
    const pick = vi.fn(async () => a.handle);
    (window as W).showSaveFilePicker = pick;
    useStore.getState().load(newProject(), "board.json", handle); // as restoreOpenFile() re-attaches it
    await saveProject();
    expect(ask).toHaveBeenCalledWith({ mode: "readwrite" });
    expect(pick).not.toHaveBeenCalled();
    expect(a.writes).toHaveLength(1);
  });

  it("falls back to the save dialog if writing the remembered file is refused", async () => {
    const a = fakeFile("board.json");
    const b = fakeFile("elsewhere.json");
    const handle = {
      ...a.handle,
      queryPermission: async () => "prompt" as PermissionState,
      requestPermission: async () => "denied" as PermissionState,
    };
    const pick = vi.fn(async () => b.handle);
    (window as W).showSaveFilePicker = pick;
    useStore.getState().load(newProject(), "board.json", handle);
    await saveProject();
    expect(pick).toHaveBeenCalledTimes(1);
    expect([a.writes.length, b.writes.length]).toEqual([0, 1]);
  });
});

describe("the project shown on start-up", () => {
  const example = { ...newProject(), blocks: [{ id: "S" }] } as unknown as Project;

  it("is the example when nothing is open", async () => {
    history.replaceState(null, "", "/");
    useStore.getState().load(newProject());
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify(example)));
    await openStartupProject();
    expect(fetchMock).toHaveBeenCalledWith("/api/example", undefined);
    expect(useStore.getState()).toMatchObject({ fileName: "example.json", dirty: false });
    expect(useStore.getState().project.blocks).toHaveLength(1);
  });

  it("keeps the project open last time", async () => {
    history.replaceState(null, "", "/");
    useStore.getState().load(example, "mine.json");
    const fetchMock = vi.spyOn(globalThis, "fetch");
    await openStartupProject();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(useStore.getState().fileName).toBe("mine.json");
  });
});

describe("opening a project handed over by `grace <file>`", () => {
  it("loads the ?open= project once and removes the token from the address", async () => {
    history.replaceState(null, "", "/?open=tok123");
    const project = { ...newProject(), system_states: ["FROM_KICAD"] };
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(
          JSON.stringify({ project, name: "mini.json", note: "Imported mini.kicad_pro: 3 blocks" }),
        ),
      );
    await openHandoff();
    expect(fetchMock).toHaveBeenCalledWith("/api/handoff/tok123", undefined);
    expect(window.location.search).toBe("");
    expect(useStore.getState()).toMatchObject({ fileName: "mini.json", dirty: false });
    expect(useStore.getState().project.system_states).toEqual(["FROM_KICAD"]);
    expect(useNotice.getState().text).toBe("Imported mini.kicad_pro: 3 blocks");
  });
});
