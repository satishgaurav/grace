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
import { bitRate, num } from "../format";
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

export const PALETTE_MIME = "application/x-powertree-part";
const nodeTypes = { block: BlockNode, junction: JunctionNode };

/** A new data link's interface until the user picks one (as datarate.link_defaults("SpaceWire")). */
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
  // each link's own connection points, on the sides of its blocks that face each other
  const ports = useMemo(() => {
    const rects = new Map<string, Rect>(
      project.blocks.map((b) => {
        const at = dragPos[b.id] ?? { x: b.x, y: b.y };
        const size = measured[b.id] ?? { width: 224, height: 120 };
        return [b.id, { ...at, ...size }];
      }),
    );
    return linkPorts(linksOf(project), rects);
  }, [project, dragPos, measured]);
  const nodes: (BlockNodeType | JunctionNodeType)[] = useMemo(() => {
    const dataRows = new Map((dataResult?.blocks ?? []).map((r) => [r.block_id, r]));
    const onPath = new Set(
      linksOf(project)
        .filter((l) => l.data)
        .flatMap((l) => [l.provider, l.dependent]),
    );
    return [
      ...project.blocks.map((b): BlockNodeType => {
        // Data view: blocks with a data role or on a data link show their data figures; the rest fade
        const inData = (b.params.data_role ?? "none") !== "none" || onPath.has(b.id);
        return {
          id: b.id,
          type: "block",
          position: dragPos[b.id] ?? { x: b.x, y: b.y },
          measured: measured[b.id],
          selected: selected.includes(b.id),
          className: dataMode && !inData ? "data-faded" : undefined,
          data: {
            block: b,
            result: analysis?.blocks[b.id],
            showMpn,
            ambient,
            ports: ports.get(b.id),
            data:
              dataMode && inData
                ? { row: dataRows.get(b.id) ?? null, margin: dataResult?.max_util ?? 0.8 }
                : undefined,
          },
        };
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
    ports,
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
        type: "smoothstep", // right-angled: distinct from the curved power wires, and routed around the ends
        source: l.provider,
        sourceHandle: sourceHandle(l),
        target: l.dependent,
        targetHandle: targetHandle(l),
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
      const r = rates.get(l.id);
      const color = !r
        ? "slate"
        : r.severity === "error"
          ? "red"
          : r.severity === "warn"
            ? "amber"
            : "sky";
      const label = [
        l.label,
        r && bitRate(r.rate),
        r && r.util !== null ? `${Math.round(r.util * 100)} %` : null,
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
        style: {
          strokeWidth: 2,
          stroke: `var(--color-${color}-500)`,
          ...(r ? {} : { strokeDasharray: "4 3" }),
        },
      };
    });
  }, [project, selectedEdge, dataLinks]);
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
    return [
      ...(wires === "signal" || wires === "data" ? edges.map(fade) : edges),
      ...(wires === "power"
        ? linkEdges.map(fade)
        : wires === "data"
          ? linkEdges.map((e) => (isData(e) ? e : fade(e)))
          : linkEdges),
    ];
  }, [edges, linkEdges, wires, project]);

  const onNodesChange = useCallback(
    (changes: NodeChangeset<BlockNodeType | JunctionNodeType>) => {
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
      if (Object.keys(done).length) {
        edit((p) => ({
          ...p,
          blocks: p.blocks.map((b) =>
            done[b.id] ? { ...b, x: done[b.id].x, y: done[b.id].y } : b,
          ),
        }));
        setDragPos({});
      }
      if (removed.size) edit((p) => removeBlocks(p, removed));
      if (sel) select(sel);
    },
    [edit, select, junctions],
  );

  const onEdgesChange = useCallback(
    (changes: EdgeChangeset<Edge>) => {
      // Edge "select" changes are ignored on purpose: a box selection also reports the wires inside the box,
      // which would replace the selected blocks with one connection. A wire is selected by clicking it.
      for (const ch of changes) {
        if (ch.type === "remove" && ch.id.startsWith("link:"))
          edit((p) => removeLink(p, ch.id.slice(5)));
        else if (ch.type === "remove" && busWires.has(ch.id)) {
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
    c.sourceHandle === "sig-out" || c.targetHandle === "sig-in";
  const busOf = (id: string) => junctions.find((j) => j.bus.id === id)?.bus;
  const validity = (c: FlowConnection) =>
    c.source.startsWith("bus:")
      ? busError(c)
      : isSignal(c)
        ? c.sourceHandle === "sig-out" && c.targetHandle === "sig-in"
          ? linkError(useStore.getState().project, c.source, c.target)
          : "a signal link goes from a block's bottom diamond to another block's top diamond"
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
      // drawn in the Data view: a data link, SpaceWire until its interface is set
      edit((p) => {
        const next = addLink(p, c.source, c.target);
        if (!dataMode) return next;
        const id = linksOf(next).at(-1)!.id;
        return updateLink(next, id, { data: true, ...SPACEWIRE });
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
      const b = blockFromTemplate(useStore.getState().project, schema, t, pos.x, pos.y);
      edit((p) => ({ ...p, blocks: [...p.blocks, b] }));
      select([b.id]);
    },
    [library, schema, screenToFlowPosition, edit, select],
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
        <ArrangeBar sizes={measured} />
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
