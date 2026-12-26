import { useCallback, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import type { ComponentPropsWithRef } from "react";

type Props = Omit<ComponentPropsWithRef<"input">, "type"> & {
  id: string;
  visibilityLabel: string;
};

type Hold = { pointerId: number } | { key: string };

export function PasswordInput({ className = "", disabled, id, ref, visibilityLabel, ...props }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const hold = useRef<Hold | null>(null);
  const [revealed, setRevealed] = useState(false);
  useImperativeHandle(ref, () => input.current!, []);

  const conceal = useCallback(() => {
    if (!hold.current) return;
    hold.current = null;
    if (input.current) input.current.type = "password";
    setRevealed(false);
  }, []);

  useLayoutEffect(() => {
    const field = input.current!;
    function endPointerHold(event: PointerEvent) {
      const activeHold = hold.current;
      if (activeHold && "pointerId" in activeHold && activeHold.pointerId === event.pointerId) conceal();
    }
    function concealWhenHidden() {
      if (document.visibilityState === "hidden") conceal();
    }

    window.addEventListener("pointerup", endPointerHold, true);
    window.addEventListener("pointercancel", endPointerHold, true);
    window.addEventListener("blur", conceal);
    document.addEventListener("visibilitychange", concealWhenHidden);
    return () => {
      field.type = "password";
      hold.current = null;
      window.removeEventListener("pointerup", endPointerHold, true);
      window.removeEventListener("pointercancel", endPointerHold, true);
      window.removeEventListener("blur", conceal);
      document.removeEventListener("visibilitychange", concealWhenHidden);
    };
  }, [conceal]);

  return (
    <div className="flex min-w-0 gap-2">
      <input
        {...props}
        className={`w-full min-w-0 rounded-md border border-slate-300 px-3 py-2 [&::-ms-reveal]:hidden ${className}`}
        disabled={disabled}
        id={id}
        ref={input}
        type={revealed && !disabled ? "text" : "password"}
      />
      <button
        aria-controls={id}
        aria-label={visibilityLabel}
        className="flex min-h-11 w-11 shrink-0 touch-none select-none items-center justify-center rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 disabled:opacity-60"
        disabled={disabled}
        onBlur={conceal}
        onContextMenu={(event) => event.preventDefault()}
        onKeyDown={(event) => {
          if (event.key !== " " && event.key !== "Enter") return;
          event.preventDefault();
          if (event.repeat || hold.current) return;
          hold.current = { key: event.key };
          setRevealed(true);
        }}
        onKeyUp={(event) => {
          if (event.key !== " " && event.key !== "Enter") return;
          event.preventDefault();
          const activeHold = hold.current;
          if (activeHold && "key" in activeHold && activeHold.key === event.key) conceal();
        }}
        onLostPointerCapture={(event) => {
          const activeHold = hold.current;
          if (activeHold && "pointerId" in activeHold && activeHold.pointerId === event.pointerId) conceal();
        }}
        onPointerDown={(event) => {
          if (event.button !== 0 || !event.isPrimary || hold.current) return;
          event.currentTarget.focus();
          event.currentTarget.setPointerCapture?.(event.pointerId);
          hold.current = { pointerId: event.pointerId };
          setRevealed(true);
        }}
        type="button"
      >
        <svg aria-hidden="true" className="h-5 w-5" fill="none" focusable="false" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" viewBox="0 0 24 24">
          <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6Z" />
          <circle cx="12" cy="12" r="2.5" />
          {!revealed && <path d="m4 4 16 16" />}
        </svg>
      </button>
    </div>
  );
}
