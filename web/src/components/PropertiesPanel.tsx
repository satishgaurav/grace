import clsx from "clsx";
import { ArrowDown, ArrowDownUp, ArrowUp, GripVertical, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { fieldLabel, text } from "../format";
import {
  PART_REL_KEYS,
  addLink,
  linkEdgeId,
  linksOf,
  removeLink,
  updateLink,
  groupOf,
  movePort,
  parseFnNode,
  pushPartReliability,
  reorderPorts,
  setPorts,
  updateBlock,
} from "../project";
import { sortRails } from "../untangle";
import { edgeId, useLinkReview, useStore, useView } from "../store";
import type { Block, Port, Schema, SignalLink } from "../types";
import { useAnalysis } from "../hooks";
import { DataLinkFields, DataSection, FunctionProps } from "./DataProps";
import { FieldInput, FieldRows } from "./Field";
import { RedundancyBox } from "./RedundancyBox";
import { Section } from "./Section";
import { SelectionSummary } from "./SelectionSummary";

export function PropertiesPanel({ schema }: { schema?: Schema }) {
  const project = useStore((s) => s.project);
  const selected = useStore((s) => s.selected);
  const selectedEdge = useStore((s) => s.selectedEdge);
  if (!schema)
    return <div className="p-3 text-xs text-slate-400">Connecting to the PowerTree server…</div>;
  if (selectedEdge?.startsWith("link:")) return <LinkProps schema={schema} />;
  // a function inside a processor (Data view)
  const fn = selected.length === 1 ? parseFnNode(selected[0]) : null;
  const fnBlock = fn && project.blocks.find((x) => x.id === fn.block);
  if (fn && fnBlock && schema.data)
    return (
      <div className="text-xs">
        <FunctionProps schema={schema.data} block={fnBlock} fn={fn.fn} />
      </div>
    );
  if (selectedEdge) return <EdgeProps />;
  if (selected.length > 1)
    return (
      <>
        <SelectionSummary ids={selected} />
        <MultiProps schema={schema} ids={selected} />
        <RedundancyBox ids={selected} />
        <SelectionSummary ids={selected} part="details" />
      </>
    );
  const b = project.blocks.find((x) => x.id === selected[0]);
  if (!b)
    return (
      <div className="space-y-2 p-3 text-xs text-slate-500">
        <p>Select a block to edit it.</p>
        {!!project.link_suggestions?.length && (
          <button
            className="w-full rounded border border-violet-300 bg-violet-50 px-2 py-1.5 text-left text-violet-800 hover:bg-violet-100"
            onClick={() => useLinkReview.getState().setOpen(true)}
          >
            {project.link_suggestions.length} signal link
            {project.link_suggestions.length === 1 ? "" : "s"} suggested by the KiCad import -
            review…
          </button>
        )}
        <ul className="list-disc space-y-1 pl-4">
          <li>Drag parts from the palette onto the canvas</li>
          <li>Drag from an output dot to an input dot to wire them</li>
          <li>Drag on empty canvas to select several blocks; Delete removes</li>
        </ul>
      </div>
    );
  return <BlockProps key={b.id} schema={schema} block={b} />;
}

function BlockProps({ schema, block: b }: { schema: Schema; block: Block }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const setParam = (key: string, v: unknown) =>
    edit((p) => {
      const next = updateBlock(p, b.id, (x) => ({ ...x, params: { ...x.params, [key]: v } }));
      return PART_REL_KEYS.includes(key) ? pushPartReliability(next, b.id) : next;
    });
  const select = useStore((s) => s.select);
  const member = groupOf(project, b.id);
  const dataMode = useView((s) => s.wires) === "data";
  const peers = project.blocks.filter(
    (o) =>
      o.id !== b.id &&
      b.params.mpn &&
      !o.params.rel_own &&
      text(o.params.mpn).trim().toLowerCase() === text(b.params.mpn).trim().toLowerCase(),
  ).length;
  // Data view: only what the data budget needs - the block's role, its figures and its data links
  if (dataMode && schema.data)
    return (
      <div className="text-xs">
        <p className="border-b border-slate-200 px-3 py-2 text-[11px] text-slate-500">
          <b className="text-slate-800">{b.name}</b> - data view. Power and reliability settings are
          in the Both / Power views.
        </p>
        <DataSection schema={schema.data} block={b} />
        <SignalLinks block={b} />
      </div>
    );
  return (
    <div className="text-xs">
      <Section title={b.kind}>
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 gap-y-1">
          <span className="text-slate-600">Name</span>
          <FieldInput
            spec={{
              key: "name",
              label: "Name",
              type: "str",
              default: "",
              unit: "",
              scale: 1,
              lo: 0,
              hi: 0,
              decimals: 0,
              choices: [],
              tip: "",
            }}
            value={b.name}
            onChange={(v) =>
              edit((p) => updateBlock(p, b.id, (x) => ({ ...x, name: String(v).trim() || x.name })))
            }
          />
        </div>
        <div className="mt-1">
          <FieldRows specs={schema.state_fields} values={b.params} onChange={setParam} />
        </div>
      </Section>
      {project.system_states.length > 0 && (
        <Section title="Per-state overrides">
          <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 gap-y-1">
            {project.system_states.map((s) => (
              <label key={s} className="contents">
                <span className="truncate text-slate-600">{s}</span>
                <select
                  className="rounded border border-slate-300 px-1 py-0.5"
                  value={b.state_overrides[s] ?? "base"}
                  onChange={(e) =>
                    edit((p) =>
                      updateBlock(p, b.id, (x) => {
                        const o = { ...x.state_overrides };
                        if (e.target.value === "base") delete o[s];
                        else o[s] = e.target.value;
                        return { ...x, state_overrides: o };
                      }),
                    )
                  }
                >
                  {["base", "on", "idle", "off"].map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        </Section>
      )}
      <Section title="Component">
        <FieldRows specs={schema.component_fields} values={b.params} onChange={setParam} />
      </Section>
      {schema.block_fields[b.kind].length > 0 && (
        <Section title="Electrical / thermal">
          <FieldRows specs={schema.block_fields[b.kind]} values={b.params} onChange={setParam} />
        </Section>
      )}
      {schema.port_fields[b.kind].length > 0 && <PortsEditor schema={schema} block={b} />}
      {schema.data && (b.kind === "load" || (b.params.data_role ?? "none") !== "none") && (
        <DataSection schema={schema.data} block={b} />
      )}
      <SignalLinks block={b} />
      <Section title="Reliability">
        {member && (
          <p className="mb-1 flex items-center justify-between gap-2 rounded bg-blue-50 px-1.5 py-1 text-[11px] text-blue-900">
            <span>
              Branch {member.branch + 1} of <b>{member.group.name}</b> ({member.group.k}-of-
              {member.group.branches.length} {member.group.mode})
            </span>
            <button
              className="shrink-0 underline"
              onClick={() => select(member.group.branches.flat())}
            >
              Select group
            </button>
          </p>
        )}
        {peers > 0 && !b.params.rel_own && (
          <p className="mb-1 text-[11px] text-slate-500">
            MTBF/FIT data is shared with {peers} other {text(b.params.mpn)} block(s) - edits here
            update them too.
          </p>
        )}
        <LossChain block={b} />
        <FieldRows specs={schema.reliability_fields} values={b.params} onChange={setParam} />
      </Section>
      <FailureModes
        schema={schema}
        block={b}
        onChange={(modes) => setParam("failure_modes", modes)}
      />
    </div>
  );
}

function PortsEditor({ schema, block: b }: { schema: Schema; block: Block }) {
  const edit = useStore((s) => s.edit);
  const specs = schema.port_fields[b.kind];
  const defaults = Object.fromEntries(specs.map((f) => [f.key, f.default]));
  const title = {
    source: "Output rails",
    regulator: "Outputs",
    load: "Input rails",
    switch: "Ports",
  }[b.kind];
  const update = (ports: Port[]) => edit((p) => setPorts(p, b.id, ports));
  const move = (from: number, to: number) => edit((p) => movePort(p, b.id, from, to));
  const [dragged, setDragged] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const many = b.ports.length > 1 && b.kind !== "switch";
  const sortable =
    many && sortRails(useStore.getState().project, b.id) !== useStore.getState().project;
  const iconBtn =
    "rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-30 disabled:hover:bg-transparent";
  return (
    <Section
      title={title}
      right={
        <span className="flex items-center gap-1">
          {many && (
            <button
              className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-blue-700 hover:bg-blue-50 disabled:text-slate-400 disabled:hover:bg-transparent"
              title={
                sortable
                  ? "Put the rails in the order of what they're wired to, so the wires don't cross here"
                  : "The rails already follow the wiring"
              }
              disabled={!sortable}
              onClick={() => edit((p) => sortRails(p, b.id))}
            >
              <ArrowDownUp size={12} /> Sort by wiring
            </button>
          )}
          <button
            className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-blue-700 hover:bg-blue-50"
            onClick={() =>
              update([
                ...b.ports,
                { ...defaults, name: `${b.kind === "load" ? "VIN" : "VOUT"}${b.ports.length + 1}` },
              ])
            }
          >
            <Plus size={12} /> Add
          </button>
        </span>
      }
    >
      {many && (
        <p className="mb-1 text-[11px] text-slate-500">
          Drag a row by its handle, or use the arrows, to change the order on the block; wires stay
          on their rails.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="text-[11px]">
          <thead>
            <tr className="text-left text-slate-500">
              {many && <th />}
              {specs.map((f) => (
                <th key={f.key} className="pr-1 font-normal whitespace-nowrap" title={f.tip}>
                  {fieldLabel(f)}
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {b.ports.map((port, i) => (
              <tr
                key={i}
                className={clsx(
                  dragged === i && "opacity-40",
                  over === i &&
                    dragged !== null &&
                    dragged !== i &&
                    (dragged > i
                      ? "shadow-[inset_0_2px_0_0_#2563eb]"
                      : "shadow-[inset_0_-2px_0_0_#2563eb]"),
                )}
                onDragOver={(e) => {
                  if (dragged === null) return;
                  e.preventDefault();
                  setOver(i);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  if (dragged !== null) move(dragged, i);
                  setDragged(null);
                  setOver(null);
                }}
              >
                {many && (
                  <td className="pr-1 whitespace-nowrap">
                    <span
                      draggable
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move";
                        e.dataTransfer.setData("text/plain", String(i));
                        setDragged(i);
                      }}
                      onDragEnd={() => {
                        setDragged(null);
                        setOver(null);
                      }}
                      className="inline-flex cursor-grab items-center text-slate-400 hover:text-slate-700"
                      title="Drag to reorder"
                      aria-label={`Drag rail ${i + 1}`}
                    >
                      <GripVertical size={12} />
                    </span>
                    <span className="inline-block w-4 text-right text-slate-400 tabular-nums">
                      {i + 1}
                    </span>
                  </td>
                )}
                {specs.map((f) => (
                  <td key={f.key} className="min-w-20 pr-1 pb-0.5">
                    <FieldInput
                      spec={f}
                      value={port[f.key]}
                      onChange={(v) =>
                        update(b.ports.map((q, j) => (j === i ? { ...q, [f.key]: v } : q)))
                      }
                    />
                  </td>
                ))}
                <td className="whitespace-nowrap">
                  {many && (
                    <>
                      <button
                        className={iconBtn}
                        disabled={i === 0}
                        title="Move up"
                        aria-label={`Move rail ${i + 1} up`}
                        onClick={() => move(i, i - 1)}
                      >
                        <ArrowUp size={12} />
                      </button>
                      <button
                        className={iconBtn}
                        disabled={i === b.ports.length - 1}
                        title="Move down"
                        aria-label={`Move rail ${i + 1} down`}
                        onClick={() => move(i, i + 1)}
                      >
                        <ArrowDown size={12} />
                      </button>
                    </>
                  )}
                  <button
                    className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600 disabled:opacity-30"
                    disabled={b.ports.length <= 1}
                    title="Remove (wires to it are removed too)"
                    aria-label={`Remove rail ${i + 1}`}
                    onClick={() =>
                      edit((p) =>
                        reorderPorts(
                          p,
                          b.id,
                          b.ports.map((_, j) => j).filter((j) => j !== i),
                        ),
                      )
                    }
                  >
                    <Trash2 size={12} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

/** What else stops working when this block is lost (power and signal links, followed until redundancy steps
 * in), and the severity that follows from it. */
function LossChain({ block: b }: { block: Block }) {
  const row = useAnalysis().data?.reliability.blocks.find((x) => x.block_id === b.id);
  if (!row) return null;
  return (
    <p className="mb-1 rounded bg-slate-50 px-1.5 py-1 text-[11px] text-slate-600">
      {row.takes_out.length ? (
        <>
          Losing it takes out{" "}
          <span className="font-medium text-slate-800">
            {row.takes_out.map((st) => st.join(", ")).join(" → ")}
          </span>
        </>
      ) : (
        "Losing it takes out no other block"
      )}{" "}
      · severity <b>{row.severity_label}</b>
    </p>
  );
}

type Mode = {
  mode: string;
  share: number;
  effect: string;
  severity: string;
  detection: string;
  // FMECA worksheet text (ECSS-Q-ST-30-02)
  cause?: string;
  local_effect?: string;
  provisions?: string;
  remarks?: string;
};

const WORKSHEET: { key: "cause" | "local_effect" | "provisions" | "remarks"; label: string }[] = [
  { key: "cause", label: "Failure cause" },
  { key: "local_effect", label: "Local effect" },
  { key: "provisions", label: "Compensating provisions" },
  { key: "remarks", label: "Remarks / recommendations" },
];

function FailureModes({
  schema,
  block: b,
  onChange,
}: {
  schema: Schema;
  block: Block;
  onChange: (m: Mode[]) => void;
}) {
  const modes = (Array.isArray(b.params.failure_modes) ? b.params.failure_modes : []) as Mode[];
  const total = modes.reduce((s, m) => s + (Number(m.share) || 0), 0) * 100;
  const sev = schema.severity_choices.slice(1);
  const set = (i: number, patch: Partial<Mode>) =>
    onChange(modes.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  return (
    <Section
      title="Failure modes (FMEA)"
      right={
        <button
          className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-blue-700 hover:bg-blue-50"
          onClick={() =>
            onChange([
              ...modes,
              {
                mode: "",
                share: 0,
                effect: schema.failure_effects[0],
                severity: sev[sev.length - 1],
                detection: "",
              },
            ])
          }
        >
          <Plus size={12} /> Add mode
        </button>
      }
    >
      <p className="mb-1 text-[11px] text-slate-500">
        Shorts and overvoltage take out other blocks through the wiring and defeat redundancy.
        {modes.length
          ? ` Shares sum to ${total.toFixed(3).replace(/\.?0+$/, "")} %${total < 100 ? ` - the remaining ${(100 - total).toFixed(1)} % counts as loss of output.` : "."}`
          : " No modes: every failure is loss of output."}
      </p>
      {modes.map((m, i) => (
        <div
          key={i}
          className="mb-1 grid grid-cols-[1fr_4rem_auto] gap-1 rounded border border-slate-200 p-1"
        >
          <input
            className="rounded border border-slate-300 px-1"
            placeholder="Failure mode"
            value={m.mode}
            onChange={(e) => set(i, { mode: e.target.value })}
          />
          <input
            className="rounded border border-slate-300 px-1 text-right"
            title="Share of the part's failure rate [%]"
            value={String(Math.round(Number(m.share) * 1e5) / 1e3)}
            onChange={(e) => set(i, { share: Math.max(0, Number(e.target.value) || 0) / 100 })}
          />
          <button
            className="rounded p-0.5 text-slate-400 hover:text-red-600"
            onClick={() => onChange(modes.filter((_, j) => j !== i))}
          >
            <Trash2 size={12} />
          </button>
          <select
            className="col-span-3 rounded border border-slate-300"
            value={m.effect}
            onChange={(e) => set(i, { effect: e.target.value })}
          >
            {schema.failure_effects.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          {m.effect === "degraded" && (
            <select
              className="col-span-3 rounded border border-slate-300"
              value={m.severity}
              onChange={(e) => set(i, { severity: e.target.value })}
            >
              {sev.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          )}
          <input
            className="col-span-3 rounded border border-slate-300 px-1"
            placeholder="Detection method"
            value={m.detection}
            onChange={(e) => set(i, { detection: e.target.value })}
          />
          <details className="col-span-3 text-[11px]" open={WORKSHEET.some((w) => m[w.key])}>
            <summary className="cursor-pointer text-slate-500">FMECA worksheet</summary>
            <div className="mt-1 grid gap-1">
              {WORKSHEET.map((w) => (
                <input
                  key={w.key}
                  className="rounded border border-slate-300 px-1"
                  placeholder={w.label}
                  title={w.label}
                  value={m[w.key] ?? ""}
                  onChange={(e) => set(i, { [w.key]: e.target.value })}
                />
              ))}
            </div>
          </details>
        </div>
      ))}
    </Section>
  );
}

function MultiProps({ schema, ids }: { schema: Schema; ids: string[] }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const blocks = project.blocks.filter((b) => ids.includes(b.id));
  const rows: {
    label: string;
    choices: string[];
    get: (b: Block) => string;
    set: (b: Block, v: string) => Block;
  }[] = [
    {
      label: "State",
      choices: ["on", "idle", "off"],
      get: (b) => text(b.params.state, "on"),
      set: (b, v) => ({ ...b, params: { ...b.params, state: v } }),
    },
    ...project.system_states.map((s) => ({
      label: s,
      choices: ["base", "on", "idle", "off"],
      get: (b: Block) => b.state_overrides[s] ?? "base",
      set: (b: Block, v: string) => {
        const o = { ...b.state_overrides };
        if (v === "base") delete o[s];
        else o[s] = v;
        return { ...b, state_overrides: o };
      },
    })),
    {
      label: "Failure severity",
      choices: schema.severity_choices,
      get: (b) => text(b.params.severity, "auto"),
      set: (b, v) => ({ ...b, params: { ...b.params, severity: v } }),
    },
  ];
  return (
    <Section title={`Set for all ${blocks.length} selected blocks`}>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,11rem)] items-center gap-x-2 gap-y-1 text-xs">
        {rows.map((r) => {
          const values = new Set(blocks.map(r.get));
          return (
            <label key={r.label} className="contents">
              <span className="truncate text-slate-600">{r.label}</span>
              <select
                className="rounded border border-slate-300 px-1 py-0.5"
                value={values.size === 1 ? [...values][0] : "(mixed)"}
                onChange={(e) =>
                  e.target.value !== "(mixed)" &&
                  edit((p) => ({
                    ...p,
                    blocks: p.blocks.map((b) =>
                      ids.includes(b.id) ? r.set(b, e.target.value) : b,
                    ),
                  }))
                }
              >
                {values.size > 1 && <option>(mixed)</option>}
                {r.choices.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
          );
        })}
      </div>
    </Section>
  );
}

const LINK_HELP =
  "A signal link says a block needs another one to work without drawing power from it - a clock, voltage " +
  "reference, enable/reset or control/data link. If the provider fails, the dependent loses its function: the " +
  "provider takes the dependent's severity and its FMECA end effect names it. No current flows.";

/** A block's signal links: what it needs and what needs it, with a picker to add one. */
function SignalLinks({ block: b }: { block: Block }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const selectEdge = useStore((s) => s.selectEdge);
  const name = (id: string) => project.blocks.find((x) => x.id === id)?.name ?? id;
  const needs = linksOf(project).filter((l) => l.dependent === b.id);
  const feeds = linksOf(project).filter((l) => l.provider === b.id);
  const candidates = project.blocks
    .filter((o) => o.id !== b.id && !needs.some((l) => l.provider === o.id))
    .sort((x, y) => x.name.localeCompare(y.name));
  const row = (l: SignalLink, other: string) => (
    <li key={l.id} className="flex items-center gap-1">
      <button
        className="truncate text-left text-violet-700 hover:underline"
        title="Select this link"
        onClick={() => selectEdge(linkEdgeId(l))}
      >
        {name(other)}
        {l.label && <span className="text-slate-500"> · {l.label}</span>}
        {l.data && <span className="text-sky-700"> · data</span>}
      </button>
      <button
        className="ml-auto rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
        title="Remove this link"
        aria-label={`Remove link with ${name(other)}`}
        onClick={() => edit((p) => removeLink(p, l.id))}
      >
        <Trash2 size={12} />
      </button>
    </li>
  );
  return (
    <Section title="Signal links (non-power)">
      <p className="mb-1 text-[11px] text-slate-500" title={LINK_HELP}>
        Clocks, references, enables, control/data links this block needs or provides. On the canvas:
        drag from a block's bottom ◆ to the top ◆ of the block that needs it.
      </p>
      <div className="mb-1 grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-2 gap-y-0.5 text-[11px]">
        <span className="text-slate-600">Needs</span>
        <ul>
          {needs.length ? (
            needs.map((l) => row(l, l.provider))
          ) : (
            <li className="text-slate-400">–</li>
          )}
        </ul>
        <span className="text-slate-600">Provides to</span>
        <ul>
          {feeds.length ? (
            feeds.map((l) => row(l, l.dependent))
          ) : (
            <li className="text-slate-400">–</li>
          )}
        </ul>
      </div>
      <select
        className="w-full rounded border border-slate-300 px-1 py-0.5 text-[11px]"
        value=""
        aria-label="Add a block this one needs a signal from"
        onChange={(e) => e.target.value && edit((p) => addLink(p, e.target.value, b.id))}
      >
        <option value="">+ Needs a signal from…</option>
        {candidates.map((o) => (
          <option key={o.id} value={o.id}>
            {o.name}
          </option>
        ))}
      </select>
    </Section>
  );
}

/** A selected signal link: its label, whether it carries data (and over what), and removing it. */
function LinkProps({ schema }: { schema: Schema }) {
  const project = useStore((s) => s.project);
  const selectedEdge = useStore((s) => s.selectedEdge);
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const l = linksOf(project).find((x) => linkEdgeId(x) === selectedEdge);
  if (!l) return null;
  const name = (id: string) => project.blocks.find((x) => x.id === id)?.name ?? id;
  return (
    <Section title={l.data ? "Data link" : "Signal link"}>
      <p className="mb-2 text-xs text-slate-700">
        <b>{name(l.dependent)}</b> needs <b>{name(l.provider)}</b>
      </p>
      <div className="mb-2 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 text-xs">
        <span className="text-slate-600">Label</span>
        <input
          key={l.id}
          className="rounded border border-slate-300 px-1"
          placeholder="e.g. CLK, REF, EN"
          defaultValue={l.label}
          onBlur={(e) =>
            e.target.value.trim() !== l.label &&
            edit((p) => updateLink(p, l.id, { label: e.target.value.trim() }))
          }
        />
      </div>
      {schema.data && <DataLinkFields schema={schema.data} link={l} />}
      <p className="mb-2 text-[11px] text-slate-500">{LINK_HELP}</p>
      <div className="flex gap-1">
        <button
          className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50"
          onClick={() => select([l.provider])}
        >
          Select {name(l.provider)}
        </button>
        <button
          className="rounded border border-slate-300 px-2 py-0.5 text-xs text-red-700 hover:bg-red-50"
          onClick={() => {
            edit((p) => removeLink(p, l.id));
            select([]);
          }}
        >
          Remove link
        </button>
      </div>
    </Section>
  );
}

function EdgeProps() {
  const project = useStore((s) => s.project);
  const selectedEdge = useStore((s) => s.selectedEdge);
  const edit = useStore((s) => s.edit);
  const c = project.connections.find((x) => edgeId(x) === selectedEdge);
  if (!c) return null;
  const src = project.blocks.find((b) => b.id === c.src);
  const dst = project.blocks.find((b) => b.id === c.dst);
  const set = (patch: Partial<typeof c>) =>
    edit((p) => ({
      ...p,
      connections: p.connections.map((x) => (edgeId(x) === selectedEdge ? { ...x, ...patch } : x)),
    }));
  return (
    <Section title="Connection">
      <p className="mb-2 text-xs text-slate-600">
        {src?.name} → {dst?.name}
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,7rem)] items-center gap-x-2 gap-y-1 text-xs">
        <span className="text-slate-600" title="Cold standby: lower number takes the load first">
          Priority
        </span>
        <input
          className="rounded border border-slate-300 px-1 text-right"
          type="number"
          value={c.priority}
          onChange={(e) => set({ priority: Math.round(Number(e.target.value) || 0) })}
        />
        <span className="text-slate-600" title="Hot shared: relative share of the load current">
          Share
        </span>
        <input
          className="rounded border border-slate-300 px-1 text-right"
          type="number"
          step="0.1"
          min="0"
          value={c.share}
          onChange={(e) => set({ share: Math.max(0, Number(e.target.value) || 0) })}
        />
      </div>
    </Section>
  );
}
