import {
  Background,
  BackgroundVariant,
  ConnectionMode,
  Controls,
  Handle,
  Position,
  ReactFlow,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import clsx from "clsx";
import { Flame, Plus, Thermometer, Trash2, Wand2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { num } from "../format";
import { useStore, useThermalSel, useView } from "../store";
import { itemsOf, subtreeIds } from "../system";
import {
  addLink,
  addNode,
  netOf,
  nodesForChildren,
  placeNode,
  removeLink,
  removeNode,
  updateLink,
  updateNode,
} from "../thermal";
import type {
  Schema,
  SystemItem,
  SystemResult,
  ThermalCase,
  ThermalLink,
  ThermalNode,
  ThermalNodeResult,
  ThermalResult,
} from "../types";
import { FieldRows } from "./Field";
import { ReactFlowCredit } from "./ReactFlowCredit";
import { Section } from "./Section";

const W = 200;
const CASES: ThermalCase[] = ["hot", "cold"];

/** How a node's temperatures sit against the operating limits of the item it stands for. */
type Verdict = "out" | "tight" | "ok" | "none";

function verdict(
  r: ThermalNodeResult | undefined,
  item: SystemItem | undefined,
  margin: number,
): Verdict {
  const lo = Number(item?.t_op_min ?? 0);
  const hi = Number(item?.t_op_max ?? 0);
  const ts = r ? CASES.map((c) => r.t[c]).filter((t): t is number => t !== null) : [];
  if (!item || !(lo < hi) || !ts.length) return "none";
  const m = Math.min(Math.min(...ts) - lo, hi - Math.max(...ts));
  return m < 0 ? "out" : m < margin ? "tight" : "ok";
}

const VERDICT_BAR: Record<Verdict, string> = {
  out: "bg-red-500",
  tight: "bg-amber-500",
  ok: "bg-emerald-500",
  none: "bg-slate-300",
};

const deg = (t: number | null | undefined) =>
  t === null || t === undefined ? "-" : `${num(t, 3)} °C`;

type NodeData = {
  node: ThermalNode;
  item?: SystemItem;
  result?: ThermalNodeResult;
  verdict: Verdict;
  shown: ThermalCase;
};
type TNode = Node<NodeData, "tnode">;

const SIDES = [
  [Position.Top, "t"],
  [Position.Right, "r"],
  [Position.Bottom, "b"],
  [Position.Left, "l"],
] as const;

function ThermalNodeBox({ data, selected }: NodeProps<TNode>) {
  const { node, item, result: r, verdict: v, shown } = data;
  const boundary = node.kind === "boundary";
  const heater = Number(node.heater ?? 0);
  const area = Number(node.area ?? 0);
  return (
    <div
      className={clsx(
        "group overflow-hidden border bg-white text-xs shadow-sm",
        boundary ? "rounded-none border-dashed" : "rounded-md",
        selected ? "border-blue-500 ring-2 ring-blue-200" : "border-slate-300",
      )}
      style={{ width: W }}
      title={item ? `Stands for ${item.name}` : "Stands for no item"}
    >
      {SIDES.map(([pos, id]) => (
        <Handle
          key={id}
          id={id}
          type="source"
          position={pos}
          className="!h-2 !w-2 !border-slate-400 !bg-white opacity-0 group-hover:opacity-100"
        />
      ))}
      <div className={clsx("h-1", VERDICT_BAR[v])} />
      <div className="px-2 py-1">
        <div className="flex items-center gap-1">
          <span className="truncate font-semibold text-slate-900">{node.name}</span>
          {heater > 0 && (
            <Flame
              size={12}
              className={clsx(
                "shrink-0",
                (r?.heater[shown] ?? 0) > 0 ? "text-orange-600" : "text-slate-400",
              )}
              aria-label="Has a heater"
            />
          )}
        </div>
        <div className="truncate text-[11px] text-slate-500">
          {boundary
            ? `boundary at ${num(Number(node.t_fixed ?? 20), 3)} °C`
            : item
              ? item.name
              : "no item"}
          {area > 0 && ` · ${num(area, 3)} m² outside`}
        </div>
        {r && !boundary && (
          <div className="mt-0.5 flex gap-2 text-[11px] tabular-nums">
            <span
              className={clsx(shown === "hot" ? "font-semibold text-red-700" : "text-slate-500")}
            >
              {deg(r.t.hot)}
            </span>
            <span
              className={clsx(shown === "cold" ? "font-semibold text-blue-700" : "text-slate-500")}
            >
              {deg(r.t.cold)}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

const nodeTypes = { tnode: ThermalNodeBox };

function facing(a: { x: number; y: number }, b: { x: number; y: number }): [string, string] {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (Math.abs(dx) > Math.abs(dy) * 1.5) return dx > 0 ? ["r", "l"] : ["l", "r"];
  return dy > 0 ? ["b", "t"] : ["t", "b"];
}

const linkText = (l: ThermalLink) =>
  l.kind === "radiative" ? `GR ${num(Number(l.gr ?? 0), 3)} m²` : `${num(Number(l.g ?? 0), 3)} W/K`;

/** The thermal discipline's view of an item: its lumped network, solved for the hot and cold cases. */
export function ThermalView({
  owner,
  schema,
  result,
}: {
  owner: string | null;
  schema?: Schema;
  result?: SystemResult | null;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const items = itemsOf(project);
  const me = items.find((i) => i.id === owner);
  const net = netOf(project, owner);
  const res = result?.thermal.find((t) => t.owner === owner);
  // the network that sets this item's temperatures now (an ancestor's), if any
  const from = items.find(
    (i) =>
      i.id !== owner &&
      result?.thermal.some((t) => t.owner === i.id && t.nodes.some((n) => n.item === owner)),
  );
  const temps = result?.items.find((r) => r.id === owner)?.t_env;
  if (!me || !owner) {
    return (
      <p className="p-6 text-sm text-slate-500">
        A thermal network belongs to an item of the product tree: start one first.
      </p>
    );
  }
  if (!net.nodes.length) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-md space-y-3 text-center text-sm text-slate-600">
          <Thermometer className="mx-auto text-slate-400" size={36} />
          <p className="text-base font-semibold text-slate-800">No thermal network for {me.name}</p>
          {from && (
            <p className="rounded bg-slate-50 px-2 py-1 text-xs text-slate-600">
              Its temperatures now come from {from.name}&apos;s network
              {temps ? ` (${temps[0]} to ${temps[1]} °C)` : ""}. One here, in more detail, would
              take over for what is inside it.
            </p>
          )}
          <p>
            Lump it into nodes - units, panels, radiators, mirrors - joined by conductive and
            radiative links. Grace solves the orbit-average temperatures of the mission&apos;s hot
            and cold cases, takes each unit&apos;s dissipation from its power in the case&apos;s
            mode, sizes the heaters, and hands the temperatures back to the product tree and to the
            boards&apos; failure rates.
          </p>
          <div className="flex justify-center gap-2">
            <button
              className="flex items-center gap-1 rounded bg-slate-800 px-3 py-1.5 text-xs text-white hover:bg-slate-700"
              onClick={() => edit((p) => nodesForChildren(p, owner))}
            >
              <Wand2 size={13} /> A node for each of its parts
            </button>
            <button
              className="flex items-center gap-1 rounded border border-slate-300 px-3 py-1.5 text-xs hover:bg-slate-100"
              onClick={() =>
                edit((p) => addNode(p, owner, { x: 0, y: 0 }, { name: me.name, item: owner })[0])
              }
            >
              <Plus size={13} /> One node
            </button>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="flex h-full min-h-0">
      <main className="flex min-w-0 flex-1 flex-col">
        <div className="min-h-0 flex-1">
          <ThermalCanvas
            owner={owner}
            result={res}
            margin={Number(project.settings.thermal_margin_c ?? 10)}
          />
        </div>
        <div className="h-64 shrink-0 overflow-auto border-t border-slate-200">
          <ThermalTable
            owner={owner}
            result={res}
            margin={Number(project.settings.thermal_margin_c ?? 10)}
          />
        </div>
      </main>
      <aside className="w-80 shrink-0 overflow-y-auto border-l border-slate-200">
        <ThermalPanel owner={owner} schema={schema} result={res} system={result} />
      </aside>
    </div>
  );
}

function ThermalCanvas({
  owner,
  result,
  margin,
}: {
  owner: string;
  result?: ThermalResult;
  margin: number;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const sel = useThermalSel();
  const flow = useReactFlow();
  const [kind, setKind] = useState<ThermalLink["kind"]>("conductive");
  const [shown, setShown] = useState<ThermalCase>("hot");
  const [drag, setDrag] = useState<{ id: string; x: number; y: number } | null>(null);
  const [labels, setLabels] = useState(false);
  const items = itemsOf(project);
  const net = netOf(project, owner);
  const byItem = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const res = useMemo(() => new Map(result?.nodes.map((r) => [r.id, r])), [result]);
  const flows = useMemo(() => new Map(result?.links.map((l) => [l.id, l.flow])), [result]);

  const at = (n: ThermalNode, k: number) =>
    drag?.id === n.id ? drag : { x: n.x ?? (k % 4) * 260, y: n.y ?? Math.floor(k / 4) * 150 };
  const place = new Map(net.nodes.map((n, k) => [n.id, at(n, k)]));
  const nodes: TNode[] = net.nodes.map((n) => {
    const item = byItem.get(n.item ?? "");
    return {
      id: n.id,
      type: "tnode",
      position: place.get(n.id)!,
      selected: sel.node === n.id,
      data: {
        node: n,
        item,
        result: res.get(n.id),
        verdict: verdict(res.get(n.id), item, margin),
        shown,
      },
    };
  });
  const edges: Edge[] = net.links.map((l) => {
    const [sh, th] = facing(place.get(l.a) ?? { x: 0, y: 0 }, place.get(l.b) ?? { x: 0, y: 0 });
    const q = flows.get(l.id)?.[shown];
    const on = sel.link === l.id;
    return {
      id: l.id,
      source: l.a,
      target: l.b,
      sourceHandle: sh,
      targetHandle: th,
      selected: on,
      label:
        labels || on
          ? `${l.label ? `${l.label}: ` : ""}${linkText(l)}${q !== undefined ? ` · ${num(Math.abs(q), 3)} W` : ""}`
          : undefined,
      labelStyle: { fontSize: 10, fill: "var(--color-slate-700)" },
      labelBgStyle: { fill: "var(--color-white)", fillOpacity: 0.9 },
      labelBgPadding: [4, 2],
      style: {
        stroke: l.kind === "radiative" ? "var(--color-orange-500)" : "var(--color-red-700)",
        strokeWidth: on ? 3 : 1.6,
        strokeDasharray: l.kind === "radiative" ? "2 4" : undefined,
      },
    };
  });

  useEffect(() => {
    const t = setTimeout(() => void flow.fitView({ padding: 0.15, maxZoom: 1 }), 60);
    return () => clearTimeout(t);
  }, [owner, flow]);

  const newNode = (patch: Partial<ThermalNode>) => {
    let id = "";
    const xs = [...place.values()];
    const spot = {
      x: Math.max(0, ...xs.map((p) => p.x)) + 260,
      y: Math.min(0, ...xs.map((p) => p.y)),
    };
    edit((p) => {
      const [q, i] = addNode(p, owner, spot, patch);
      id = i;
      return q;
    });
    sel.selectNode(id);
  };

  const btn = "flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-slate-100";
  return (
    <div className="flex h-full w-full flex-col">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-slate-200 bg-white px-2 py-1 text-xs">
        <button className={btn} onClick={() => newNode({ name: "Node" })}>
          <Plus size={13} /> Node
        </button>
        <button
          className={btn}
          title="A node held at a fixed temperature (a launcher interface, a cooler's cold tip)"
          onClick={() => newNode({ name: "Boundary", kind: "boundary", t_fixed: 20 })}
        >
          <Plus size={13} /> Boundary
        </button>
        <button
          className={btn}
          title="A node for each item inside this one that has none yet"
          onClick={() => edit((p) => nodesForChildren(p, owner))}
        >
          <Wand2 size={13} /> Nodes for its parts
        </button>
        <span className="h-4 w-px bg-slate-200" />
        <span className="text-slate-500" title="Drag from a node's edge to another to draw a link">
          Draw
        </span>
        {(["conductive", "radiative"] as const).map((k) => (
          <button
            key={k}
            aria-pressed={kind === k}
            className={clsx(
              "rounded px-1.5 py-0.5",
              kind === k
                ? "bg-slate-200 font-medium text-slate-900"
                : "text-slate-600 hover:bg-slate-100",
            )}
            onClick={() => setKind(k)}
          >
            {k}
          </button>
        ))}
        <span className="h-4 w-px bg-slate-200" />
        <span className="text-slate-500">Flows in the</span>
        {CASES.map((c) => (
          <button
            key={c}
            aria-pressed={shown === c}
            className={clsx(
              "rounded px-1.5 py-0.5",
              shown === c
                ? c === "hot"
                  ? "bg-red-100 font-medium text-red-800"
                  : "bg-blue-100 font-medium text-blue-800"
                : "text-slate-600 hover:bg-slate-100",
            )}
            onClick={() => setShown(c)}
          >
            {c} case
          </button>
        ))}
        <label
          className="flex items-center gap-1 text-slate-600"
          title="Every link's conductance and the heat it passes (otherwise only the selected one's)"
        >
          <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />
          labels
        </label>
        {result && result.heater[shown] > 0 && (
          <span className="ml-auto flex items-center gap-1 text-orange-700">
            <Flame size={12} /> heaters {num(result.heater[shown], 3)} W
          </span>
        )}
      </div>
      <div className="relative min-h-0 flex-1">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          proOptions={{ hideAttribution: true }}
          connectionMode={ConnectionMode.Loose}
          nodesConnectable
          minZoom={0.2}
          onNodeClick={(_e, n) => sel.selectNode(n.id)}
          onEdgeClick={(_e, e) => sel.selectLink(e.id)}
          onPaneClick={() => sel.selectNode(null)}
          onNodeDrag={(_e, n) => setDrag({ id: n.id, ...n.position })}
          onNodeDragStop={(_e, n) => {
            setDrag(null);
            edit((p) => placeNode(p, owner, n.id, n.position.x, n.position.y));
          }}
          onConnect={(c) => {
            if (!c.source || !c.target || c.source === c.target) return;
            let id = "";
            edit((p) => {
              const [q, i] = addLink(p, owner, c.source, c.target, kind);
              id = i;
              return q;
            });
            sel.selectLink(id);
          }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} color="var(--color-slate-300)" />
          <Controls showInteractive={false} />
          <ReactFlowCredit />
        </ReactFlow>
      </div>
    </div>
  );
}

/** Every node's temperatures in both cases against its item's limits, its dissipation and its heater. */
function ThermalTable({
  owner,
  result,
  margin,
}: {
  owner: string;
  result?: ThermalResult;
  margin: number;
}) {
  const project = useStore((s) => s.project);
  const sel = useThermalSel();
  const items = itemsOf(project);
  const net = netOf(project, owner);
  const res = new Map(result?.nodes.map((r) => [r.id, r]));
  const th = "px-2 py-1 text-right font-medium";
  return (
    <table className="w-full border-collapse text-xs tabular-nums">
      <thead className="sticky top-0 bg-slate-50 text-left text-[11px] text-slate-500">
        <tr>
          <th className="px-2 py-1 font-medium">Node</th>
          <th className="px-2 py-1 font-medium">Stands for</th>
          <th className={th}>Hot</th>
          <th className={th}>Cold</th>
          <th className={th} title="The item's operating limits">
            Limits
          </th>
          <th className={th} title="Distance from the two cases to the limits">
            Margin
          </th>
          <th className={th} title="Its items' power in the case's mode, plus any extra">
            Dissipation hot / cold
          </th>
          <th className={th} title="Sun, albedo and Earth IR absorbed, orbit average">
            Absorbed hot / cold
          </th>
          <th className={th}>Heater hot / cold</th>
        </tr>
      </thead>
      <tbody>
        {net.nodes.map((n) => {
          const r = res.get(n.id);
          const item = items.find((i) => i.id === n.item);
          const lo = Number(item?.t_op_min ?? 0);
          const hi = Number(item?.t_op_max ?? 0);
          const ts = r ? CASES.map((c) => r.t[c]).filter((t): t is number => t !== null) : [];
          const m =
            lo < hi && ts.length ? Math.min(Math.min(...ts) - lo, hi - Math.max(...ts)) : null;
          return (
            <tr
              key={n.id}
              className={clsx(
                "cursor-default border-b border-slate-100",
                sel.node === n.id ? "bg-blue-50" : "hover:bg-slate-50",
              )}
              onClick={() => sel.selectNode(n.id)}
            >
              <td className="px-2 py-0.5 font-medium">{n.name}</td>
              <td className="px-2 text-slate-600">
                {item?.name ?? (n.kind === "boundary" ? "boundary" : "")}
              </td>
              <td className="px-2 text-right">{deg(r?.t.hot)}</td>
              <td className="px-2 text-right">{deg(r?.t.cold)}</td>
              <td className="px-2 text-right text-slate-500">
                {lo < hi ? `${lo} to ${hi} °C` : ""}
              </td>
              <td
                className={clsx(
                  "px-2 text-right",
                  m !== null &&
                    (m < 0 ? "font-semibold text-red-700" : m < margin && "text-amber-700"),
                )}
              >
                {m !== null ? `${num(m, 3)} °C` : ""}
              </td>
              <td className="px-2 text-right">
                {r ? `${num(r.dissipation.hot, 3)} / ${num(r.dissipation.cold, 3)} W` : ""}
              </td>
              <td className="px-2 text-right text-slate-600">
                {r && (r.absorbed.hot || r.absorbed.cold)
                  ? `${num(r.absorbed.hot, 3)} / ${num(r.absorbed.cold, 3)} W`
                  : ""}
              </td>
              <td className="px-2 text-right text-orange-700">
                {r && (r.heater.hot || r.heater.cold)
                  ? `${num(r.heater.hot, 3)} / ${num(r.heater.cold, 3)} W`
                  : ""}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** The selected node or link, or the network's cases and heat balance with nothing selected. */
function ThermalPanel({
  owner,
  schema,
  result,
  system,
}: {
  owner: string;
  schema?: Schema;
  result?: ThermalResult;
  system?: SystemResult | null;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const sel = useThermalSel();
  const go = useView((s) => s.go);
  const items = itemsOf(project);
  const net = netOf(project, owner);
  const node = net.nodes.find((n) => n.id === sel.node);
  const link = net.links.find((l) => l.id === sel.link);
  const inside = subtreeIds(items, owner);
  const nameOf = (id: string) => net.nodes.find((n) => n.id === id)?.name ?? "?";

  if (node) {
    const r = result?.nodes.find((x) => x.id === node.id);
    const specs = (schema?.system.thermal_node_fields ?? []).filter((f) =>
      node.kind === "boundary"
        ? ["name", "kind", "t_fixed"].includes(f.key)
        : f.key !== "t_fixed" &&
          (Number(node.area ?? 0) > 0 || !["alpha", "eps", "f_sun", "f_earth"].includes(f.key)),
    );
    return (
      <div className="text-xs">
        <Section
          title={node.name || "Node"}
          right={
            <button
              className="rounded p-0.5 text-slate-500 hover:bg-red-50 hover:text-red-700"
              aria-label="Delete node"
              title="Delete this node and its links"
              onClick={() => {
                edit((p) => removeNode(p, owner, node.id));
                sel.selectNode(null);
              }}
            >
              <Trash2 size={12} />
            </button>
          }
        >
          {node.kind !== "boundary" && (
            <label className="mb-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2">
              <span
                className="text-slate-600"
                title="The product-tree item it stands for: its dissipation heats this node, and it (and what's inside it) gets this node's temperatures"
              >
                Stands for
              </span>
              <select
                className="w-full rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs"
                value={node.item ?? ""}
                onChange={(e) =>
                  edit((p) => updateNode(p, owner, node.id, { item: e.target.value || null }))
                }
              >
                <option value="">(no item)</option>
                {items
                  .filter((i) => inside.has(i.id))
                  .map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.name}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <FieldRows
            specs={specs}
            values={node}
            onChange={(k, v) => edit((p) => updateNode(p, owner, node.id, { [k]: v }))}
          />
          {Number(node.area ?? 0) === 0 && node.kind !== "boundary" && (
            <p className="mt-1 text-slate-500">
              An internal node: give it an outside area if it radiates to space itself (a radiator,
              a panel).
            </p>
          )}
        </Section>
        {r && (
          <Section title="Heat balance">
            <dl className="grid grid-cols-[auto_1fr_1fr] gap-x-3 gap-y-0.5 tabular-nums">
              <dt />
              <dd className="font-medium text-red-700">hot</dd>
              <dd className="font-medium text-blue-700">cold</dd>
              {(
                [
                  ["Temperature", (c: ThermalCase) => deg(r.t[c])],
                  ["Dissipation", (c: ThermalCase) => `${num(r.dissipation[c], 3)} W`],
                  ["Absorbed", (c: ThermalCase) => `${num(r.absorbed[c], 3)} W`],
                  ["Heater", (c: ThermalCase) => `${num(r.heater[c], 3)} W`],
                  ["Radiated", (c: ThermalCase) => `${num(r.radiated[c], 3)} W`],
                ] as const
              ).map(([label, f]) => (
                <div key={label} className="contents">
                  <dt className="text-slate-500">{label}</dt>
                  <dd>{f("hot")}</dd>
                  <dd>{f("cold")}</dd>
                </div>
              ))}
            </dl>
            {node.item && (
              <button
                className="mt-2 rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100"
                onClick={() => go(node.item!, "diagram")}
              >
                Go to {items.find((i) => i.id === node.item)?.name}
              </button>
            )}
          </Section>
        )}
      </div>
    );
  }
  if (link) {
    const flow = result?.links.find((l) => l.id === link.id)?.flow;
    const specs = (schema?.system.thermal_link_fields ?? []).filter(
      (f) => f.key !== (link.kind === "radiative" ? "g" : "gr"),
    );
    return (
      <div className="text-xs">
        <Section
          title={`${nameOf(link.a)} - ${nameOf(link.b)}`}
          right={
            <button
              className="rounded p-0.5 text-slate-500 hover:bg-red-50 hover:text-red-700"
              aria-label="Delete link"
              onClick={() => {
                edit((p) => removeLink(p, owner, link.id));
                sel.selectLink(null);
              }}
            >
              <Trash2 size={12} />
            </button>
          }
        >
          <FieldRows
            specs={specs}
            values={link}
            onChange={(k, v) => edit((p) => updateLink(p, owner, link.id, { [k]: v }))}
          />
          {flow && (
            <p className="mt-2 text-slate-600 tabular-nums">
              {CASES.map((c) => (
                <span key={c} className="block">
                  {c} case: {num(Math.abs(flow[c]), 3)} W from{" "}
                  {nameOf(flow[c] >= 0 ? link.a : link.b)} to{" "}
                  {nameOf(flow[c] >= 0 ? link.b : link.a)}
                </span>
              ))}
            </p>
          )}
        </Section>
      </div>
    );
  }
  const cases = system?.mission.cases;
  const modeName = (id: string | null) => system?.modes.find((m) => m.id === id)?.name;
  return (
    <div className="text-xs">
      <Section title="Thermal network">
        <p className="text-slate-600">
          {net.nodes.length} nodes, {net.links.length} links. Select one to edit it; drag from a
          node&apos;s edge to another to link them.
        </p>
        {result?.issues.map((m) => (
          <p key={m} className="mt-1 text-amber-700">
            {m}
          </p>
        ))}
      </Section>
      {cases && (
        <Section title="Cases (from the mission)">
          <dl className="grid grid-cols-[auto_1fr_1fr] gap-x-3 gap-y-0.5 tabular-nums">
            <dt />
            <dd className="font-medium text-red-700">hot</dd>
            <dd className="font-medium text-blue-700">cold</dd>
            <dt className="text-slate-500">Beta</dt>
            <dd>{num(cases.hot.beta, 3)}°</dd>
            <dd>{num(cases.cold.beta, 3)}°</dd>
            <dt className="text-slate-500">Eclipse</dt>
            <dd>{num(cases.hot.eclipse_min, 3)} min</dd>
            <dd>{num(cases.cold.eclipse_min, 3)} min</dd>
            <dt className="text-slate-500">Mode</dt>
            <dd>{modeName(cases.hot.mode) ?? "orbit average"}</dd>
            <dd>{modeName(cases.cold.mode) ?? "orbit average"}</dd>
            <dt className="text-slate-500">Heaters</dt>
            <dd>{num(result?.heater.hot ?? 0, 3)} W</dd>
            <dd>{num(result?.heater.cold ?? 0, 3)} W</dd>
          </dl>
          <button
            className="mt-2 rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100"
            onClick={() => go(owner, "mission")}
          >
            Change the orbit, cases and modes
          </button>
        </Section>
      )}
      <Section title="Method">
        <p className="text-slate-500">
          Orbit-average steady state: each node balances its dissipation, its heater and what it
          absorbs from the sun, albedo and the Earth against what it passes on and radiates to
          space. A first-order sizing model for the early phases, not a substitute for a detailed
          transient analysis.
        </p>
      </Section>
    </div>
  );
}
