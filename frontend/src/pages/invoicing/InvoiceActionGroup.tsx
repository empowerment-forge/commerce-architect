import type { ReactNode } from "react";

export function InvoiceActionGroup({ label, children }: { label?: string; children: ReactNode }) {
  const actions = <div className="flex flex-wrap gap-2">{children}</div>;
  if (!label) return actions;
  return (
    <div role="group" aria-label={label} className="rounded-md border border-slate-200 bg-slate-50 p-3 sm:flex sm:items-baseline sm:gap-4">
      <p className="mb-2 text-sm font-semibold text-slate-800 sm:mb-0 sm:w-40 sm:shrink-0">{label}</p>
      {actions}
    </div>
  );
}
