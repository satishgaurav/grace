import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { Loader2, X } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { packages as webPackages } from "virtual:open-source";
import { useState, type ReactNode } from "react";
import { api } from "../api";
import { useLookupEnabled } from "../hooks";
import { TAGLINE } from "../brand";
import { acceptSuggestions } from "../project";
import { untangleImport } from "../untangle";
import { useStore } from "../store";
import type { ImportReport, LookupResult, Project } from "../types";

export function Modal({
  open,
  onOpenChange,
  title,
  children,
  wide,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-slate-900/30" />
        <Dialog.Content
          className={`fixed top-1/2 left-1/2 z-50 flex max-h-[85vh] w-[92vw] -translate-x-1/2 -translate-y-1/2 flex-col rounded-lg bg-white shadow-xl ${wide ? "max-w-5xl" : "max-w-2xl"}`}
        >
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2">
            <Dialog.Title className="text-sm font-semibold">{title}</Dialog.Title>
            <Dialog.Close
              className="rounded p-1 text-slate-500 hover:bg-slate-100"
              aria-label="Close"
            >
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="sr-only">{title}</Dialog.Description>
          <div className="min-h-0 flex-1 overflow-auto p-4 text-xs">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

const btn =
  "rounded border border-slate-300 px-3 py-1 text-xs hover:bg-slate-50 disabled:opacity-40";
const primary =
  "rounded bg-blue-600 px-3 py-1 text-xs text-white hover:bg-blue-700 disabled:opacity-40";

/** Review the signal links a KiCad import found: tick the real ones and add them as links. */
export function LinkSuggestionsDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const project = useStore((s) => s.project);
  const edit = useStore((s) => s.edit);
  const list = project.link_suggestions ?? [];
  const [chosen, setChosen] = useState(() => new Set(list.map((_, i) => i)));
  const name = (id: string) => project.blocks.find((b) => b.id === id)?.name ?? id;
  const finish = (keep: Set<number>) => {
    edit((p) => acceptSuggestions(p, keep));
    onOpenChange(false);
  };
  const toggle = (i: number) =>
    setChosen((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Signal links found in the schematic">
      <p className="mb-2 text-slate-600">
        These clock, reference, enable and reset nets run from one block's output to another block's
        input. As a signal link, the block that needs the signal fails with its provider in the
        reliability analysis (severity, FMECA). Tick the ones that are real dependencies.
      </p>
      <ul className="mb-3 divide-y divide-slate-100 rounded border border-slate-200">
        {list.map((x, i) => (
          <li key={`${x.provider}-${x.dependent}`}>
            <label className="flex cursor-pointer items-start gap-2 px-2 py-1.5 hover:bg-slate-50">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={chosen.has(i)}
                onChange={() => toggle(i)}
              />
              <span className="w-9 shrink-0 font-semibold text-violet-700">{x.label}</span>
              <span>
                <b>{name(x.dependent)}</b> needs <b>{name(x.provider)}</b>
                <span className="block text-slate-500">{x.why}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="flex items-center gap-2">
        <button className={primary} disabled={!chosen.size} onClick={() => finish(chosen)}>
          Add {chosen.size} link{chosen.size === 1 ? "" : "s"}
        </button>
        <button className={btn} onClick={() => finish(new Set())}>
          Dismiss all
        </button>
        <span className="ml-auto text-slate-500">
          Close to decide later - they stay with the project.
        </span>
      </div>
    </Modal>
  );
}

export function KiCadImportDialog({
  open,
  onOpenChange,
  onLookup,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onLookup: (parts: string[]) => void;
}) {
  const load = useStore((s) => s.load);
  const lookupOn = useLookupEnabled();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ project: Project; report: ImportReport } | null>(null);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(
        await api.importKicad(
          [...files].filter((f) => /\.(kicad_pro|kicad_sch|net|xml|zip)$/i.test(f.name)),
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const open_ = (lookup: boolean) => {
    if (!result) return;
    if (
      useStore.getState().dirty &&
      !confirm("Replace the current project? Unsaved changes are lost.")
    )
      return;
    load(untangleImport(result.project), null);
    onOpenChange(false);
    if (lookup) onLookup(result.report.lookup_candidates);
    setResult(null);
  };

  const r = result?.report;
  const sections: [string, string[]][] = r
    ? [
        [`Check (${r.warnings.length})`, r.warnings],
        [`Regulators (${r.regulators.length})`, r.regulators],
        [`Switches / diodes (${r.switches.length})`, r.switches],
        [`Loads (${r.loads.length})`, r.loads],
        [`Sources (${r.sources.length})`, r.sources],
        [`Passed through - inductors, ferrites, shunts, 0R links (${r.merged.length})`, r.merged],
        [`Filled from your part library (${r.from_library.length})`, r.from_library],
        [
          `Suggested signal links - you confirm them after opening (${r.link_suggestions.length})`,
          r.link_suggestions,
        ],
      ]
    : [];
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Import KiCad schematic" wide>
      <p className="mb-2 text-slate-600">
        Choose the project's <b>.kicad_pro and every .kicad_sch</b> (or the whole project folder, or
        a .zip of it), or a KiCad netlist (.net / .xml). The power tree is built from the schematic:
        regulators, switches, loads per rail, sources - KiCad 6-10.
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label className={btn}>
          Choose files…
          <input
            type="file"
            multiple
            accept=".kicad_pro,.kicad_sch,.net,.xml,.zip"
            className="hidden"
            onChange={(e) => void upload(e.target.files)}
          />
        </label>
        <label className={btn}>
          Choose project folder…
          <input
            type="file"
            className="hidden"
            {...({ webkitdirectory: "" } as object)}
            onChange={(e) => void upload(e.target.files)}
          />
        </label>
        {busy && <Loader2 size={14} className="animate-spin text-slate-500" />}
        {error && <span className="text-red-700">{error}</span>}
      </div>
      {r && (
        <>
          <p className="mb-2 font-medium">{r.summary}</p>
          {sections
            .filter(([, items]) => items.length)
            .map(([title, items], i) => (
              <details key={title} open={i === 0} className="mb-1 rounded border border-slate-200">
                <summary className="cursor-pointer bg-slate-50 px-2 py-1 font-medium">
                  {title}
                </summary>
                <ul className="list-disc space-y-0.5 py-1 pr-2 pl-6">
                  {items.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </details>
            ))}
          <p className="my-2 text-slate-500">
            Currents, efficiencies, θJA and MTBF/FIT aren't in a schematic: they start at the
            defaults unless a part with the same part number is in your library.
          </p>
          <div className="flex justify-end gap-2">
            {lookupOn && r.lookup_candidates.length > 0 && (
              <button className={btn} onClick={() => open_(true)}>
                Open and look up {r.lookup_candidates.length} part(s) online
              </button>
            )}
            <button className={primary} onClick={() => open_(false)}>
              Open as new project
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}

export function PartLookupDialog({
  open,
  onOpenChange,
  initial,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  initial: string;
}) {
  const qc = useQueryClient();
  const projectId = useStore((s) => s.project.id);
  const [text, setText] = useState(initial);
  const [rows, setRows] = useState<
    { query: string; status: "queued" | "running" | "done"; result?: LookupResult; save: boolean }[]
  >([]);
  const [scope, setScope] = useState<"global" | "project">("global");
  const [category, setCategory] = useState("Looked up");
  const [message, setMessage] = useState("");
  const [shown, setShown] = useState<number | null>(null);
  const running = rows.some((r) => r.status !== "done");

  const run = async () => {
    const queries = [
      ...new Set(
        text
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      ),
    ];
    setRows(queries.map((q) => ({ query: q, status: "queued", save: false })));
    setMessage("");
    let next = 0;
    const worker = async () => {
      while (next < queries.length) {
        const i = next++;
        setRows((rs) => rs.map((r, j) => (j === i ? { ...r, status: "running" } : r)));
        let result: LookupResult;
        try {
          result = await api.lookupPart(queries[i]);
        } catch (e) {
          result = {
            query: queries[i],
            ok: false,
            error: (e as Error).message,
            data: null,
            warnings: [],
            cost_usd: 0,
          };
        }
        setRows((rs) =>
          rs.map((r, j) => (j === i ? { ...r, status: "done", result, save: result.ok } : r)),
        );
      }
    };
    await Promise.all([worker(), worker(), worker()]); // three lookups in flight
  };

  const save = async () => {
    let n = 0;
    for (const r of rows) {
      const t = r.result?.template;
      if (!r.save || !t) continue;
      const { key: _key, ...rest } = t;
      void _key;
      await api.savePart({ ...rest, category, scope }, projectId);
      n++;
    }
    await qc.invalidateQueries({ queryKey: ["library"] });
    setRows((rs) => rs.map((r) => ({ ...r, save: false })));
    setMessage(`Saved ${n} part(s) to the ${scope} library - they're in the palette.`);
  };

  const cost = rows.reduce((s, r) => s + (r.result?.cost_usd ?? 0), 0);
  const detail = shown !== null ? rows[shown]?.result : undefined;
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Look up parts online" wide>
      <p className="mb-2 text-slate-600">
        One part per line: a part number, a datasheet URL, or both. Claude reads the manufacturer's
        datasheet and reliability data and returns rails, Iq, efficiency, θJA and MTBF/FIT with
        sources. <b>Check every value</b> - nothing is saved until you choose to. ~1-3 min and
        typically a few tens of cents per part (runs on the server's Anthropic account).
      </p>
      <textarea
        className="mb-2 h-20 w-full rounded border border-slate-300 p-1 font-mono"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={"LT3045\nTPS7H4003"}
      />
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <button className={primary} disabled={running || !text.trim()} onClick={() => void run()}>
          {running ? "Looking up…" : "Look up"}
        </button>
        <span className="ml-auto">Save to</span>
        <select
          className="rounded border border-slate-300 px-1"
          value={scope}
          onChange={(e) => setScope(e.target.value as "global" | "project")}
        >
          <option value="global">Global library</option>
          <option value="project">Project library</option>
        </select>
        <input
          className="w-32 rounded border border-slate-300 px-1"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        />
        <button
          className={btn}
          disabled={running || !rows.some((r) => r.save)}
          onClick={() => void save()}
        >
          Save selected
        </button>
      </div>
      {rows.length > 0 && (
        <table className="mb-2 w-full text-left">
          <thead className="text-slate-500">
            <tr>
              <th />
              <th>Query</th>
              <th>Status</th>
              <th>Part</th>
              <th>Kind</th>
              <th>Checks</th>
              <th>Est. cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const d = r.result?.data as Record<string, string> | null | undefined;
              return (
                <tr
                  key={r.query}
                  className={`cursor-pointer border-t border-slate-100 ${shown === i ? "bg-blue-50" : "hover:bg-slate-50"}`}
                  onClick={() => setShown(i)}
                >
                  <td>
                    <input
                      type="checkbox"
                      disabled={!r.result?.ok}
                      checked={r.save}
                      onChange={(e) =>
                        setRows((rs) =>
                          rs.map((x, j) => (j === i ? { ...x, save: e.target.checked } : x)),
                        )
                      }
                    />
                  </td>
                  <td>{r.query}</td>
                  <td className={r.result && !r.result.ok ? "text-red-700" : ""}>
                    {r.status === "done" ? (
                      r.result?.ok ? (
                        "done"
                      ) : (
                        r.result?.error
                      )
                    ) : r.status === "running" ? (
                      <Loader2 size={12} className="animate-spin" />
                    ) : (
                      "queued"
                    )}
                  </td>
                  <td>{d ? `${d.manufacturer ?? ""} ${d.part_number ?? ""}` : ""}</td>
                  <td>{d?.kind ?? ""}</td>
                  <td>
                    {r.result?.ok
                      ? r.result.warnings.length
                        ? `${r.result.warnings.length} to check`
                        : "ok"
                      : ""}
                  </td>
                  <td>{r.result ? `$${r.result.cost_usd.toFixed(2)}` : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {detail?.ok && detail.template && (
        <div className="rounded border border-slate-200 bg-slate-50 p-2">
          {detail.warnings.length > 0 && (
            <p className="mb-1 text-amber-700">Check: {detail.warnings.join("; ")}</p>
          )}
          <p className="mb-1">
            <b>Will be saved as:</b>{" "}
            {Object.entries(detail.template.params)
              .filter(([k]) => k !== "failure_modes")
              .map(([k, v]) => `${k} = ${String(v)}`)
              .join(", ")}
          </p>
          {(
            detail.data?.sources as { field: string; url: string; quote: string }[] | undefined
          )?.map((s) => (
            <p key={s.field + s.url}>
              <b>{s.field}</b>: “{s.quote}” -{" "}
              <a className="text-blue-700 underline" href={s.url} target="_blank" rel="noreferrer">
                {s.url}
              </a>
            </p>
          ))}
        </div>
      )}
      <p className="mt-2 text-slate-600">
        {message ||
          (rows.length
            ? `${rows.filter((r) => r.result?.ok).length} of ${rows.length} found · estimated cost $${cost.toFixed(2)}`
            : "")}
      </p>
    </Modal>
  );
}

const REPO = "https://github.com/satishgaurav/powertree";

function PackageTable({
  title,
  rows,
}: {
  title: string;
  rows: { name: string; version: string; license: string; url: string; note?: string }[];
}) {
  return (
    <section className="mb-3">
      <h3 className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
        {title} ({rows.length})
      </h3>
      <table className="w-full text-left text-xs">
        <thead className="text-slate-500">
          <tr>
            <th className="font-normal">Package</th>
            <th className="font-normal">Version</th>
            <th className="font-normal">Licence</th>
            <th className="font-normal">Project</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-t border-slate-100">
              <td className="py-0.5 pr-2" title={r.note}>
                {r.name}
              </td>
              <td className="pr-2 tabular-nums">{r.version}</td>
              <td className="pr-2">{r.license || "–"}</td>
              <td className="max-w-64 truncate">
                {r.url ? (
                  <a
                    className="text-blue-700 underline"
                    href={r.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {r.url.replace(/^https?:\/\//, "")}
                  </a>
                ) : (
                  "–"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function AboutDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const server = useQuery({ queryKey: ["about"], queryFn: api.about, staleTime: Infinity });
  const byName = (a: { name: string }, b: { name: string }) => a.name.localeCompare(b.name);
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="About PowerTree" wide>
      <div className="mb-3 flex items-start gap-3">
        <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="h-10 w-10" />
        <div>
          <p className="text-sm font-semibold">
            PowerTree {__APP_VERSION__}
            <span className="ml-2 font-normal text-slate-600">
              ·{" "}
              <a
                className="text-blue-700 underline"
                href={`${REPO}/blob/main/LICENSE`}
                target="_blank"
                rel="noreferrer"
              >
                {server.data?.license || "Apache-2.0"} licence
              </a>
            </span>
          </p>
          <p className="font-medium text-emerald-700 italic">{TAGLINE}</p>
          <p className="text-slate-600">
            Power-tree, heat and reliability (MTBF, ECSS-Q-ST-30 severity, FMEA / FMECA) analysis
            for electronics.
          </p>
          <p className="text-slate-600">
            Server{" "}
            {server.data
              ? `${server.data.version} · Python ${server.data.python}`
              : server.isError
                ? "not reachable"
                : "…"}{" "}
            ·{" "}
            <a className="text-blue-700 underline" href={REPO} target="_blank" rel="noreferrer">
              source code
            </a>
          </p>
        </div>
      </div>
      <p className="mb-3 text-slate-600">
        PowerTree is built on these open-source projects - thank you to their authors and
        maintainers.
      </p>
      <PackageTable
        title="Web app"
        rows={webPackages.filter((p) => p.role === "app").sort(byName)}
      />
      <PackageTable
        title="Build & test tools"
        rows={webPackages.filter((p) => p.role === "build").sort(byName)}
      />
      {server.data && (
        <PackageTable
          title="Server and engine (Python)"
          rows={server.data.packages.map((p) => ({
            ...p,
            note: `${p.summary} - used by the ${p.used_for}`,
          }))}
        />
      )}
      <section className="text-slate-600">
        <h3 className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
          Standards and services
        </h3>
        <ul className="list-disc space-y-0.5 pl-5">
          <li>
            Reliability model follows ECSS-Q-ST-30C Rev.1 (dependability) and ECSS-Q-ST-30-02 (FMEA
            / FMECA) -{" "}
            <a
              className="text-blue-700 underline"
              href="https://ecss.nl"
              target="_blank"
              rel="noreferrer"
            >
              ecss.nl
            </a>
          </li>
          <li>
            Online part lookup uses Claude via the Anthropic API (optional, on the server) -{" "}
            <a
              className="text-blue-700 underline"
              href="https://www.anthropic.com"
              target="_blank"
              rel="noreferrer"
            >
              anthropic.com
            </a>
          </li>
        </ul>
      </section>
    </Modal>
  );
}
