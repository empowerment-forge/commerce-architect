import type { ReactNode } from "react";

const styles = {
  success: "border-emerald-300 bg-emerald-50 text-emerald-950",
  error: "border-red-300 bg-red-50 text-red-950",
  warning: "border-amber-400 bg-amber-50 text-amber-950",
};

const indicators = { success: "✓", error: "×", warning: "!" };

export type FeedbackTone = keyof typeof styles;

export function Feedback({ tone, children, className = "", id, polite = false, announce = true }: {
  tone: FeedbackTone; children: ReactNode; className?: string; id?: string; polite?: boolean; announce?: boolean;
}) {
  return (
    <div id={id} role={announce ? (tone === "success" || polite ? "status" : "alert") : undefined}
      className={`flex min-w-0 gap-2 rounded-md border px-3 py-2 text-sm ${styles[tone]} ${className}`}>
      <span aria-hidden="true" className="shrink-0 font-bold">{indicators[tone]}</span>
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}
