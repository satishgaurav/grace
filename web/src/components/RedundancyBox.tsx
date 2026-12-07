import { GitFork } from "lucide-react";
import { useState } from "react";
import {
  addGroup,
  groupExits,
  groupOf,
  groupsOf,
  removeGroup,
  splitBranches,
  updateGroup,
  wireParallel,
} from "../project";
import { useStore } from "../store";
import type { RedundancyGroup } from "../types";
import { Section } from "./Section";

const field = "rounded border border-slate-300 bg-white px-1 py-0.5 text-xs";

function GroupControls({
  n,
  k,
  mode,
  onK,
  onMode,
}: {
  n: number;
  k: number;
  mode: RedundancyGroup["mode"];
  onK: (k: number) => void;
  onMode: (m: RedundancyGroup["mode"]) => void;
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 gap-y-1 text-xs">
      <span className="text-slate-600" title="How many branches must work for the group to work">
        Branches required
      </span>
      <select className={field} value={k} onChange={(e) => onK(Number(e.target.value))}>
        {Array.from({ length: n }, (_, i) => i + 1).map((v) => (
          <option key={v} value={v}>
            {v} of {n}
          </option>
        ))}
      </select>
      <span
        className="text-slate-600"
        title="Active: every branch runs (and ages) all the time and they can share the work. Standby: a spare branch is switched on only when the running one fails."
      >
        Mode
      </span>
      <select
        className={field}
        value={mode}
        onChange={(e) => onMode(e.target.value as RedundancyGroup["mode"])}
      >
        <option value="active">active (all running)</option>
        <option value="standby">standby (spare switched in)</option>
      </select>
    </div>
  );
}

