import {
  Background,
  BackgroundVariant,
  ConnectionMode,
  Controls,
  Handle,
  Panel,
  Position,
  ReactFlow,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import clsx from "clsx";
import { CircuitBoard, CornerDownRight, Plus } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { num, rPct, text } from "../format";
import { useSatellite, useStore, useView } from "../store";
import {
  DISCIPLINE_COLOR,
  LINE_COLOR,
  LINE_DOT,
  LINE_TYPES,
  addInterface,
  addItem,
  boardSize,
  childrenOf,
  diagramLines,
  gridSpot,
  interfacesOf,
  itemsOf,
  lineText,
  placeItem,
} from "../system";
import type { InterfaceType, SystemItem, SystemItemResult, SystemResult } from "../types";
import { ReactFlowCredit } from "./ReactFlowCredit";

const W = 220;
const H = 96;

type ItemNodeData = {
  item: SystemItem;
  result?: SystemItemResult;
  inside: number;
  blocks: number;
  problem?: "error" | "warn";
};
type ItemNodeType = Node<ItemNodeData, "item">;
type PortNodeData = { item: SystemItem; lines: number };
type PortNodeType = Node<PortNodeData, "port">;

const SIDES = [
  [Position.Top, "t"],
  [Position.Right, "r"],
  [Position.Bottom, "b"],
  [Position.Left, "l"],
] as const;

function Handles() {
  return SIDES.map(([pos, id]) => (
    <Handle
      key={id}
      id={id}
      type="source"
      position={pos}
      className="!h-2 !w-2 !border-slate-400 !bg-white opacity-0 group-hover:opacity-100"
    />
  ));
}

function ItemNode({ data, selected }: NodeProps<ItemNodeType>) {
  const { item, result: r, inside, blocks, problem } = data;
  const qty = Number(item.qty ?? 1);
  return (
    <div
      className={clsx(
        "group overflow-hidden rounded-md border bg-white text-xs shadow-sm",
        selected ? "border-blue-500 ring-2 ring-blue-200" : "border-slate-300",
      )}
      style={{ width: W, minHeight: H }}
      title="Double-click to go inside"
    >
      <Handles />
      <div className={clsx("h-1", DISCIPLINE_COLOR[text(item.discipline)] ?? "bg-slate-300")} />
      <div className="px-2 py-1">
        <div className="flex items-center gap-1">
          <span className="truncate font-semibold text-slate-900">{item.name}</span>
          {qty > 1 && <span className="text-slate-500">×{qty}</span>}
          {problem && (
            <span
              className={clsx(
                "ml-auto h-2 w-2 shrink-0 rounded-full",
                problem === "error" ? "bg-red-500" : "bg-amber-500",
              )}
              title="Has issues: see the Issues tab"
            />
          )}
        </div>
        <div className="text-[11px] text-slate-500">
          {text(item.level)} · {text(item.discipline)}
        </div>
        {r && (
          <div className="mt-0.5 text-[11px] text-slate-700 tabular-nums">
            {num(r.mass_margin, 3)} kg
            {r.power > 0 && ` · ${num(r.power, 3)} W`}
            {r.has_rel && ` · R ${rPct(r.r_mission)}`}
          </div>
        )}
        <div className="mt-0.5 flex gap-2 text-[11px] text-slate-500">
          {inside > 0 && (
            <span className="flex items-center gap-0.5">
              <CornerDownRight size={11} /> {inside} inside
            </span>
          )}
          {blocks > 0 && (
            <span className="flex items-center gap-0.5 text-sky-700">
              <CircuitBoard size={11} /> board, {blocks} blocks
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function PortNode({ data }: NodeProps<PortNodeType>) {
  return (
    <div
      className="group rounded-md border border-dashed border-slate-400 bg-slate-50 px-2 py-1 text-xs"
      style={{ width: 170 }}
      title="Outside this item: double-click to go there"
    >
      <Handles />
      <div className="text-[10px] tracking-wide text-slate-500 uppercase">outside</div>
      <div className="truncate font-medium text-slate-800">{data.item.name}</div>
    </div>
  );
}

const nodeTypes = { item: ItemNode, port: PortNode };

/** The handles facing each other on two boxes. */
function facing(a: { x: number; y: number }, b: { x: number; y: number }): [string, string] {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (Math.abs(dx) > Math.abs(dy) * 1.5) return dx > 0 ? ["r", "l"] : ["l", "r"];
  return dy > 0 ? ["b", "t"] : ["t", "b"];
}

/** The diagram of one item: the items inside it as boxes, and the lines between them. Lines to items outside
 * end at ports on the left. Drag from a box's edge to another to draw a line of the type picked on top. */
export function SystemCanvas({
  container,
  result,
}: {
  container: string | null;
  result?: SystemResult | null;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const go = useView((s) => s.go);
  const selected = useSatellite((s) => s.selected);
  const pair = useSatellite((s) => s.pair);
  const select = useSatellite((s) => s.select);
  const selectPair = useSatellite((s) => s.selectPair);
  const flow = useReactFlow();
  const [lineType, setLineType] = useState<InterfaceType>("power");
  const [hidden, setHidden] = useState<Set<InterfaceType>>(new Set());
  const [labels, setLabels] = useState(false);
  const [drag, setDrag] = useState<{ id: string; x: number; y: number } | null>(null);

  const items = itemsOf(project);
  const kids = useMemo(() => childrenOf(items), [items]);
  const children = kids.get(container) ?? [];
  const lines = diagramLines(
    items,
    interfacesOf(project).filter((x) => !hidden.has(x.type)),
    container,
  );
  const res = useMemo(() => new Map(result?.items.map((r) => [r.id, r])), [result]);
  const lineRes = useMemo(() => new Map(result?.interfaces.map((r) => [r.id, r])), [result]);
  const problems = useMemo(() => {
    const m = new Map<string, "error" | "warn">();
    for (const x of result?.issues ?? []) {
      if (!x.item_id || x.severity === "info") continue;
      // an issue deep inside shows on the box holding it
      for (
        let i = items.find((j) => j.id === x.item_id);
        i;
        i = items.find((j) => j.id === i!.parent)
      ) {
        if (m.get(i.id) !== "error") m.set(i.id, x.severity);
        if (i.parent === container) break;
      }
    }
    return m;
  }, [result, items, container]);

  const at = (i: SystemItem, n: number) =>
    drag?.id === i.id
      ? drag
      : i.x !== undefined && i.y !== undefined
        ? { x: i.x, y: i.y }
        : gridSpot(n);
  const place = new Map(children.map((c, n) => [c.id, at(c, n)]));
  const minX = Math.min(0, ...[...place.values()].map((p) => p.x));
  const minY = Math.min(0, ...[...place.values()].map((p) => p.y));
  const portList = [...lines.ports.entries()];
  // each port level with the boxes its lines reach, kept apart
  const heights = new Map<string, number[]>();
  for (const pr of lines.pairs)
    for (const [port, inside] of [
      [pr.a, pr.b],
      [pr.b, pr.a],
    ])
      if (port.startsWith("port:") && place.has(inside))
        heights.set(port, [...(heights.get(port) ?? []), place.get(inside)!.y]);
  const mean = (ys?: number[]) => (ys?.length ? ys.reduce((a, b) => a + b, 0) / ys.length : minY);
  let below = -Infinity;
  portList
    .map(([id]) => ({ id: `port:${id}`, y: mean(heights.get(`port:${id}`)) }))
    .sort((a, b) => a.y - b.y)
    .forEach(({ id, y }) => {
      below = Math.max(y, below + 80);
      place.set(id, { x: minX - 300, y: below });
    });

  const nodes: (ItemNodeType | PortNodeType)[] = [
    ...children.map((c): ItemNodeType => ({
      id: c.id,
      type: "item",
      position: place.get(c.id)!,
      selected: selected === c.id,
      data: {
        item: c,
        result: res.get(c.id),
        inside: (kids.get(c.id) ?? []).length,
        blocks: boardSize(project, c.id),
        problem: problems.get(c.id),
      },
    })),
    ...portList.flatMap(([id, ls]): PortNodeType[] => {
      const item = items.find((i) => i.id === id);
      return item
        ? [
            {
              id: `port:${id}`,
              type: "port",
              position: place.get(`port:${id}`)!,
              draggable: false,
              data: { item, lines: ls.length },
            },
          ]
        : [];
    }),
  ];

  const edges: Edge[] = lines.pairs.map((pr) => {
    const pa = place.get(pr.a) ?? { x: 0, y: 0 };
    const pb = place.get(pr.b) ?? { x: 0, y: 0 };
    const [sh, th] = facing(pa, pb);
    const first = pr.lines[0];
    const label =
      pr.lines.length <= 2
        ? pr.lines.map((x) => lineText(x, lineRes.get(x.id))).join("  |  ")
        : `${pr.lines.length} lines: ${[...new Set(pr.lines.map((x) => x.type))].join(", ")}`;
    return {
      id: pr.key,
      source: pr.a,
      target: pr.b,
      sourceHandle: sh,
      targetHandle: th,
      selected: pair === pr.key,
      label: labels || pair === pr.key ? label : undefined,
      labelStyle: { fontSize: 10, fill: "var(--color-slate-700)" },
      labelBgStyle: { fill: "var(--color-white)", fillOpacity: 0.9 },
      labelBgPadding: [4, 2],
      style: {
        stroke: LINE_COLOR[first.type] ?? LINE_COLOR.power,
        strokeWidth: pair === pr.key ? 3 : 1.6,
        strokeDasharray: pr.lines.every((x) => x.type === "mechanical") ? "5 3" : undefined,
      },
    };
  });

  // frame the diagram whenever another item's is shown
  useEffect(() => {
    const t = setTimeout(() => void flow.fitView({ padding: 0.15, maxZoom: 1 }), 60);
    return () => clearTimeout(t);
  }, [container, flow]);

  const enter = (id: string) => {
    if ((kids.get(id) ?? []).length) return go(id, "diagram");
    const item = items.find((i) => i.id === id);
    if (item?.discipline === "electronics" || boardSize(project, id) > 0) return go(id, "board");
    select(id);
  };

  return (
    <div className="flex h-full w-full flex-col">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-slate-200 bg-white px-2 py-1 text-xs">
        <button
          className="flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-slate-100"
          title="Add an item inside this one"
          onClick={() => {
            let id = "";
            edit((p) => {
              const [q, i] = addItem(p, container);
              id = i;
              return q;
            });
            select(id);
          }}
        >
          <Plus size={13} /> Item
        </button>
        <span className="h-4 w-px bg-slate-200" />
        <span
          className="text-slate-500"
          title="Drag from the edge of a box to another to draw a line of this type"
        >
          Draw
        </span>
        {LINE_TYPES.map((t) => (
          <button
            key={t}
            aria-pressed={lineType === t}
            className={clsx(
              "flex items-center gap-1 rounded px-1.5 py-0.5",
              lineType === t
                ? "bg-slate-200 font-medium text-slate-900"
                : "text-slate-600 hover:bg-slate-100",
            )}
            onClick={() => setLineType(t)}
          >
            <span className={clsx("h-2 w-2 rounded-full", LINE_DOT[t])} />
            {t}
          </button>
        ))}
        <span className="h-4 w-px bg-slate-200" />
        <span className="text-slate-500">Show</span>
        {LINE_TYPES.map((t) => (
          <label key={t} className="flex items-center gap-1 text-slate-600">
            <input
              type="checkbox"
              checked={!hidden.has(t)}
              onChange={() =>
                setHidden((h) => {
                  const n = new Set(h);
                  if (n.has(t)) n.delete(t);
                  else n.add(t);
                  return n;
                })
              }
            />
            {t}
          </label>
        ))}
        <label
          className="flex items-center gap-1 text-slate-600"
          title="What every line carries (otherwise only the selected one's)"
        >
          <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />
          labels
        </label>
      </div>
      <div className="relative min-h-0 flex-1">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          proOptions={{ hideAttribution: true }}
          connectionMode={ConnectionMode.Loose}
          nodesConnectable
          elevateEdgesOnSelect={false}
          minZoom={0.2}
          onNodeClick={(_e, n) => !n.id.startsWith("port:") && select(n.id)}
          onNodeDoubleClick={(_e, n) =>
            n.id.startsWith("port:") ? go(n.id.slice(5), "diagram") : enter(n.id)
          }
          onEdgeClick={(_e, e) => selectPair(e.id)}
          onPaneClick={() => select(null)}
          onNodeDrag={(_e, n) => setDrag({ id: n.id, ...n.position })}
          onNodeDragStop={(_e, n) => {
            setDrag(null);
            edit((p) => placeItem(p, n.id, n.position.x, n.position.y));
          }}
          onConnect={(c) => {
            const strip = (id: string) => (id.startsWith("port:") ? id.slice(5) : id);
            if (!c.source || !c.target || c.source === c.target) return;
            edit((p) => addInterface(p, strip(c.source), strip(c.target), lineType)[0]);
            selectPair([c.source, c.target].sort().join("|"));
          }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} color="var(--color-slate-300)" />
          <Controls showInteractive={false} />
          {!children.length && (
            <Panel position="top-center">
              <p className="mt-16 max-w-sm rounded bg-white/90 p-3 text-center text-xs text-slate-500">
                Nothing inside yet. Add items with <b>+ Item</b>, or open its <b>Board</b> to draw
                its electronics.
              </p>
            </Panel>
          )}
          <ReactFlowCredit />
        </ReactFlow>
      </div>
    </div>
  );
}
