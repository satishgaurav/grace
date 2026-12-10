import { ReactFlowProvider } from "@xyflow/react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Canvas } from "./components/Canvas";
import { KpiBar, SystemKpis } from "./components/KpiBar";
import { Palette } from "./components/Palette";
import { PropertiesPanel } from "./components/PropertiesPanel";
import { CalcSheet } from "./components/CalcSheet";
import { NavBar } from "./components/NavBar";
import { MissionView } from "./components/MissionView";
import { SatelliteView } from "./components/SatelliteView";
import { ThermalView } from "./components/ThermalView";
import { boardItem, currentItem } from "./system";
import { ResultsPanel } from "./components/ResultsPanel";
import { Toolbar } from "./components/Toolbar";
import { X } from "lucide-react";
import {
  useAnalysis,
  useCompact,
  useLibrary,
  useMedium,
  useResolvedTheme,
  useSchema,
} from "./hooks";
import { copy, cut, duplicate, paste } from "./clipboard";
import { saveProject } from "./files";
import { useLinkReview, useNotice, usePanels, useStore, useView } from "./store";

const KiCadImportDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.KiCadImportDialog })),
);
const AboutDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.AboutDialog })),
);
const PartLookupDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.PartLookupDialog })),
);
const LinkSuggestionsDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.LinkSuggestionsDialog })),
);