function Branches({ branches }: { branches: string[][] }) {
  const blocks = useStore((s) => s.project.blocks);
  const name = (id: string) => blocks.find((b) => b.id === id)?.name ?? id;
  return (
    <ol className="mb-1.5 space-y-0.5 text-[11px]">
      {branches.map((br, i) => (
        <li key={i} className="flex gap-1">
          <span className="shrink-0 text-slate-500">Branch {i + 1}:</span>
          <span className="truncate" title={br.map(name).join(" → ")}>
            {br.map(name).join(" → ")}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** Whether every branch hands power on to the blocks after the group, and a button to make it so. */
function ParallelWiring({
  exits,
  result,
  onWire,
}: {
  exits: number[]; // per branch: wires leaving the group
  result: { added: number; problems: string[] } | null;
  onWire: () => void;
}) {
  const idle = exits.map((n, i) => (n ? 0 : i + 1)).filter(Boolean);
  const uneven = exits.some((n) => n !== exits[0]);
  return (
    <div className="mt-2 space-y-1 text-[11px]">
      {idle.length > 0 && exits.some(Boolean) ? (
        <p className="rounded bg-amber-50 px-1.5 py-1 text-amber-900">
          Branch {idle.join(", ")} feeds nothing outside the group, so it can't take over. Wire it
          in parallel with the others.
        </p>
      ) : (
        uneven && <p className="text-slate-500">The branches feed different numbers of inputs.</p>
      )}
      <button
        className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50"
        title="Connect each branch's matching output to every input the group feeds, and set those inputs' redundancy to the group's mode (active: shared, standby: spares in branch order)"
        onClick={onWire}
      >
        Wire in parallel
      </button>
      {result && (
        <p className={result.problems.length ? "text-amber-800" : "text-slate-500"}>
          {result.added
            ? `Added ${result.added} wire${result.added === 1 ? "" : "s"}.`
            : "Nothing to add."}{" "}
          {result.problems.join("; ")}
        </p>
      )}
    </div>
  );
}

/** Make the selected parallel paths a redundancy group, or edit the group that is selected. */
export function RedundancyBox({ ids }: { ids: string[] }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const [name, setName] = useState("");
  const [k, setK] = useState(1);
  const [mode, setMode] = useState<RedundancyGroup["mode"]>("active");
  const [error, setError] = useState<string | null>(null);
  const [wired, setWired] = useState<{ id: string; added: number; problems: string[] } | null>(
    null,
  );

  const sel = new Set(ids);
  const exact = groupsOf(project).find((g) => {
    const members = g.branches.flat();
    return members.length === sel.size && members.every((id) => sel.has(id));
  });
  if (exact)
    return (
      <Section title={`Redundancy group: ${exact.name}`}>
        <Branches branches={exact.branches} />
        <div className="mb-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 text-xs">
          <span className="text-slate-600">Name</span>
          <input
            className={field}
            defaultValue={exact.name}
            onBlur={(e) =>
              e.target.value.trim() &&
              e.target.value !== exact.name &&
              edit((p) => updateGroup(p, exact.id, { name: e.target.value.trim() }))
            }
          />
        </div>
        <GroupControls
          n={exact.branches.length}
          k={exact.k}
          mode={exact.mode}
          onK={(v) => edit((p) => updateGroup(p, exact.id, { k: v }))}
          onMode={(v) => edit((p) => updateGroup(p, exact.id, { mode: v }))}
        />
        {exact.mode === "standby" && (
          <div className="mt-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 text-xs">
            <span
              className="text-slate-600"
              title="Probability that switching in the next branch works. Empty: the project's figure (Reliability tab)"
            >
              Switch-over success %
            </span>
            <input
              className={field}
              type="number"
              min={0}
              max={100}
              step="any"
              placeholder="project's"
              value={
                exact.switch_p === undefined ? "" : Number((exact.switch_p * 100).toPrecision(6))
              }
              onChange={(e) =>
                edit((p) =>
                  updateGroup(p, exact.id, {
                    switch_p:
                      e.target.value === ""
                        ? undefined
                        : Math.min(Math.max(Number(e.target.value), 0), 100) / 100,
                  }),
                )
              }
            />
          </div>
        )}
        <ParallelWiring
          exits={groupExits(project, exact).map((e) => e.length)}
          result={wired?.id === exact.id ? wired : null}
          onWire={() => {
            const r = wireParallel(project, exact.id);
            if (r.added) edit(() => r.project);
            setWired({ id: exact.id, added: r.added, problems: r.problems });
          }}
        />
        <button
          className="mt-2 rounded border border-slate-300 px-2 py-0.5 text-xs text-red-700 hover:bg-red-50"
          onClick={() => edit((p) => removeGroup(p, exact.id))}
        >
          Ungroup
        </button>
      </Section>
    );

  const grouped = ids.map((id) => groupOf(project, id)).find(Boolean);
  if (grouped)
    return (
      <Section title="Redundancy">
        <p className="text-[11px] text-slate-500">
          Some selected blocks are already in <b>{grouped.group.name}</b>. Select exactly that
          group's blocks to edit it, or only ungrouped blocks to make a new group.
        </p>
      </Section>
    );

  const branches = splitBranches(project, ids);
  if (branches.length < 2)
    return (
      <Section title="Redundancy">
        <p className="text-[11px] text-slate-500">
          To model redundant parallel paths, select the paths together (e.g. both motor-drive
          chains): each set of blocks wired to each other becomes one branch.
        </p>
      </Section>
    );

  const n = branches.length;
  const create = () => {
    try {
      edit((p) => addGroup(p, branches, { name, k: Math.min(k, n), mode }));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <Section title="Redundancy">
      <p className="mb-1 text-[11px] text-slate-500">
        The selection forms {n} separate paths. Group them so the design keeps working while enough
        of them do:
      </p>
      <Branches branches={branches} />
      <div className="mb-1 grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)] items-center gap-x-2 text-xs">
        <span className="text-slate-600">Name</span>
        <input
          className={field}
          placeholder="e.g. Motor drive"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </div>
      <GroupControls n={n} k={Math.min(k, n)} mode={mode} onK={setK} onMode={setMode} />
      <button
        className="mt-2 flex items-center gap-1 rounded bg-blue-600 px-2 py-1 text-xs text-white hover:bg-blue-700"
        onClick={create}
      >
        <GitFork size={12} /> Make redundancy group
      </button>
      {error && <p className="mt-1 text-[11px] text-red-700">{error}</p>}
    </Section>
  );
}
