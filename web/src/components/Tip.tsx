import * as Tooltip from "@radix-ui/react-tooltip";
import type { ReactNode } from "react";

/** Hover / focus tooltip: the operation's name in bold, then what it does. Works on disabled buttons too. */
export function Tip({
  name,
  detail,
  children,
}: {
  name: string;
  detail?: string;
  children: ReactNode;
}) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>
        {/* a wrapper, since a disabled button gets no pointer events */}
        <span className="inline-flex">{children}</span>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side="bottom"
          sideOffset={4}
          collisionPadding={8}
          className="z-50 max-w-72 rounded bg-slate-800 px-2 py-1 text-xs text-[#fff] shadow-md"
        >
          <span className="font-semibold">{name}</span>
          {detail && <span className="text-slate-300"> · {detail}</span>}
          <Tooltip.Arrow className="fill-slate-800" />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export const TipProvider = ({ children }: { children: ReactNode }) => (
  <Tooltip.Provider delayDuration={250} skipDelayDuration={150}>
    {children}
  </Tooltip.Provider>
);
