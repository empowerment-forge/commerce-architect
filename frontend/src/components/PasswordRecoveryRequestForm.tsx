import { useState } from "react";
import { ValidationField, ValidationForm } from "./ValidationForm";
import { requestFieldErrors } from "./validationMessages";
import type { ValidationErrors } from "./validationMessages";
import type { FormEvent } from "react";

import { requestPasswordReset } from "../api/auth";

type Props = { onCancel: () => void };

export function PasswordRecoveryRequestForm({ onCancel }: Props) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errors, setErrors] = useState<ValidationErrors>({});

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    setError(null);
    setErrors({});
    const form = event.currentTarget;
    const email = String(new FormData(form).get("email"));
    try {
      const result = await requestPasswordReset(email);
      setMessage(result.detail);
      form.reset();
    } catch (requestError) {
      const fields = requestFieldErrors(requestError, ["email"]);
      setErrors(fields);
      if (!fields.email) setError("Password recovery is unavailable right now. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-xl font-semibold">Reset your password</h2>
      <p className="mt-2 text-sm text-slate-600">Enter your account email address.</p>
      <ValidationForm className="mt-4 space-y-4" onSubmit={submit} fieldErrors={errors}
        feedback={message ? { text: message, tone: "success" } : error ? { text: error, tone: "error" } : undefined}
        actions={<div className="flex gap-3">
          <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={busy} type="submit">
            {busy ? "Sending…" : "Send recovery email"}
          </button>
          <button className="rounded-md border border-slate-300 px-4 py-2 font-medium" onClick={onCancel} type="button">Back to sign in</button>
        </div>}>
        <ValidationField label="Email"><input className="w-full rounded-md border border-slate-300 px-3 py-2"
          id="recovery-email" name="email" required type="email" /></ValidationField>
      </ValidationForm>
    </section>
  );
}
