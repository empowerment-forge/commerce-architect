import { useEffect, useState } from "react";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import { Feedback } from "../components/Feedback";
import type { FormEvent } from "react";

import { confirmPasswordReset } from "../api/auth";
import { ApiError } from "../api/client";
import { PasswordInput } from "../components/PasswordInput";

type Props = { onReset: () => void };
type FieldErrors = { new_password?: string[]; confirm_password?: string[] };

export function PasswordResetPage({ onReset }: Props) {
  const [credentials] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return { uid: params.get("uid"), token: params.get("token") };
  });
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    window.history.replaceState({}, "", "/reset-password");
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSuccess(false);
    setFieldErrors({});
    const form = event.currentTarget;
    const data = new FormData(form);
    const newPassword = String(data.get("new_password"));
    const confirmPassword = String(data.get("confirm_password"));
    if (newPassword !== confirmPassword) {
      setFieldErrors({ confirm_password: ["Passwords do not match."] });
      return;
    }
    if (!credentials.uid || !credentials.token) {
      setError("This password reset link is invalid or expired.");
      return;
    }
    setBusy(true);
    try {
      await confirmPasswordReset(
        credentials.uid,
        credentials.token,
        newPassword,
        confirmPassword,
      );
      form.reset();
      onReset();
      setSuccess(true);
    } catch (requestError) {
      if (requestError instanceof ApiError) {
        const nextErrors: FieldErrors = {};
        for (const field of ["new_password", "confirm_password"] as const) {
          const value = requestError.body[field];
          if (Array.isArray(value)) nextErrors[field] = value.filter((item): item is string => typeof item === "string");
        }
        if (Object.keys(nextErrors).length) {
          setFieldErrors(nextErrors);
        } else {
          setError("This password reset link is invalid or expired.");
        }
      } else {
        setError("Password reset is unavailable right now. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-xl px-4 py-16">
      <section className="rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-bold">Reset password</h1>
        {success ? (
          <>
            <Feedback tone="success" className="mt-4">Password changed. Please sign in.</Feedback>
            <a className="mt-6 inline-block font-medium text-blue-700 underline" href="/login">Return to sign in</a>
          </>
        ) : (
          <ValidationForm className="mt-5 space-y-4" onSubmit={submit}
            fieldErrors={fieldErrors} feedback={error ? { text: error, tone: "error" } : undefined}
            actions={<div className="flex flex-wrap items-center gap-3">
              <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={busy} type="submit">{busy ? "Changing…" : "Change password"}</button>
              <a className="font-medium text-blue-700 underline" href="/">Cancel</a>
            </div>}>
            <label className="block text-sm font-medium" htmlFor="new-password">New password</label>
            <ValidationField><PasswordInput autoComplete="new-password" id="new-password" name="new_password" required visibilityLabel="Hold to show new password" /></ValidationField>
            <label className="block text-sm font-medium" htmlFor="confirm-password">Confirm password</label>
            <ValidationField><PasswordInput autoComplete="new-password" id="confirm-password" name="confirm_password" required visibilityLabel="Hold to show password confirmation" /></ValidationField>

          </ValidationForm>
        )}
      </section>
    </main>
  );
}