function useResizable(initial: number, min: number, axis: "x" | "y", invert = false) {
  const [size, setSize] = useState(initial);
  const start = (e: React.PointerEvent) => {
    const origin = axis === "x" ? e.clientX : e.clientY;
    const from = size;
    const move = (ev: PointerEvent) => {
      const d = (axis === "x" ? ev.clientX : ev.clientY) - origin;
      setSize(Math.max(min, from + (invert ? -d : d)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  return [size, start] as const;
}

export default function App() {
  const schema = useSchema();
  const library = useLibrary();
  const analysis = useAnalysis();
  const [kicadOpen, setKicadOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [lookup, setLookup] = useState<string | null>(null);
  const compact = useCompact();
  const medium = useMedium();
  const drawer = usePanels((s) => s.drawer);
  const closeDrawer = usePanels((s) => s.closeDrawer);
  const [left, startLeft] = useResizable(medium ? 180 : 220, 140, "x");
  const [right, startRight] = useResizable(medium ? 280 : 340, 240, "x", true);
  const [bottom, startBottom] = useResizable(260, 120, "y", true);
  const shown = useView((s) => s.shown);
  const nav = useView((s) => s.nav);
  const project = useStore((s) => s.project);
  const here = currentItem(project, nav.item);
  const boardShown = boardItem(project);
  const onBoard = nav.tab === "board";
  useEffect(() => {
    // the Board tab edits the board of the item navigated to: bring it up to the project's top level
    if (onBoard && boardShown !== here) useStore.getState().swapBoard(here);
  }, [onBoard, boardShown, here]);
  const notice = useNotice();
  const suggestions = useStore((s) => s.project.link_suggestions);
  const review = useLinkReview();
  useEffect(() => {
    // a project just opened or imported with suggestions (an edit marks it dirty and doesn't reopen this)
    if (suggestions?.length && !useStore.getState().dirty) useLinkReview.getState().setOpen(true);
  }, [suggestions]);
  const theme = useResolvedTheme();
  useEffect(() => {
    // the "dark" class on <html> switches the palette (theme-dark.css); "light" matters too: without either,
    // React Flow's controls, minimap and wires follow the device's scheme, not the app's. index.html sets them
    // before the first paint, so a dark device doesn't flash white
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.classList.toggle("light", theme === "light");
  }, [theme]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey)) return;
      if (e.key.toLowerCase() === "s") {
        // Save / Save as - also while typing in a field: blur it first so its value is committed
        e.preventDefault();
        (document.activeElement as HTMLElement | null)?.blur();
        setTimeout(() => void saveProject({ as: e.shiftKey }), 0);
        return;
      }
      if ((e.target as HTMLElement).closest("input, textarea, select")) return; // normal text editing there
      const key = e.key.toLowerCase();
      // copy and paste act on the board's blocks: only while a board is shown
      const board = useView.getState().nav.tab === "board";
      const action = board ? { c: copy, x: cut, v: paste, d: duplicate }[key] : undefined;
      if (action && !e.shiftKey && !e.altKey) {
        if (action()) e.preventDefault(); // nothing selected / nothing copied: leave the key to the browser
        return;
      }
      if (e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) useStore.getState().redo();
        else useStore.getState().undo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <ReactFlowProvider>
      <div className="flex h-screen flex-col bg-white text-slate-900">
        <Toolbar
          onImportKicad={() => setKicadOpen(true)}
          onLookup={() => setLookup("")}
          onAbout={() => setAboutOpen(true)}
          canvasLeft={shown.palette && !compact ? left + 4 : 0} // palette width + its resize handle
          summary={
            onBoard ? (
              <KpiBar data={analysis.data} loading={analysis.isFetching} />
            ) : (
              <SystemKpis data={analysis.data?.system} loading={analysis.isFetching} />
            )
          }
        />
        {schema.isError && (
          <div className="bg-red-50 px-3 py-1 text-xs text-red-700">
            Cannot reach the Grace server ({schema.error.message}). Start it with{" "}
            <code>uv run grace-web</code>.
          </div>
        )}
        <NavBar />
        {nav.tab === "thermal" ? (
          <div className="min-h-0 flex-1">
            <ThermalView owner={here} schema={schema.data} result={analysis.data?.system} />
          </div>
        ) : nav.tab === "mission" ? (
          <div className="min-h-0 flex-1">
            <MissionView schema={schema.data} result={analysis.data?.system} />
          </div>
        ) : !onBoard ? (
          <div className="min-h-0 flex-1">
            <SatelliteView
              tab={nav.tab === "table" ? "table" : "diagram"}
              container={here}
              schema={schema.data}
              result={analysis.data?.system}
            />
          </div>
        ) : (
          <div className="relative flex min-h-0 flex-1">
            {compact && drawer && (
              // small screens: the parts library or properties slide over the canvas
              <div className="absolute inset-0 z-30 flex">
                <button
                  aria-label="Close panel"
                  className="absolute inset-0 bg-slate-900/30"
                  onClick={closeDrawer}
                />
                <aside
                  className={`relative flex w-[min(340px,88vw)] flex-col bg-white shadow-xl ${drawer === "properties" ? "ml-auto" : ""}`}
                >
                  <div className="flex items-center justify-between border-b border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700">
                    {drawer === "palette" ? "Parts library" : "Properties"}
                    <button
                      aria-label="Close panel"
                      className="rounded p-1 text-slate-500 hover:bg-slate-100"
                      onClick={closeDrawer}
                    >
                      <X size={14} />
                    </button>
                  </div>
                  <div className="min-h-0 flex-1 overflow-y-auto">
                    {drawer === "palette" ? (
                      <Palette library={library.data} schema={schema.data} />
                    ) : (
                      <PropertiesPanel schema={schema.data} />
                    )}
                  </div>
                </aside>
              </div>
            )}
            {shown.palette && !compact && (
              <>
                <aside className="shrink-0 border-r border-slate-200" style={{ width: left }}>
                  <Palette library={library.data} schema={schema.data} />
                </aside>
                <div
                  className="w-1 cursor-col-resize hover:bg-blue-200"
                  onPointerDown={startLeft}
                />
              </>
            )}
            <main className="flex min-w-0 flex-1 flex-col">
              <div className="min-h-0 flex-1">
                <Canvas
                  analysis={analysis.data?.analysis}
                  schema={schema.data}
                  library={library.data}
                  groupResults={analysis.data?.reliability.redundancy_groups}
                  dataResult={analysis.data?.data}
                />
              </div>
              {shown.results && (
                <>
                  <div
                    className="h-1 cursor-row-resize hover:bg-blue-200"
                    onPointerDown={startBottom}
                  />
                  <div
                    className="shrink-0 overflow-hidden border-t border-slate-200"
                    style={{ height: compact ? "38vh" : bottom }}
                  >
                    <ResultsPanel
                      data={analysis.data}
                      error={analysis.error}
                      loading={analysis.isFetching}
                    />
                  </div>
                </>
              )}
            </main>
            {shown.properties && !compact && (
              <>
                <div
                  className="w-1 cursor-col-resize hover:bg-blue-200"
                  onPointerDown={startRight}
                />
                <aside
                  className="shrink-0 overflow-y-auto border-l border-slate-200"
                  style={{ width: right }}
                >
                  <PropertiesPanel schema={schema.data} />
                </aside>
              </>
            )}
          </div>
        )}
      </div>
      {notice.text && (
        <div
          role="status"
          className={`fixed top-14 left-1/2 z-50 max-w-xl -translate-x-1/2 rounded px-3 py-1.5 text-xs shadow ${notice.tone === "warn" ? "bg-amber-100 text-amber-900" : "bg-slate-900 text-white"}`}
        >
          {notice.text}
        </div>
      )}
      <CalcSheet />
      <Suspense fallback={null}>
        {aboutOpen && <AboutDialog open onOpenChange={setAboutOpen} />}
        {kicadOpen && (
          <KiCadImportDialog
            open
            onOpenChange={setKicadOpen}
            onLookup={(parts) => setLookup(parts.join("\n"))}
          />
        )}
        {review.open && !kicadOpen && lookup === null && !!suggestions?.length && (
          <LinkSuggestionsDialog open onOpenChange={review.setOpen} />
        )}
        {lookup !== null && (
          <PartLookupDialog
            key={lookup}
            open
            onOpenChange={(o) => !o && setLookup(null)}
            initial={lookup}
          />
        )}
      </Suspense>
    </ReactFlowProvider>
  );
}
