import { GitFork } from "lucide-react";
import { useState } from "react";
import { addGroup, groupOf, groupsOf, removeGroup, splitBranches, updateGroup } from "../project";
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

/** Make the selected parallel paths a redundancy group, or edit the group that is selected. */
export function RedundancyBox({ ids }: { ids: string[] }) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const [name, setName] = useState("");
  const [k, setK] = useState(1);
  const [mode, setMode] = useState<RedundancyGroup["mode"]>("active");
  const [error, setError] = useState<string | null>(null);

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
