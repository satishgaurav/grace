import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vite-plus/test";
import App from "./App";
import { addGroup, addLink, connect, newProject, wireParallel } from "./project";
import { useStore } from "./store";
import type { Block, Kind, Project } from "./types";

// what a browser has and jsdom doesn't, for React Flow and the layout hooks
beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  globalThis.DOMMatrixReadOnly ??= class {
    m22 = 1;
  } as unknown as typeof DOMMatrixReadOnly;
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const block = (id: string, kind: Kind, ports: Block["ports"]): Block => ({
  id,
  kind,
  name: id,
  x: 0,
  y: 0,
  scale: 1,
  state_overrides: {},
  params: {},
  ports,
});

/** A bit of everything the canvas draws: wires, a redundancy group wired in parallel, a signal and a data link. */
function busyProject(): Project {
  const out = { name: "VOUT", vout: 3.3, mode: "switching" };
  let p: Project = {
    ...newProject(),
    blocks: [
      block("S", "source", [{ name: "12V", v: 12 }]),
      block("B1", "regulator", [out]),
      block("B2", "regulator", [out]),
      block("MCU", "load", [{ name: "VDD", vnom: 3.3, typ: 0.1, max: 0.1 }]),
      block("SENSOR", "load", [{ name: "VDD", vnom: 3.3, typ: 0.1, max: 0.1 }]),
    ],
  };
  for (const [src, dst] of [
    ["S", "B1"],
    ["S", "B2"],
    ["B1", "MCU"],
    ["B1", "SENSOR"],
  ])
    p = connect(p, { src, src_port: 0, dst, dst_port: 0 });
  p = addGroup(p, [["B1"], ["B2"]], { name: "G", k: 1, mode: "standby" });
  p = wireParallel(p, p.redundancy_groups![0].id).project;
  p = addLink(p, "MCU", "SENSOR", "EN");
  // ... and a data link, drawn without results while the server is away
  p = addLink(p, "SENSOR", "MCU", "pixels");
  p.signal_links![1] = { ...p.signal_links![1], data: true, standard: "SpaceWire", lanes: 1 };
  p.blocks = p.blocks.map((b) =>
    b.id === "SENSOR" ? { ...b, params: { ...b.params, data_role: "producer" } } : b,
  );
  return p;
}

async function renderApp() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={qc}>
        <App />
      </QueryClientProvider>,
    );
  });
}

/** A server answering /api/health with ``lookup`` and nothing else. */
const serverWithLookup = (lookup: boolean) =>
  vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (url) =>
      (url instanceof Request ? url.url : url.toString()).endsWith("/api/health")
        ? new Response(JSON.stringify({ ok: true, version: "0", lookup }))
        : Promise.reject(new Error("offline")),
    );

describe("the paid online part lookup", () => {
  it("is not offered when the server has it off, or hasn't said", async () => {
    serverWithLookup(false);
    useStore.getState().load(newProject());
    await renderApp();
    await act(async () => {});
    expect(screen.queryByRole("button", { name: "Look up parts" })).toBeNull();
  });

  it("is offered only when the server says it is on", async () => {
    serverWithLookup(true);
    useStore.getState().load(newProject());
    await renderApp();
    expect(await screen.findByRole("button", { name: "Look up parts" })).toBeTruthy();
  });
});

describe("the whole app", () => {
  it("draws the canvas, toolbar and panels without crashing, in every wires view", async () => {
    // the server isn't there: the app must still draw (and say so)
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("offline"));
    useStore.getState().load(busyProject(), "busy.json");
    await renderApp();
    expect(screen.getByRole("button", { name: "About" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Look up parts" })).toBeNull(); // no server, no lookup
    expect(await screen.findByText(/Cannot reach the PowerTree server/)).toBeTruthy();
    for (const view of ["Signal", "Power", "Data", "Both"]) {
      await act(async () => fireEvent.click(screen.getByRole("radio", { name: view })));
      expect(screen.getByRole("radio", { name: view }).getAttribute("aria-checked")).toBe("true");
    }
  });
});
