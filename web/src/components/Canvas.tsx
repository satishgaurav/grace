import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  MarkerType,
  ViewportPortal,
  useReactFlow,
  type Connection as FlowConnection,
  type Edge,
  type EdgeChangeset,
  type NodeChangeset,
} from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState, type DragEvent } from "react";
import { bitRate, num, text } from "../format";
import {
  BLOCK_HEADER,
  BLOCK_ROW,
  addLink,
  blockFromTemplate,
  connectBus,
  groupBuses,
  groupsOf,
  minBarHeight,
  setBusOffset,
  connect,
  connectError,
  linkEdgeId,
  linkError,
  linksOf,
  removeBlocks,
  removeLink,
  sameConn,
  updateLink,
  addRoute,
  fnNodeId,
  isControlLine,
  lanesFor,
  parseFnNode,
  suggestStandard,
  removeRoute,
  removeStage,
  routesOf,
  stagesOf,
  updateStage,
} from "../project";
import { useCompact, useMedia, useMedium } from "../hooks";
import { linkPorts, sourceHandle, targetHandle, type Rect } from "../linkPorts";
import { edgeId, useStore, useView } from "../store";
import type {
  Analysis,
  DataResult,
  Connection,
  EdgeResult,
  GroupResult,
  PartTemplate,
  RedundancyGroup,
  Schema,
} from "../types";
import { ArrangeBar } from "./ArrangeBar";
import { ReactFlowCredit } from "./ReactFlowCredit";
import { WireView } from "./WireView";
import { BlockNode, type BlockNodeType } from "./BlockNode";
import { JunctionNode, type JunctionNodeType } from "./JunctionNode";
import { FuncNode, type FuncNodeType } from "./FuncNode";
import { FN_H, FN_W, layoutDataView, layoutFunctions, type FnLayout } from "../fnLayout";
import { setDataPlaces } from "../dataPlaces";
import { freeSpot, setDrawn, type Box as Rect2 } from "../placement";

export const PALETTE_MIME = "application/x-grace-part";
const nodeTypes = { block: BlockNode, junction: JunctionNode, func: FuncNode };

/** A new data link's interface until the user picks one (as datarate.link_defaults("SpaceWire")). */
/** Where a smooth-step line turns, 0..1 of the way along (read by React Flow's built-in edge, not in its types). */
const turn = (at: number | undefined) => ({ pathOptions: { stepPosition: at ?? 0.5 } });

/** A route edge's id on the canvas, and back. */
const routeKey = (block: string, from: string, to: string) => `route:${block}:${from}>${to}`;
function parseRouteKey(id: string): { block: string; from: string; to: string } | null {
  const m = /^route:([^:]+):(.+)>(.+)$/.exec(id);
  return m ? { block: m[1], from: m[2], to: m[3] } : null;
}

const SPACEWIRE = {
  standard: "SpaceWire",
  lane_rate: 200e6,
  lanes: 1,
  efficiency: 0.75,
  payload: "auto",
  share: 1,
} as const;

/** "V · A · W" over several wires on one rail (their currents and powers add up). */
function railLabel(rs: (EdgeResult | undefined)[]): string | undefined {
  const live = rs.filter((r): r is EdgeResult => !!r && r.v !== null);
  if (!live.length) return undefined;
  const i = live.reduce((a, r) => a + r.i, 0);
  const p = live.reduce((a, r) => a + r.p, 0);
  return `${num(live[0].v!)} V · ${num(i)} A · ${num(p)} W`;
}

const parseHandle = (h: string | null | undefined) => Number((h ?? "").split("-")[1] ?? 0);

type Box = { x: number; y: number; w: number; h: number };
const NO_GROUPS: RedundancyGroup[] = [];

function boxOf(ids: string[], at: (id: string) => Box | null, pad: number): Box | null {
  const boxes = ids.map(at).filter((b): b is Box => b !== null);
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((b) => b.x)) - pad;
  const y = Math.min(...boxes.map((b) => b.y)) - pad;
  return {
    x,
    y,
    w: Math.max(...boxes.map((b) => b.x + b.w)) + pad - x,
    h: Math.max(...boxes.map((b) => b.y + b.h)) + pad - y,
  };
}

/** Outlines of redundancy groups (dashed per branch, solid around the group) drawn in flow coordinates. */
function GroupOutlines({
  at,
  results,
}: {
  at: (id: string) => Box | null;
  results?: GroupResult[];
}) {
  // select the stored array itself: a fresh [] per call would re-render forever
  const groups = useStore((s) => s.project.redundancy_groups) ?? NO_GROUPS;
  return (
    <ViewportPortal>
      {groups.map((g) => {
        const outer = boxOf(g.branches.flat(), at, 28);
        if (!outer) return null;
        const res = results?.find((r) => r.name === g.name);
        return (
          <div
            key={g.id}
            className="pointer-events-none absolute"
            style={{
              transform: `translate(${outer.x}px, ${outer.y}px)`,
              width: outer.w,
              height: outer.h,
            }}
          >
            <div className="absolute inset-0 rounded-xl border-2 border-blue-400/70 bg-blue-500/5" />
            <div className="absolute -top-5 left-2 rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap text-white">
              {g.name} · {g.k}-of-{g.branches.length} {g.mode}
              {res && ` · R ${(res.r_mission * 100).toFixed(2)} %`}
            </div>
            {g.branches.map((br, i) => {
              const b = boxOf(br, at, 12);
              if (!b) return null;
              return (
                <div
                  key={i}
                  className="absolute rounded-lg border border-dashed border-blue-400"
                  style={{ left: b.x - outer.x, top: b.y - outer.y, width: b.w, height: b.h }}
                >
                  <span className="absolute -top-4 right-1 text-[9px] text-blue-700">
                    branch {i + 1}
                  </span>
                </div>
              );
            })}
          </div>
        );
      })}
    </ViewportPortal>
  );
}

