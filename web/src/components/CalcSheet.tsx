import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { api } from "../api";
import { sheetValue } from "../format";
import { useCalcSheet, useStore } from "../store";
import type { SheetItem, SheetSection } from "../types";

type Status = "ok" | "warn" | "error" | null;

const tone = (s: Status) =>
  s === "error"
    ? "bg-red-50 text-red-800"
    : s === "warn"
      ? "bg-amber-50 text-amber-800"
      : s === "ok"
        ? "text-emerald-800"
        : undefined;

const dot = (s: Status) =>
  clsx(
    "inline-block h-2 w-2 shrink-0 rounded-full",
    s === "error" ? "bg-red-500" : s === "warn" ? "bg-amber-500" : "bg-emerald-500",
  );

function Item({ it }: { it: SheetItem }) {
  if ("head" in it)
    return (
      <tr>
        <td
          colSpan={5}
          className="pt-3 pb-1 text-[11px] font-semibold tracking-wide text-sky-800 uppercase"
        >
          {it.head}
        </td>
      </tr>
    );
  if ("columns" in it)
    return (
      <tr>
        <td colSpan={5} className="py-1">
          <div className="overflow-x-auto rounded border border-slate-200">
            <table className="w-full text-[11px]">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  {it.columns.map((c, i) => (
                    <th key={i} className="px-2 py-1 text-left font-medium whitespace-nowrap">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {it.rows.map((r, i) => (
                  <tr key={i} className={clsx("border-t border-slate-100", tone(it.status[i]))}>
                    {r.map((v, j) => (
                      <td
                        key={j}
                        className={clsx(
                          "px-2 py-0.5",
                          it.wrap ? "align-top" : "whitespace-nowrap",
                          typeof v === "number" && "text-right tabular-nums",
                        )}
                      >
                        {sheetValue(v)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </td>
      </tr>
    );
  if (typeof it.value === "string" && it.value.length > 16)
    // a sentence rather than a figure: give it the value, unit and how columns
    return (
      <tr className={clsx("border-t border-slate-100", tone(it.status))}>
        <td className="py-0.5 pr-3 text-slate-700">{it.label}</td>
        <td colSpan={3} className="py-0.5 pr-3 font-medium">
          {it.value}
        </td>
        <td className="py-0.5 text-slate-500">{it.note}</td>
      </tr>
    );
  return (
    <tr className={clsx("border-t border-slate-100", tone(it.status))}>
      <td className="py-0.5 pr-3 text-slate-700">{it.label}</td>
      <td className="py-0.5 pr-1 text-right font-medium whitespace-nowrap tabular-nums">
        {sheetValue(it.value)}
      </td>
      <td className="py-0.5 pr-3 pl-1 text-slate-500">{it.unit}</td>
      <td className="py-0.5 pr-3 font-mono text-[10px] text-slate-500">{it.how}</td>
      <td className="py-0.5 text-slate-500">{it.note}</td>
    </tr>
  );
}

function Section({ s }: { s: SheetSection }) {
  return (
    <section id={`calc-${s.id}`} className="mb-5 scroll-mt-2">
      <h3 className="mb-1 flex items-center gap-2 border-b border-slate-300 pb-1 text-sm font-semibold text-slate-900">
        <span className={dot(s.status)} />
        {s.title}
      </h3>
      <table className="w-full table-fixed text-xs">
        <thead className="text-left text-[10px] text-slate-400 uppercase">
          <tr>
            <th className="w-[22%] font-normal">Description</th>
            <th className="w-[10%] pr-1 text-right font-normal">Value</th>
            <th className="w-[7%] pl-1 font-normal">Units</th>
            <th className="w-[27%] font-normal">How</th>
            <th className="font-normal">Comment</th>
          </tr>
        </thead>
        <tbody>
          {s.items.map((it, i) => (
            <Item key={i} it={it} />
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** The data-rate budget step by step - every input, intermediate value and result, like a sizing workbook. */
export function CalcSheet() {
  const { open, focus, close } = useCalcSheet();
  const project = useStore((s) => s.project);
  const q = useQuery({
    queryKey: ["datasheet", project],
    queryFn: ({ signal }) => api.dataSheet(project, signal),
    enabled: open,
    retry: false,
  });
  const body = useRef<HTMLDivElement>(null);
  const jump = (id: string) =>
    body.current?.querySelector(`#calc-${CSS.escape(id)}`)?.scrollIntoView?.({ block: "start" });
  useEffect(() => {
    if (open && focus && q.data) requestAnimationFrame(() => jump(focus));
  }, [open, focus, q.data]);
  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-slate-900/30" />
        <Dialog.Content className="fixed inset-4 z-50 flex flex-col rounded-lg bg-white shadow-xl">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2">
            <Dialog.Title className="text-sm font-semibold">
              Data-rate calculation sheet
            </Dialog.Title>
            <span className="ml-3 flex-1 truncate text-[11px] text-slate-500">
              Rates for the active system state; mission figures over the mission profile. Excel
              export includes this sheet.
            </span>
            <Dialog.Close
              className="rounded p-1 text-slate-500 hover:bg-slate-100"
              aria-label="Close"
            >
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="sr-only">
            The data-rate budget step by step
          </Dialog.Description>
          <div className="flex min-h-0 flex-1">
            <nav className="w-56 shrink-0 overflow-auto border-r border-slate-200 p-2 text-xs max-[700px]:hidden">
              {q.data?.map((s) => (
                <button
                  key={s.id}
                  onClick={() => jump(s.id)}
                  className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left hover:bg-slate-100"
                >
                  <span className={dot(s.status)} />
                  <span className="truncate">{s.title}</span>
                </button>
              ))}
            </nav>
            <div ref={body} className="min-w-0 flex-1 overflow-auto p-4">
              {q.isLoading && <p className="text-xs text-slate-500">Working it out…</p>}
              {q.error && (
                <p className="text-xs text-red-700">Could not get the sheet: {q.error.message}</p>
              )}
              {q.data && q.data.length <= 1 && (
                <p className="mb-3 text-xs text-slate-600">
                  No data path yet: give blocks a data role and join them with data links (Data
                  view).
                </p>
              )}
              {q.data?.map((s) => (
                <Section key={s.id} s={s} />
              ))}
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
