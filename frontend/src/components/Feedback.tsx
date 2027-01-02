import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

const styles = {
  success: "border-emerald-300 bg-emerald-50 text-emerald-950",
  error: "border-red-300 bg-red-50 text-red-950",
  warning: "border-amber-400 bg-amber-50 text-amber-950",
};

export const SUCCESS_FEEDBACK_MS = 8000;
export type FeedbackTone = keyof typeof styles;

type FeedbackProps = {
  tone: FeedbackTone;
  children: ReactNode;
  className?: string;
  polite?: boolean;
  reveal?: boolean;
  dismissible?: boolean;
  onDismiss?: () => void;
};

export function Feedback(props: FeedbackProps) {
  const message = typeof props.children === "string" ? props.children : "";
  return <FeedbackNotice key={`${props.tone}:${message}`} {...props} />;
}

function FeedbackNotice({
  tone, children, className = "", polite = false, reveal = true,
  dismissible = tone !== "warning", onDismiss,
}: FeedbackProps) {
  const notice = useRef<HTMLDivElement>(null);
  const [dismissed, setDismissed] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (reveal && !dismissed) notice.current?.scrollIntoView?.({ block: "nearest" });
  }, [dismissed, reveal]);

  useEffect(() => {
    if (tone !== "success" || dismissed || hovered || focused) return;
    const timer = window.setTimeout(() => setDismissed(true), SUCCESS_FEEDBACK_MS);
    return () => window.clearTimeout(timer);
  }, [dismissed, focused, hovered, tone]);

  if (dismissed) return null;
  return (
    <div ref={notice} data-feedback={tone} role={tone === "success" || polite ? "status" : "alert"}
      className={`flex min-w-0 items-start gap-2 rounded-md border px-3 py-2 text-sm ${styles[tone]} ${className}`}
      onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)} onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      }}>
      {tone === "warning" ? (
        <svg aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" viewBox="0 0 20 20"
          fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M9.13 3.5 2.3 15.5a1 1 0 0 0 .87 1.5h13.66a1 1 0 0 0 .87-1.5L10.87 3.5a1 1 0 0 0-1.74 0Z" />
          <path d="M10 7v4m0 3h.01" />
        </svg>
      ) : <span aria-hidden="true" className="shrink-0 font-bold">{tone === "success" ? "✓" : "×"}</span>}
      <div className="min-w-0 flex-1 break-words">
        {children}
      </div>
      {dismissible && (
        <button type="button" className="shrink-0 rounded px-1 font-medium underline focus-visible:outline"
          aria-label={`Dismiss ${tone} message`} onClick={() => { setDismissed(true); onDismiss?.(); }}>
          Dismiss
        </button>
      )}
    </div>
  );
}