export function Canvas({
  analysis,
  schema,
  library,
  groupResults,
  dataResult,
}: {
  analysis?: Analysis;
  schema?: Schema;
  library?: PartTemplate[];
  groupResults?: GroupResult[];
  dataResult?: DataResult;
}) {
  const dataLinks = dataResult?.links;
  // Wires view (WireView): the kind not being worked on fades; the Data view shows the data path only
  const wires = useView((s) => s.wires);
  const dataMode = wires === "data";
  // entering the Data view frames the data path
  const flow = useReactFlow();
  useEffect(() => {
    if (!dataMode) return;
    const p = useStore.getState().project;
    const ids = new Set([
      ...p.blocks.filter((b) => (b.params.data_role ?? "none") !== "none").map((b) => b.id),
      ...linksOf(p)
        .filter((l) => l.data)
        .flatMap((l) => [l.provider, l.dependent]),
    ]);
    if (!ids.size) return;
    // after the blocks have redrawn with their data figures (a different size)
    const t = setTimeout(
      () =>
        void flow.fitView({
          nodes: [...ids].map((id) => ({ id })),
          padding: 0.15,
          maxZoom: 1,
          duration: 300,
        }),
      250,
    );
    return () => clearTimeout(t);
  }, [dataMode, flow]);
  // a project just opened (Open, Example, a hand-off link): frame the whole of it once it has drawn
  const loads = useStore((s) => s.loads);
  useEffect(() => {
    if (!loads) return;
    const t = setTimeout(() => void flow.fitView({ padding: 0.1, maxZoom: 1 }), 150);
    return () => clearTimeout(t);
  }, [loads, flow]);
  const project = useStore((s) => s.project);
  const selected = useStore((s) => s.selected);
  const selectedEdge = useStore((s) => s.selectedEdge);
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const selectEdge = useStore((s) => s.selectEdge);
  const { screenToFlowPosition } = useReactFlow();
  const compact = useCompact();
  const medium = useMedium();
  const showMinimap = useView((s) => s.shown.minimap) && !compact; // no room for it on a phone
  // touch screens: a finger drag pans (there's no middle/right button); tap a block to select it
  const touch = useMedia("(pointer: coarse)");
  const wide = useMedia("(min-width: 1920px)"); // the React Flow pill is larger there
  const [toast, setToast] = useState<string | null>(null);
  // the junction wire last clicked: several drawn wires can stand for the same connection, so only this one
  // shows as selected (and is the one Delete removes)
  const [busPick, setBusPick] = useState<string | null>(null);
  const [dragPos, setDragPos] = useState<Record<string, { x: number; y: number }>>({});
  // a bus bar whose end is being dragged: its length and how far its top moved
  const [barSize, setBarSize] = useState<Record<string, { h: number; shift: number }>>({});
  // controlled mode: React Flow shows a node only once its measured size is handed back to it
  const [measured, setMeasured] = useState<Record<string, { width: number; height: number }>>({});

  const boxAt = (id: string): Box | null => {
    const b = project.blocks.find((x) => x.id === id);
    const m = measured[id];
    if (!b || !m) return null;
    const p = dragPos[id] ?? { x: b.x, y: b.y };
    return { x: p.x, y: p.y, w: m.width, h: m.height };
  };
  const showMpn = project.settings.show_mpn !== false;
  const ambient = Number(project.settings.ambient_c ?? 25);
  // a group's branches feeding the same inputs join at a junction on the group's edge (see groupBuses)
  const junctions = useMemo(() => {
    const at = (id: string): Box | null => {
      const b = project.blocks.find((x) => x.id === id);
      const m = measured[id];
      if (!b || !m) return null;
      const p = dragPos[id] ?? { x: b.x, y: b.y };
      return { x: p.x, y: p.y, w: m.width, h: m.height };
    };
    return groupBuses(project).flatMap((bus) => {
      const g = groupsOf(project).find((x) => x.id === bus.group);
      const outer = g && boxOf(g.branches.flat(), at, 28);
      const ys = bus.sources.map((s) => {
        const b = at(s.src);
        return b && b.y + BLOCK_HEADER + BLOCK_ROW * (s.src_port + 0.5);
      });
      if (!outer || ys.some((y) => y === null)) return []; // not measured yet: plain wires for now
      // a short bus bar outside the group, level with the middle of its branch outputs: the wires from the
      // branches curve in to it the way the wires to the inputs curve out
      const lo = Math.min(...(ys as number[]));
      const hi = Math.max(...(ys as number[]));
      const autoHeight = Math.max(32, (hi - lo) * 0.35 + 16);
      const top = (lo + hi) / 2 - autoHeight / 2;
      const src = project.blocks.find((b) => b.id === bus.sources[0].src);
      const v = Number(src?.ports[bus.sources[0].src_port]?.vout ?? src?.ports[0]?.v);
      // far enough out that the wires in have room for their full V · A · W label; the user can move it
      // (halfway to the nearest block it feeds when that is closer, so it doesn't land on top of it)
      const right = outer.x + outer.w;
      const ahead = bus.targets
        .map((t) => at(t.dst)?.x)
        .filter((x): x is number => x !== undefined && x > right);
      const gap = ahead.length ? (Math.min(...ahead) - right) / 2 : 150;
      const ideal = right + Math.min(150, Math.max(40, gap)) - 5;
      // not on top of a block: the nearest free spot to that (bar plus its caption, with a margin); if the
      // blocks leave no gap at all it stays where it was going to be and can be dragged clear
      const boxes = project.blocks.map((b) => at(b.id)).filter((x): x is Box => x !== null);
      const free = (x: number) =>
        !boxes.some(
          (b) =>
            x + 20 > b.x - 8 &&
            x - 10 < b.x + b.w + 8 &&
            top + autoHeight > b.y - 8 &&
            top - 22 < b.y + b.h + 8,
        );
      // spots up to ~400 px out, those before the blocks it feeds first, then the nearest to the ideal one
      const limit = ahead.length ? Math.min(...ahead) - 30 : right + 400;
      // (from inside the group's own margin, where it sits clear of the branch blocks)
      const spots = Array.from({ length: 82 }, (_, k) => right - 10 + k * 5).filter(free);
      const rank = (x: number) => (x <= limit ? 0 : 1e6) + Math.abs(x - ideal);
      const best = free(ideal) ? ideal : (spots.sort((p, q) => rank(p) - rank(q))[0] ?? ideal);
      const auto = { x: best, y: top };
      const off = g.bus_offsets?.[bus.key];
      const live = barSize[bus.id]; // its ends being dragged
      const placed = off ? { x: auto.x + off.dx, y: auto.y + off.dy } : auto;
      const height = Math.max(live?.h ?? off?.h ?? autoHeight, minBarHeight(ys.length));
      return [
        {
          bus,
          auto,
          off,
          position: dragPos[bus.id] ?? { x: placed.x, y: placed.y + (live?.shift ?? 0) },
          height,
          caption: Number.isFinite(v) ? `${num(v)} V bus` : "bus",
        },
      ];
    });
  }, [project, measured, dragPos, barSize]);
  // Data view: a processor with functions is drawn as a box holding them
  const fnLayouts = useMemo(() => {
    const m = new Map<string, FnLayout>();
    if (!dataMode) return m;
    for (const b of project.blocks) {
      if (b.params.data_role !== "processor") continue;
      const st = stagesOf(b.params);
      if (!st.length) continue;
      m.set(b.id, layoutFunctions(st));
    }
    return m;
  }, [project, dataMode]);
  // Data view: which blocks are on the data path, and where they sit there - their own place if moved on the
  // Data view, otherwise laid out the way data flows (see layoutDataView)
  const dataBlocks = useMemo(() => {
    const onPath = new Set(
      linksOf(project)
        .filter((l) => l.data)
        .flatMap((l) => [l.provider, l.dependent]),
    );
    // on the data path, or put on the Data view by hand (dropped or pasted there: a PHY not wired yet)
    const placed = (b: { params: Record<string, unknown> }) =>
      typeof (b.params.data_pos as { x?: unknown } | undefined)?.x === "number";
    return new Set(
      project.blocks
        .filter((b) => (b.params.data_role ?? "none") !== "none" || onPath.has(b.id) || placed(b))
        .map((b) => b.id),
    );
  }, [project]);
  /** Where the function a block is linked to sits inside its processor (for the layout to line them up). */
  const fnAnchor = useCallback(
    (bid: string) => {
      for (const l of linksOf(project)) {
        if (!l.data) continue;
        const [hub, fn] =
          l.provider === bid
            ? [l.dependent, l.dst_fn]
            : l.dependent === bid
              ? [l.provider, l.src_fn]
              : [];
        const at = hub && fn ? fnLayouts.get(hub)?.at.get(fn) : undefined;
        if (hub && at) return { hub, x: at.x + FN_W / 2, y: at.y + FN_H / 2 };
      }
      return undefined;
    },
    [project, fnLayouts],
  );
  const dataPlace = useMemo(() => {
    if (!dataMode) return new Map<string, { x: number; y: number }>();
    const inData = project.blocks.filter((b) => dataBlocks.has(b.id));
    const auto = layoutDataView(
      inData.map((b) => {
        const box = fnLayouts.get(b.id);
        const m = measured[b.id];
        return {
          id: b.id,
          role: text(b.params.data_role, "none"),
          x: b.x,
          y: b.y,
          width: box?.width ?? m?.width ?? 224,
          height: box?.height ?? m?.height ?? 160,
          to: linksOf(project)
            .filter((l) => l.data && l.provider === b.id && !isControlLine(project, l))
            .map((l) => l.dependent),
          ctl: linksOf(project)
            .filter(
              (l) =>
                l.data &&
                (l.provider === b.id || l.dependent === b.id) &&
                isControlLine(project, l),
            )
            .map((l) => (l.provider === b.id ? l.dependent : l.provider)),
          fnAt: fnAnchor(b.id),
        };
      }),
    );
    return new Map(
      inData.map((b) => {
        const own = b.params.data_pos as { x: number; y: number } | undefined;
        return [b.id, own && typeof own.x === "number" ? own : auto.get(b.id)!];
      }),
    );
  }, [project, dataMode, dataBlocks, fnLayouts, measured, fnAnchor]);
  useEffect(() => setDataPlaces(dataPlace), [dataPlace]);
  // where each block is drawn in this view, and how big - for keeping blocks out of each other
  const drawnRects = useCallback((): Map<string, Rect2> => {
    const m = new Map<string, Rect2>();
    for (const b of project.blocks) {
      if (dataMode && !dataBlocks.has(b.id)) continue;
      const at = (dataMode ? dataPlace.get(b.id) : undefined) ?? { x: b.x, y: b.y };
      const box = fnLayouts.get(b.id);
      const size = box ?? measured[b.id] ?? { width: 224, height: 100 };
      m.set(b.id, { x: at.x, y: at.y, width: size.width, height: size.height });
    }
    return m;
  }, [project, dataMode, dataBlocks, dataPlace, fnLayouts, measured]);
  useEffect(() => setDrawn(drawnRects), [drawnRects]);
  const dataIds = useMemo(() => [...dataPlace.keys()], [dataPlace]);
  const placeOf = useCallback(
    (b: { id: string; x: number; y: number }) =>
      dragPos[b.id] ?? (dataMode ? dataPlace.get(b.id) : undefined) ?? { x: b.x, y: b.y },
    [dragPos, dataMode, dataPlace],
  );
  // the node a link starts or ends on: a function inside a processor (Data view), or the block
  const endOf = useCallback(
    (block: string, fn: string | undefined) =>
      fn && fnLayouts.get(block)?.at.has(fn) ? fnNodeId(block, fn) : block,
    [fnLayouts],
  );
  // each link's own connection points, on the sides of its blocks (or functions) that face each other
  const ports = useMemo(() => {
    const rects = new Map<string, Rect>();
    for (const b of project.blocks) {
      const at = placeOf(b);
      const box = fnLayouts.get(b.id);
      const size = box
        ? { width: box.width, height: box.height }
        : (measured[b.id] ?? { width: 224, height: 120 });
      rects.set(b.id, { ...at, ...size });
      for (const [fn, rel] of box?.at ?? []) {
        const id = fnNodeId(b.id, fn);
        const r = dragPos[id] ?? rel;
        rects.set(id, { x: at.x + r.x, y: at.y + r.y, width: FN_W, height: FN_H });
      }
    }
    const ends = linksOf(project).map((l) => ({
      ...l,
      provider: endOf(l.provider, l.src_fn),
      dependent: endOf(l.dependent, l.dst_fn),
    }));
    const inner = [...fnLayouts.keys()].flatMap((bid) =>
      routesOf(project.blocks.find((b) => b.id === bid)!.params).routes.map((r) => ({
        id: routeKey(bid, r.from, r.to),
        provider: fnNodeId(bid, r.from),
        dependent: fnNodeId(bid, r.to),
        label: "",
      })),
    );
    // a function talking to a block outside its processor: in from the left when it is a first function and that
    // block is to the left, out to the right when it is a last function and the block is to the right, otherwise
    // over the top - so
    // a round trip through a memory runs above the row of functions instead of across it
    const hint = (end: string, other: string, type: "source" | "target") => {
      const f = parseFnNode(end);
      if (!f || parseFnNode(other)?.block === f.block) return null;
      const box = rects.get(f.block);
      const o = rects.get(other);
      if (!box || !o) return null;
      const rel = fnLayouts.get(f.block)?.at;
      const xs = rel ? [...rel.values()].map((p) => p.x) : [];
      const first = rel && Math.min(...xs) === rel.get(f.fn)?.x;
      const last = rel && Math.max(...xs) === rel.get(f.fn)?.x;
      if (type === "target" && first && o.x + o.width <= box.x) return "left" as const;
      if (type === "source" && last && o.x >= box.x + box.width) return "right" as const;
      return "top" as const;
    };
    return linkPorts([...ends, ...inner], rects, hint);
  }, [project, dragPos, measured, fnLayouts, endOf, placeOf]);
  // where each line turns: as far along as its start point sits on its side, so lines leaving one side don't
  // run on top of each other
  const turnAt = useMemo(
    () => new Map([...ports.values()].flat().map((p) => [p.id, p.at])),
    [ports],
  );
  const nodes: (BlockNodeType | JunctionNodeType | FuncNodeType)[] = useMemo(() => {
    const dataRows = new Map((dataResult?.blocks ?? []).map((r) => [r.block_id, r]));
    return [
      ...project.blocks.map((b): BlockNodeType => {
        // Data view: blocks with a data role, on a data link or put there by hand show their data figures;
        // the rest are hidden
        const inData = dataBlocks.has(b.id);
        const box = fnLayouts.get(b.id);
        return {
          id: b.id,
          type: "block",
          position: placeOf(b),
          ...(box
            ? {
                style: { width: box.width, height: box.height },
                measured: measured[b.id] ?? { width: box.width, height: box.height },
              }
            : { measured: measured[b.id] }),
          selected: selected.includes(b.id),
          // the Data view shows the data path only
          hidden: dataMode && !inData,
          data: {
            block: b,
            result: analysis?.blocks[b.id],
            showMpn,
            ambient,
            ports: ports.get(b.id),
            data:
              dataMode && inData
                ? {
                    row: dataRows.get(b.id) ?? null,
                    margin: dataResult?.max_util ?? 0.8,
                    container: !!box,
                    lanes: box?.lanes,
                  }
                : undefined,
          },
        };
      }),
      // the functions inside each processor (after their parents, as React Flow needs)
      ...[...fnLayouts].flatMap(([bid, box]) => {
        const b = project.blocks.find((x) => x.id === bid)!;
        const rows = new Map((dataRows.get(bid)?.stages ?? []).map((r) => [r.id, r]));
        return stagesOf(b.params).map((st): FuncNodeType => {
          const id = fnNodeId(bid, st.id);
          return {
            id,
            type: "func",
            parentId: bid,
            extent: "parent",
            position: dragPos[id] ?? box.at.get(st.id)!,
            measured: measured[id],
            selected: selected.includes(id),
            data: {
              name: text(st.name, st.id),
              kind: text(st.kind, "reduce"),
              stage: st,
              row: rows.get(st.id),
              margin: dataResult?.max_util ?? 0.8,
              ports: ports.get(id),
            },
          };
        });
      }),
      ...(dataMode ? [] : junctions).map(
        ({ bus, off, position, height, caption }): JunctionNodeType => ({
          id: bus.id,
          type: "junction",
          position,
          measured: measured[bus.id],
          selectable: false, // draggable: dropping it saves where it goes (see onNodesChange)
          deletable: false,
          data: {
            title: "Redundant branches joined in parallel",
            caption,
            count: bus.sources.length,
            height,
            // dragging an end: shown live, saved (one undo step) when it's let go
            onResize: (h, shift, done) => {
              if (!done) return setBarSize((s) => ({ ...s, [bus.id]: { h, shift } }));
              const base = off ?? { dx: 0, dy: 0 };
              edit((p) => setBusOffset(p, bus.group, bus.key, { ...base, dy: base.dy + shift, h }));
              setBarSize(({ [bus.id]: _done, ...rest }) => rest);
            },
          },
        }),
      ),
    ];
  }, [
    project,
    selected,
    analysis,
    showMpn,
    ambient,
    dragPos,
    measured,
    junctions,
    edit,
    dataMode,
    dataResult,
    dataBlocks,
    ports,
    fnLayouts,
    placeOf,
  ]);
  // wires drawn through a junction stand for these connections (click selects one, Delete removes them all)
  const busWires = useMemo(() => {
    const m = new Map<string, Connection[]>();
    for (const { bus } of junctions) {
      bus.sources.forEach((s, k) =>
        m.set(
          `${bus.id}:in:${k}`,
          bus.conns.filter((c) => c.src === s.src && c.src_port === s.src_port),
        ),
      );
      for (const t of bus.targets)
        m.set(
          `${bus.id}:out:${t.dst}:${t.dst_port}`,
          bus.conns
            .filter((c) => c.dst === t.dst && c.dst_port === t.dst_port)
            .sort((a, b) => a.priority - b.priority),
        );
    }
    return m;
  }, [junctions]);
  const edges: Edge[] = useMemo(() => {
    const byKey = new Map((analysis?.edges ?? []).map((e) => [edgeId(e), e]));
    const hidden = new Set([...busWires.values()].flat().map(edgeId));
    const style = (p: number | undefined) => ({
      strokeWidth: p !== undefined ? Math.min(1.2 + p, 5) : 1.2,
      stroke: "var(--color-slate-600)",
    });
    const labelStyle = { fontSize: 10, fill: "var(--color-slate-700)" };
    const labelBgStyle = { fill: "var(--color-slate-50)", fillOpacity: 0.85 };
    const joined: Edge[] = [];
    for (const { bus } of junctions) {
      bus.sources.forEach((s, k) => {
        const id = `${bus.id}:in:${k}`;
        const rs = busWires.get(id)!.map((c) => byKey.get(edgeId(c)));
        joined.push({
          id,
          source: s.src,
          sourceHandle: `out-${s.src_port}`,
          target: bus.id,
          targetHandle: `in-${k}`,
          selected: busPick === id && busWires.get(id)!.some((c) => edgeId(c) === selectedEdge),
          label: railLabel(rs), // this branch's share; the wires out of the bar carry each input's total
          labelStyle,
          labelBgStyle,
          style: style(rs.reduce((a, r) => a + (r?.p ?? 0), 0)),
        });
      });
      for (const t of bus.targets) {
        const id = `${bus.id}:out:${t.dst}:${t.dst_port}`;
        const rs = busWires.get(id)!.map((c) => byKey.get(edgeId(c)));
        joined.push({
          id,
          source: bus.id,
          sourceHandle: "out",
          target: t.dst,
          targetHandle: `in-${t.dst_port}`,
          selected: busPick === id && busWires.get(id)!.some((c) => edgeId(c) === selectedEdge),
          label: railLabel(rs),
          labelStyle,
          labelBgStyle,
          style: style(rs.reduce((a, r) => a + (r?.p ?? 0), 0)),
        });
      }
    }
    return project.connections
      .filter((c) => !hidden.has(edgeId(c)))
      .map((c): Edge => {
        const id = edgeId(c);
        const r = byKey.get(id);
        return {
          id,
          source: c.src,
          sourceHandle: `out-${c.src_port}`,
          target: c.dst,
          targetHandle: `in-${c.dst_port}`,
          selected: selectedEdge === id,
          label: r && r.v !== null ? `${num(r.v)} V · ${num(r.i)} A · ${num(r.p)} W` : undefined,
          labelStyle: { fontSize: 10, fill: "var(--color-slate-700)" },
          labelBgStyle: { fill: "var(--color-slate-50)", fillOpacity: 0.85 },
          style: {
            strokeWidth: r ? Math.min(1.2 + r.p, 5) : 1.2,
            stroke: "var(--color-slate-600)",
          },
        };
      })
      .concat(joined);
  }, [project.connections, analysis, selectedEdge, junctions, busWires, busPick]);
  const linkEdges: Edge[] = useMemo(() => {
    const rates = new Map((dataLinks ?? []).map((d) => [d.link_id, d]));
    return linksOf(project).map((l) => {
      const base = {
        id: linkEdgeId(l),
        type: "smoothstep" as const, // right-angled: distinct from the curved power wires, routed around the ends
        source: endOf(l.provider, l.src_fn),
        sourceHandle: sourceHandle(l),
        target: endOf(l.dependent, l.dst_fn),
        targetHandle: targetHandle(l),
        ...turn(turnAt.get(sourceHandle(l))),
        selected: selectedEdge === linkEdgeId(l),
      };
      if (!l.data)
        return {
          ...base,
          label: l.label || undefined,
          labelStyle: { fontSize: 10, fill: "var(--color-violet-700)" },
          labelBgStyle: { fill: "var(--color-violet-50)", fillOpacity: 0.9 },
          style: { strokeWidth: 1.5, stroke: "var(--color-violet-500)", strokeDasharray: "6 4" },
        };
      // a data link: solid sky blue with an arrow the way the data goes, the rate it carries and how busy the
      // interface is; grey and dashed to a block outside the data budget
      // a control line (only its own traffic: commands, housekeeping, configuration) is green and dotted
      const r = rates.get(l.id);
      const control = (r?.payload ?? l.payload) === "none"; // also "auto" that the engine made one
      const color = !r
        ? "slate"
        : r.severity === "error"
          ? "red"
          : r.severity === "warn"
            ? "amber"
            : control
              ? "emerald"
              : "sky";
      // both ways: what is written / sent, and what is read back / replied
      const back = r ? r.back_rate + r.own_back : 0;
      const twoWay = !!l.read_back || back > 0;
      // a redundant link carries nothing until the main fails: grey, long dashes, how busy it would be then
      const standby = !!l.standby;
      const label = [
        l.label,
        standby
          ? r &&
            `standby · takes over ${bitRate(r.failover_load)} = ${Math.round((r.failover_util ?? 0) * 100)} %`
          : r && (twoWay ? `→ ${bitRate(r.rate)} ⇄ ${bitRate(back)} ←` : bitRate(r.rate)),
        !standby && r && r.util !== null
          ? `${r.bus ? `bus ${r.bus} ` : ""}${Math.round(r.util * 100)} %`
          : null,
      ]
        .filter(Boolean)
        .join(" · ");
      return {
        ...base,
        label: label || undefined,
        labelStyle: { fontSize: 10, fill: `var(--color-${color}-700)` },
        labelBgStyle: { fill: `var(--color-${color}-50)`, fillOpacity: 0.9 },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 14,
          height: 14,
          color: `var(--color-${color}-500)`,
        },
        // a two-way link (written and read back over one bus): an arrow at each end
        ...(twoWay
          ? {
              markerStart: {
                type: MarkerType.ArrowClosed,
                width: 14,
                height: 14,
                color: `var(--color-${color}-500)`,
              },
            }
          : {}),
        style: {
          strokeWidth: control || standby ? 1.5 : 2,
          stroke: `var(--color-${standby && color !== "red" ? "slate" : color}-500)`,
          ...(!r
            ? { strokeDasharray: "4 3" }
            : standby
              ? { strokeDasharray: "8 5" }
              : control
                ? { strokeDasharray: "2 3" }
                : {}),
        },
      };
    });
  }, [project, selectedEdge, dataLinks, endOf, turnAt]);
  // Data view: the routes between the functions inside each processor, with what each carries
  const routeEdges: Edge[] = useMemo(() => {
    const rows = new Map((dataResult?.blocks ?? []).map((r) => [r.block_id, r]));
    return [...fnLayouts.keys()].flatMap((bid) => {
      const b = project.blocks.find((x) => x.id === bid)!;
      const row = rows.get(bid);
      return routesOf(b.params).routes.map((r): Edge => {
        const id = routeKey(bid, r.from, r.to);
        const rate =
          row?.routes.find((x) => x.from === r.from && x.to === r.to)?.rate ??
          (row?.stages.find((x) => x.id === r.from)?.rate_out ?? 0) * (r.share ?? 1);
        return {
          id,
          type: "smoothstep",
          source: fnNodeId(bid, r.from),
          sourceHandle: `ls-${id}`,
          target: fnNodeId(bid, r.to),
          targetHandle: `lt-${id}`,
          selected: selectedEdge === id,
          ...turn(turnAt.get(`ls-${id}`)),
          label: row ? bitRate(rate) : undefined,
          labelStyle: { fontSize: 10, fill: "var(--color-violet-700)" },
          labelBgStyle: { fill: "var(--color-violet-50)", fillOpacity: 0.9 },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 12,
            height: 12,
            color: "var(--color-violet-500)",
          },
          style: { strokeWidth: 1.5, stroke: "var(--color-violet-500)" },
          zIndex: 1, // above the processor box
        };
      });
    });
  }, [project, fnLayouts, dataResult, selectedEdge, turnAt]);
  // the kind not being worked on fades - no labels, and it can't be clicked or deleted
  const allEdges = useMemo(() => {
    const fade = (e: Edge): Edge => ({
      ...e,
      label: undefined,
      selected: false,
      selectable: false,
      deletable: false,
      focusable: false,
      interactionWidth: 0,
      className: "wire-faded",
      style: { ...e.style, opacity: 0.12 },
    });
    const links = linksOf(project);
    const isData = (e: Edge) => links.some((l) => l.data && linkEdgeId(l) === e.id);
    // the Data view shows data links and the routes inside processors only
    if (wires === "data")
      return [...linkEdges.filter(isData).map((e) => ({ ...e, zIndex: 1 })), ...routeEdges];
    return [
      ...(wires === "signal" ? edges.map(fade) : edges),
      ...(wires === "power" ? linkEdges.map(fade) : linkEdges),
    ];
  }, [edges, linkEdges, routeEdges, wires, project]);

  const onNodesChange = useCallback(
    (changes: NodeChangeset<BlockNodeType | JunctionNodeType | FuncNodeType>) => {
      const moving: Record<string, { x: number; y: number }> = {};
      const done: Record<string, { x: number; y: number }> = {};
      let sel: string[] | null = null;
      const removed = new Set<string>();
      const sizes: Record<string, { width: number; height: number }> = {};
      for (const ch of changes) {
        if (ch.type === "dimensions" && ch.dimensions) sizes[ch.id] = ch.dimensions;
        if (ch.type === "position" && ch.position)
          (ch.dragging ? moving : done)[ch.id] = ch.position;
        if (ch.type === "select") {
          sel = sel ?? [...useStore.getState().selected];
          sel = ch.selected ? [...new Set([...sel, ch.id])] : sel.filter((id) => id !== ch.id);
        }
        if (ch.type === "remove") removed.add(ch.id);
      }
      if (Object.keys(sizes).length) setMeasured((m) => ({ ...m, ...sizes }));
      if (Object.keys(moving).length) setDragPos((d) => ({ ...d, ...moving }));
      const bars = Object.keys(done).filter((id) => id.startsWith("bus:"));
      for (const id of bars) {
        const j = junctions.find((x) => x.bus.id === id);
        if (!j) continue;
        const off = { ...j.off, dx: done[id].x - j.auto.x, dy: done[id].y - j.auto.y }; // keeps its length
        edit((p) => setBusOffset(p, j.bus.group, j.bus.key, off));
        delete done[id];
      }
      if (bars.length && !Object.keys(done).length) setDragPos({});
      // a function dropped somewhere new inside its processor
      for (const id of Object.keys(done)) {
        const f = parseFnNode(id);
        if (!f) continue;
        edit((p) =>
          updateStage(p, f.block, f.fn, { x: Math.round(done[id].x), y: Math.round(done[id].y) }),
        );
        delete done[id];
        setDragPos({});
      }
      if (Object.keys(done).length) {
        // only a processor's functions go inside it: a block dropped onto others moves just outside them
        const rects = drawnRects();
        for (const id of Object.keys(done)) {
          const r = rects.get(id);
          if (!r) continue;
          const others = [...rects].filter(([o]) => o !== id && !(o in done)).map(([, x]) => x);
          done[id] = freeSpot({ ...r, ...done[id] }, others);
          rects.set(id, { ...r, ...done[id] });
        }
        // moved on the Data view: its place there only, the power diagram keeps its own
        const onData = useView.getState().wires === "data";
        edit((p) => ({
          ...p,
          blocks: p.blocks.map((b) =>
            !done[b.id]
              ? b
              : onData
                ? {
                    ...b,
                    params: {
                      ...b.params,
                      data_pos: { x: Math.round(done[b.id].x), y: Math.round(done[b.id].y) },
                    },
                  }
                : { ...b, x: done[b.id].x, y: done[b.id].y },
          ),
        }));
        setDragPos({});
      }
      for (const id of [...removed]) {
        const f = parseFnNode(id);
        if (!f) continue;
        removed.delete(id);
        if (!removed.has(f.block)) edit((p) => removeStage(p, f.block, f.fn));
      }
      if (removed.size) edit((p) => removeBlocks(p, removed));
      if (sel) select(sel);
    },
    [edit, select, junctions, drawnRects],
  );

  const onEdgesChange = useCallback(
    (changes: EdgeChangeset<Edge>) => {
      // Edge "select" changes are ignored on purpose: a box selection also reports the wires inside the box,
      // which would replace the selected blocks with one connection. A wire is selected by clicking it.
      for (const ch of changes) {
        if (ch.type === "remove" && ch.id.startsWith("link:"))
          edit((p) => removeLink(p, ch.id.slice(5)));
        else if (ch.type === "remove" && ch.id.startsWith("route:")) {
          const r = parseRouteKey(ch.id);
          if (r) edit((p) => removeRoute(p, r.block, r.from, r.to));
        } else if (ch.type === "remove" && busWires.has(ch.id)) {
          const gone = new Set(busWires.get(ch.id)!.map(edgeId));
          edit((p) => ({ ...p, connections: p.connections.filter((c) => !gone.has(edgeId(c))) }));
        } else if (ch.type === "remove")
          edit((p) => ({ ...p, connections: p.connections.filter((c) => edgeId(c) !== ch.id) }));
      }
    },
    [edit, busWires],
  );

  const toConn = (c: FlowConnection) => ({
    src: c.source,
    src_port: parseHandle(c.sourceHandle),
    dst: c.target,
    dst_port: parseHandle(c.targetHandle),
  });

  const isSignal = (c: FlowConnection) =>
    c.sourceHandle === "sig-out" ||
    c.targetHandle === "sig-in" ||
    c.sourceHandle === "fn-out" ||
    c.targetHandle === "fn-in";
  /** A link or route drawn to or from a function inside a processor: what it joins, or why it can't. */
  const fnEnds = (c: FlowConnection) => {
    const a = parseFnNode(c.source) ?? { block: c.source, fn: undefined };
    const b = parseFnNode(c.target) ?? { block: c.target, fn: undefined };
    const err =
      a.block === b.block
        ? a.fn && b.fn
          ? a.fn === b.fn
            ? "a function can't feed itself"
            : null
          : "inside a processor, join its functions to each other"
        : linkError(useStore.getState().project, a.block, b.block, dataMode);
    return { a, b, err };
  };
  const busOf = (id: string) => junctions.find((j) => j.bus.id === id)?.bus;
  const validity = (c: FlowConnection) =>
    c.source.startsWith("bus:")
      ? busError(c)
      : isSignal(c)
        ? (c.sourceHandle === "sig-out" || c.sourceHandle === "fn-out") &&
          (c.targetHandle === "sig-in" || c.targetHandle === "fn-in")
          ? fnEnds(c).err
          : "a link goes from a block's bottom diamond (or a function's right square) to another block's top diamond (or a function's left square)"
        : connectError(useStore.getState().project, toConn(c));

  /** Why a wire dragged from a bus bar can't go here, or null (see connectBus). */
  function busError(c: FlowConnection): string | null {
    const bus = busOf(c.source);
    if (!bus) return "that bus is gone";
    try {
      connectBus(useStore.getState().project, bus, c.target, parseHandle(c.targetHandle));
      return null;
    } catch (e) {
      return (e as Error).message;
    }
  }

  // a plain function: it reads the current bus bars (React Flow takes a new handler each render)
  const onConnect = (c: FlowConnection) => {
    if (c.source.startsWith("bus:")) {
      const err = busError(c);
      const bus = busOf(c.source);
      if (err || !bus) {
        setToast(err ?? "that bus is gone");
        setTimeout(() => setToast(null), 3500);
        return;
      }
      edit((p) => connectBus(p, bus, c.target, parseHandle(c.targetHandle)));
      return;
    }
    if (isSignal(c)) {
      const err = validity(c);
      if (err) {
        setToast(err);
        setTimeout(() => setToast(null), 3500);
        return;
      }
      const { a, b } = fnEnds(c);
      if (a.block === b.block && a.fn && b.fn) {
        edit((p) => addRoute(p, a.block, a.fn!, b.fn!)); // a route between two functions
        return;
      }
      // drawn in the Data view: a data link, over the interface it most likely uses (suggestStandard) - the
      // memory / NAND bus, what the function is called, what the chain it continues uses ...
      edit((p) => {
        // a second data link between the same two blocks: the redundant one (main + redundant SpaceWire, ...)
        const again = linksOf(p).some(
          (l) => l.data && l.provider === a.block && l.dependent === b.block,
        );
        const next = addLink(p, a.block, b.block, again ? "redundant" : "", dataMode);
        if (!dataMode) return next;
        const id = linksOf(next).at(-1)!.id;
        const name = suggestStandard(p, a, b);
        const { note: _note, ...typical } = schema?.data.link_standards[name] ?? {};
        const std: Record<string, unknown> = { ...SPACEWIRE, ...typical, standard: name };
        // enough lanes for what the provider sends now (a sensor's or an ADC's output), with margin
        const lanes = lanesFor(
          name,
          Number(std.lane_rate),
          Number(std.efficiency),
          a.fn ? 0 : (dataResult?.blocks.find((x) => x.block_id === a.block)?.rate_out ?? 0),
          dataResult?.max_util || 0.8,
        );
        if (lanes) std.lanes = lanes;
        return updateLink(next, id, {
          ...std,
          ...(again ? { standby: true } : {}),
          ...(a.fn ? { src_fn: a.fn } : {}),
          ...(b.fn ? { dst_fn: b.fn } : {}),
        });
      });
      return;
    }
    const conn = toConn(c);
    const err = connectError(useStore.getState().project, conn);
    if (err) {
      setToast(err);
      setTimeout(() => setToast(null), 3500);
      return;
    }
    edit((p) => (p.connections.some((x) => sameConn(x, conn)) ? p : connect(p, conn)));
  };

  const onDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault();
      const key = e.dataTransfer.getData(PALETTE_MIME);
      const t = library?.find((x) => x.key === key);
      if (!t || !schema) return;
      const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
      // never onto another block
      const spot = freeSpot({ x: pos.x, y: pos.y, width: 224, height: 120 }, [
        ...drawnRects().values(),
      ]);
      const made = blockFromTemplate(useStore.getState().project, schema, t, spot.x, spot.y);
      // dropped on the Data view: it stays where it was dropped there (the power diagram gets the same spot)
      const b =
        useView.getState().wires === "data"
          ? {
              ...made,
              params: {
                ...made.params,
                data_pos: { x: Math.round(spot.x), y: Math.round(spot.y) },
              },
            }
          : made;
      edit((p) => ({ ...p, blocks: [...p.blocks, b] }));
      select([b.id]);
    },
    [library, schema, screenToFlowPosition, edit, select, drawnRects],
  );

  return (
    <div
      className="relative h-full w-full"
      data-wires={wires} // index.css hides the faded kind's handles
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
    >
      <ReactFlow
        nodes={nodes}
        edges={allEdges}
        nodeTypes={nodeTypes}
        // the default badge is replaced by our own React Flow credit (ReactFlowCredit) and the About dialog
        proOptions={{ hideAttribution: true }}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        // double-click a moved bus bar to put it back in its automatic place
        onNodeDoubleClick={(_e, node) => {
          const j = junctions.find((x) => x.bus.id === node.id);
          if (j) edit((p) => setBusOffset(p, j.bus.group, j.bus.key, null));
        }}
        // a wire through a junction selects the connection that carries the load first (its primary)
        onEdgeClick={(_e, edge) => {
          setBusPick(busWires.has(edge.id) ? edge.id : null);
          selectEdge(busWires.has(edge.id) ? edgeId(busWires.get(edge.id)![0]) : edge.id);
        }}
        // a selected wire or link stays under the blocks, so it never stops a block being clicked
        elevateEdgesOnSelect={false}
        onConnect={onConnect}
        // magnetic: a link dropped near a diamond / square snaps to it, and one dropped anywhere on a block or a
        // function joins it there
        connectionRadius={40}
        onConnectEnd={(event, cs) => {
          if (!cs.fromHandle || cs.toHandle || !cs.fromNode) return; // nothing drawn, or it found a handle
          const fromId = cs.fromHandle.id ?? "";
          if (!["sig-out", "fn-out", "sig-in", "fn-in"].includes(fromId)) return;
          const pt = "changedTouches" in event ? event.changedTouches[0] : event;
          const over = document
            .elementsFromPoint(pt.clientX, pt.clientY)
            .map((el) => el.closest(".react-flow__node"))
            .find((el) => el && el.getAttribute("data-id") !== cs.fromNode!.id);
          const id = over?.getAttribute("data-id");
          if (!id || id.startsWith("bus:")) return;
          const fn = !!parseFnNode(id);
          const from = cs.fromNode.id;
          onConnect(
            fromId.endsWith("out")
              ? {
                  source: from,
                  sourceHandle: fromId,
                  target: id,
                  targetHandle: fn ? "fn-in" : "sig-in",
                }
              : {
                  source: id,
                  sourceHandle: fn ? "fn-out" : "sig-out",
                  target: from,
                  targetHandle: fromId,
                },
          );
        }}
        isValidConnection={(c) => validity(c as FlowConnection) === null}
        onPaneClick={() => select([])}
        deleteKeyCode={["Backspace", "Delete"]}
        multiSelectionKeyCode={["Meta", "Shift", "Control"]}
        selectionOnDrag={!touch}
        panOnDrag={touch ? true : [1, 2]}
        panOnScroll
        zoomOnPinch
        snapToGrid
        snapGrid={[20, 20]}
        minZoom={0.05}
        maxZoom={3}
        fitView
      >
        <Background variant={BackgroundVariant.Lines} gap={20} color="var(--color-slate-200)" />
        <GroupOutlines at={boxAt} results={groupResults} />
        <ArrangeBar sizes={measured} dataIds={dataIds} />
        <WireView />
        <Controls showInteractive={false} />
        {showMinimap && (
          // leave room for the React Flow credit at the right edge
          <MiniMap
            pannable
            zoomable
            nodeStrokeWidth={3}
            style={{ marginRight: wide ? 40 : 36, ...(medium && { width: 150, height: 100 }) }}
          />
        )}
        <ReactFlowCredit />
      </ReactFlow>
      {toast && (
        <div className="absolute bottom-4 left-1/2 -translate-x-1/2 rounded bg-slate-900 px-3 py-2 text-xs text-white shadow">
          {toast}
        </div>
      )}
      {!project.blocks.length && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-slate-400">
          Drag parts from the palette, load the example, or import a KiCad schematic.
        </div>
      )}
    </div>
  );
}
