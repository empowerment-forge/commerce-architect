import { useState } from "react";
import { ValidationField, ValidationForm } from "./ValidationForm";
import { requestFieldErrors } from "./validationMessages";
import type { ValidationErrors } from "./validationMessages";
import type { FormEvent } from "react";

import { resendVerification } from "../api/auth";
import { ApiError } from "../api/client";

type ResendVerificationFormProps = {
  collapsed?: boolean;
  initialEmail?: string;
  onCancel?: () => void;
  triggerLabel?: string;
};

export function ResendVerificationForm({
  collapsed = false,
  initialEmail = "",
  onCancel,
  triggerLabel = "Didn't receive the email? Resend verification",
}: ResendVerificationFormProps) {
  const [open, setOpen] = useState(!collapsed);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errors, setErrors] = useState<ValidationErrors>({});
  const [busy, setBusy] = useState(false);

  function cancel() {
    setMessage(null);
    setError(null);
    setErrors({});
    if (collapsed) setOpen(false);
    onCancel?.();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    setError(null);
    setErrors({});
    const email = String(new FormData(event.currentTarget).get("resend-email"));
    try {
      const result = await resendVerification(email);
      setMessage(result.detail);
    } catch (requestError) {
      const fields = requestFieldErrors(requestError, ["email"]);
      if (fields.email) setErrors({ "resend-email": fields.email });
      else setError(requestError instanceof ApiError && typeof requestError.body.detail === "string"
        ? requestError.body.detail
        : "Unable to request another verification email. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button
        className="mt-4 text-sm font-medium text-blue-700 underline"
        onClick={() => setOpen(true)}
        type="button"
      >
        {triggerLabel}
      </button>
    );
  }

  return (
    <ValidationForm className="mt-5 space-y-3 border-t border-slate-200 pt-5" onSubmit={submit} fieldErrors={errors}
      feedback={message ? { text: message, tone: "success" } : error ? { text: error, tone: "error" } : undefined}
      actions={<div className="mt-3 flex gap-3">
        <button
          className="rounded-md border border-blue-700 px-4 py-2 text-sm font-medium text-blue-700 disabled:opacity-60"
          disabled={busy}
          type="submit"
        >
          {busy ? "Requesting…" : "Resend verification email"}
        </button>
        {(collapsed || onCancel) && (
          <button className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium disabled:opacity-60" disabled={busy} onClick={cancel} type="button">
            Cancel
          </button>
        )}
      </div>}>
      <ValidationField label="Email address"><input className="w-full rounded-md border border-slate-300 px-3 py-2"
        defaultValue={initialEmail} id="resend-verification-email" name="resend-email" required type="email" /></ValidationField>
    </ValidationForm>
  );
}
