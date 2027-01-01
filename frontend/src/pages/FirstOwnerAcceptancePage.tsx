import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import { requestFieldErrors } from "../components/validationMessages";
import type { ValidationErrors } from "../components/validationMessages";
import { Feedback } from "../components/Feedback";
import type { FormEvent, ReactNode } from "react";

import { ApiError, SessionExpiredError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import type { AuthUser } from "../api/auth";
import { acceptFirstOwnerInvitation, previewFirstOwnerInvitation, registerFirstOwner } from "../api/operator";
import { PasswordInput } from "../components/PasswordInput";

type Invitation = { invitation: string; token: string };

type Props = {
  authPanel: ReactNode;
  onAccepted: () => void;
  onRegistered: (access: string) => Promise<void>;
  onSignOut: () => Promise<void>;
  request: AuthenticatedRequester;
  restoring: boolean;
  user: AuthUser | null;
};

export function FirstOwnerAcceptancePage({
  authPanel, onAccepted, onRegistered, onSignOut, request, restoring, user,
}: Props) {
  const [invitation, setInvitation] = useState<Invitation | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [errors, setErrors] = useState<ValidationErrors>({});
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ organization_name: string; email: string } | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [signIn, setSignIn] = useState(false);
  const initialized = useRef(false);

  useLayoutEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    const params = new URLSearchParams(window.location.hash.slice(1));
    window.history.replaceState(null, "", window.location.pathname);
    const id = params.get("invitation");
    const token = params.get("token");
    setInvitation(id && token ? { invitation: id, token } : null);
  }, []);

  useEffect(() => {
    if (!invitation) return;
    const controller = new AbortController();
    void previewFirstOwnerInvitation(invitation, controller.signal)
      .then((details) => { if (!controller.signal.aborted) setPreview(details); })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setPreviewError(cause instanceof ApiError && cause.status === 429
          ? "Too many attempts. Wait a minute and reopen the invitation."
          : "This invitation could not be opened. Reopen the email or ask your installation supervisor for help.");
      });
    return () => controller.abort();
  }, [invitation]);

  async function register(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!invitation || busy) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    setErrors({});
    try {
      const { access } = await registerFirstOwner(invitation, String(fields.get("username")),
        String(fields.get("password")), String(fields.get("password_confirmation")));
      setSignIn(true);
      try {
        await onRegistered(access);
      } catch {
        setError("Ownership was established. Sign in through Management to continue.");
        return;
      }
      setInvitation(null);
      onAccepted();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 429) {
        setError("Too many attempts. Wait a minute and try again.");
      } else if (cause instanceof ApiError && cause.status === 400) {
        const fields = requestFieldErrors(cause, ["username", "password", "password_confirmation"]);
        setErrors(fields);
        const fieldError = Object.values(cause.body).find(Array.isArray);
        if (!Object.keys(fields).length) setError(cause.body.detail || (Array.isArray(fieldError) && typeof fieldError[0] === "string"
          ? fieldError[0] : "Check your account details and try again."));
      } else {
        setError("This invitation could not be accepted. If you already completed onboarding, sign in through Management.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function accept() {
    if (!invitation || busy) return;
    setBusy(true);
    setError(null);
    try {
      await acceptFirstOwnerInvitation(request, invitation);
      setInvitation(null);
      onAccepted();
    } catch (cause) {
      if (cause instanceof SessionExpiredError) return;
      if (cause instanceof ApiError && cause.status === 429) {
        setError("Too many attempts. Wait a minute and try again.");
      } else if (cause instanceof ApiError && [400, 403].includes(cause.status)) {
        setError("This invitation cannot be accepted. Verify the invited email address or ask your installation supervisor for help.");
      } else {
        setError("The invitation could not be accepted right now. Try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-xl space-y-5 px-4 py-12">
      <h1 className="text-2xl font-bold">Accept Organization ownership</h1>
      {preview && <p>You were invited to become the first Owner of <strong>{preview.organization_name}</strong> using <strong>{preview.email}</strong>.</p>}
      {invitation === null ? (
        <Feedback tone="error">Reopen the invitation from your email to continue.</Feedback>
      ) : previewError ? (
        <Feedback tone="error">{previewError}</Feedback>
      ) : invitation && (restoring || !preview ? (
        <p role="status">{restoring ? "Restoring your session…" : "Checking your invitation…"}</p>
      ) : user ? (
        <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap gap-4">
            <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60"
              disabled={busy} onClick={accept} type="button">
              {busy ? "Accepting…" : "Accept ownership"}
            </button>
            <button className="font-medium text-blue-700 underline" disabled={busy} onClick={() => {
              setError(null);
              void onSignOut();
            }} type="button">Use another account</button>
          </div>
          {error && <Feedback tone="error">{error}</Feedback>}
          <p>Signed in as {user.username}</p>
          <p>Confirm that you want to become the first Owner using the email address that received the invitation.</p>
        </section>
      ) : (
        <>
          <button className="block font-medium text-blue-700 underline" disabled={busy} onClick={() => {
            setError(null);
            setSignIn(!signIn);
          }} type="button">{signIn ? "Create a new account" : "Sign in to an existing account"}</button>
          {error && signIn && <Feedback tone="error">{error}</Feedback>}
          {signIn ? authPanel : (
            <ValidationForm className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
              onSubmit={register} fieldErrors={errors} feedback={error ? { text: error, tone: "error" } : undefined}
              actions={<button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60"
                disabled={busy} type="submit">{busy ? "Creating account…" : "Create account and accept ownership"}</button>}>
              <div>
                <label className="block text-sm font-medium" htmlFor="owner-username">Username</label>
                <ValidationField><input className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2"
                  id="owner-username" name="username" required maxLength={150} autoComplete="username" /></ValidationField>
              </div>
              <div>
                <label className="block text-sm font-medium" htmlFor="owner-password">Password</label>
                <ValidationField><PasswordInput id="owner-password" name="password" required autoComplete="new-password"
                  visibilityLabel="Hold to show password" /></ValidationField>
              </div>
              <div>
                <label className="block text-sm font-medium" htmlFor="owner-confirmation">Confirm password</label>
                <ValidationField><PasswordInput id="owner-confirmation" name="password_confirmation" required autoComplete="new-password"
                  visibilityLabel="Hold to show password confirmation" /></ValidationField>
              </div>

            </ValidationForm>
          )}
        </>
      ))}
      <a className="inline-block font-medium text-blue-700 underline" href="/manage">Go to Management</a>
    </main>
  );
}
