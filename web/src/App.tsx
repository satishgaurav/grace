import { ReactFlowProvider } from "@xyflow/react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Canvas } from "./components/Canvas";
import { Palette } from "./components/Palette";
import { PropertiesPanel } from "./components/PropertiesPanel";
import { ResultsPanel } from "./components/ResultsPanel";
import { Toolbar } from "./components/Toolbar";
import { useAnalysis, useLibrary, useSchema } from "./hooks";
import { useStore } from "./store";

const KiCadImportDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.KiCadImportDialog })),
);
const PartLookupDialog = lazy(() =>
  import("./components/Dialogs").then((m) => ({ default: m.PartLookupDialog })),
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
  const [lookup, setLookup] = useState<string | null>(null);
  const [left, startLeft] = useResizable(220, 140, "x");
  const [right, startRight] = useResizable(340, 240, "x", true);
  const [bottom, startBottom] = useResizable(260, 120, "y", true);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || (e.target as HTMLElement).closest("input, textarea, select"))
        return;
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
          canvasLeft={left + 4} // palette width + its resize handle
        />
        {schema.isError && (
          <div className="bg-red-50 px-3 py-1 text-xs text-red-700">
            Cannot reach the PowerTree server ({schema.error.message}). Start it with{" "}
            <code>uv run powertree-web</code>.
          </div>
        )}
        <div className="flex min-h-0 flex-1">
          <aside className="shrink-0 border-r border-slate-200" style={{ width: left }}>
            <Palette library={library.data} schema={schema.data} />
          </aside>
          <div className="w-1 cursor-col-resize hover:bg-blue-200" onPointerDown={startLeft} />
          <main className="flex min-w-0 flex-1 flex-col">
            <div className="min-h-0 flex-1">
              <Canvas
                analysis={analysis.data?.analysis}
                schema={schema.data}
                library={library.data}
              />
            </div>
            <div className="h-1 cursor-row-resize hover:bg-blue-200" onPointerDown={startBottom} />
            <div className="shrink-0 border-t border-slate-200" style={{ height: bottom }}>
              <ResultsPanel
                data={analysis.data}
                error={analysis.error}
                loading={analysis.isFetching}
              />
            </div>
          </main>
          <div className="w-1 cursor-col-resize hover:bg-blue-200" onPointerDown={startRight} />
          <aside
            className="shrink-0 overflow-y-auto border-l border-slate-200"
            style={{ width: right }}
          >
            <PropertiesPanel schema={schema.data} />
          </aside>
        </div>
      </div>
      <Suspense fallback={null}>
        {kicadOpen && (
          <KiCadImportDialog
            open
            onOpenChange={setKicadOpen}
            onLookup={(parts) => setLookup(parts.join("\n"))}
          />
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
