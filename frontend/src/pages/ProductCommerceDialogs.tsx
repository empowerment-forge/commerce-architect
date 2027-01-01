import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import { Feedback } from "../components/Feedback";
import type { FormEvent, ReactNode } from "react";

import type { CommerceAction } from "../api/productCommerce";
import { PasswordInput } from "../components/PasswordInput";
import type { PasswordCooldown } from "./productCommerceProof";

export const publicPresentationNotice =
  "The public Products section follows the saved presentation on the next public entry or refresh.";
export const buttonClass =
  "rounded-md px-4 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 " +
  "focus-visible:outline-offset-2 focus-visible:outline-blue-700 disabled:cursor-not-allowed disabled:opacity-60";
export const primaryButton = buttonClass + " bg-slate-900 text-white";
export const secondaryButton = buttonClass + " border border-slate-300 bg-white text-slate-900";
export const destructiveButton = buttonClass + " bg-red-700 text-white";

function CapabilityDialog({
  title, onCancel, children,
}: { title: string; onCancel: () => void; children: ReactNode }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useLayoutEffect(() => {
    const dialog = dialogRef.current!;
    dialog.showModal();
    dialog.querySelector<HTMLElement>("[data-initial-focus]")?.focus();
    return () => dialog.close();
  }, []);

  return (
    <dialog
      aria-labelledby={titleId}
      className="m-auto max-h-[90vh] w-[calc(100%-2rem)] max-w-md rounded-xl border border-slate-200 p-5 backdrop:bg-slate-950/50"
      onCancel={(event) => {
        event.preventDefault();
        onCancel();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onCancel();
        }
        if (event.key !== "Tab") return;
        const controls = event.currentTarget.querySelectorAll<HTMLElement>(":is(button, input):enabled");
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (!first || !last) return;
        if (event.shiftKey ? document.activeElement === first : document.activeElement === last) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        }
      }}
      ref={dialogRef}
    >
      <h2 className="text-lg font-semibold" id={titleId}>{title}</h2>
      {children}
    </dialog>
  );
}

export function DisableProductCommerceDialog({
  organization, isConfiguredStorefront, onCancel, onConfirm,
}: {
  organization: string; isConfiguredStorefront: boolean; onCancel: () => void; onConfirm: () => void;
}) {
  return (
    <CapabilityDialog title="Disable Product Commerce?" onCancel={onCancel}>
      <p className="mt-2 break-words font-medium">{organization}</p>
      <p className="mt-2 text-sm">
        This clears the configured public presentation. Existing products and images are retained.
        {isConfiguredStorefront && <> {publicPresentationNotice}</>}
      </p>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <button className={secondaryButton} data-initial-focus onClick={onCancel} type="button">Cancel</button>
        <button className={destructiveButton} onClick={onConfirm} type="button">Disable Product Commerce</button>
      </div>
    </CapabilityDialog>
  );
}

export type PasswordFeedback = { text: string; field?: boolean };

export function CapabilityPasswordDialog({
  organization, action, pending, error, cooldown, onCancel, onSubmit,
}: {
  organization: string;
  action: Pick<CommerceAction, "label" | "consequence">;
  pending: boolean;
  error: PasswordFeedback | null;
  cooldown: PasswordCooldown | null;
  onCancel: () => void;
  onSubmit: (password: string) => void;
}) {
  const fieldId = useId();
  const passwordErrors = useMemo(() => error?.field ? { password: [error.text] } : undefined, [error]);
  const field = useRef<HTMLInputElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!cooldown) return;
    const { deadline } = cooldown;
    let timer: ReturnType<typeof setTimeout>;
    function tick() {
      const time = Date.now();
      setNow(time);
      if (time < deadline) timer = setTimeout(tick, Math.min(250, deadline - time));
    }
    timer = setTimeout(tick, 0);
    return () => clearTimeout(timer);
  }, [cooldown]);
  useLayoutEffect(() => {
    if (pending) cancelButton.current?.focus();
  }, [pending]);

  const seconds = cooldown ? Math.max(0, Math.ceil((cooldown.deadline - now) / 1000)) : 0;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = field.current;
    if (pending || (cooldown && cooldown.deadline > Date.now()) || !input?.value) return;
    const password = input.value;
    input.value = "";
    onSubmit(password);
  }

  return (
    <CapabilityDialog title="Confirm your password" onCancel={onCancel}>
      <p className="mt-2 break-words font-medium">{organization}</p>
      <p className="mt-2 text-sm"><strong>{action.label}</strong> · {action.consequence}</p>
      <ValidationForm className="mt-4 space-y-3" onSubmit={submit}
        feedback={error && !error.field ? { text: error.text, tone: "error" } : undefined}
        fieldErrors={passwordErrors} actions={<div className="flex flex-wrap justify-end gap-2">
          <button className={secondaryButton} onClick={onCancel} ref={cancelButton} type="button">Cancel</button>
          <button className={primaryButton} disabled={pending || seconds > 0} type="submit">Confirm and continue</button>
        </div>}>
        <div>
          <label className="mb-1 block text-sm font-medium" htmlFor={fieldId}>Current password</label>
          <ValidationField field="password"><PasswordInput
            autoComplete="current-password"
            className="focus-visible:outline-blue-700"
            data-initial-focus
            disabled={pending}
            id={fieldId}
            ref={field}
            required
            visibilityLabel="Hold to show current password"
          /></ValidationField>
        </div>
        {seconds > 0 && (
          <Feedback tone="warning" polite>
            {cooldown?.fallback ? "Too many attempts. Try again in a minute." : `Too many attempts. Try again in ${seconds} seconds.`}
          </Feedback>
        )}
        {pending && <p className="text-sm" role="status">Confirming your password…</p>}

      </ValidationForm>
    </CapabilityDialog>
  );
}
