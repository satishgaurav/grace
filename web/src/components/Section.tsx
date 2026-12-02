import type { ReactNode } from "react";

export function Section({
  title,
  children,
  right,
}: {
  title: string;
  children: ReactNode;
  right?: ReactNode;
}) {
  return (
    <section className="border-b border-slate-200 px-3 py-2">
      <div className="mb-1.5 flex items-center justify-between">
        <h3 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
          {title}
        </h3>
        {right}
      </div>
      {children}
    </section>
  );
}
