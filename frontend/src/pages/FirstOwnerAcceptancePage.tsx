import { useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { ApiError, SessionExpiredError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import type { AuthUser } from "../api/auth";
import { acceptFirstOwnerInvitation } from "../api/operator";

type Invitation = { invitation: string; token: string };

type Props = {
  authPanel: ReactNode;
  onAccepted: () => void;
  onSignOut: () => Promise<void>;
  request: AuthenticatedRequester;
  restoring: boolean;
  user: AuthUser | null;
};

export function FirstOwnerAcceptancePage({
  authPanel, onAccepted, onSignOut, request, restoring, user,
}: Props) {
  const [invitation, setInvitation] = useState<Invitation | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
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
      {invitation === null ? (
        <p role="alert">Reopen the invitation from your email to continue.</p>
      ) : invitation && (restoring ? (
        <p role="status">Restoring your session…</p>
      ) : user ? (
        <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <p>Signed in as {user.username}</p>
          <p>Confirm that you want to become the first Owner using the email address that received the invitation.</p>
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
        </section>
      ) : (
        <>
          <p>Sign in with the invited email address. If you need an account, register and verify your email first.</p>
          {authPanel}
        </>
      ))}
      {error && <p className="text-red-700" role="alert">{error}</p>}
      <a className="inline-block font-medium text-blue-700 underline" href="/manage">Go to Management</a>
    </main>
  );
}
