import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Feedback } from "../components/Feedback";

import { applyCIAMTransition, getCIAM } from "../api/ciam";
import type { CIAMAction } from "../api/ciam";
import { ApiError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import { reauthenticateCapability } from "../api/operator";
import type { OperatorOrganization } from "../types/operator";
import { CapabilityPasswordDialog, secondaryButton } from "./ProductCommerceDialogs";
import type { PasswordFeedback } from "./ProductCommerceDialogs";
import type { PasswordCooldown } from "./productCommerceProof";

type Props = {
  organization: OperatorOrganization;
  request: AuthenticatedRequester;
  cooldown: PasswordCooldown | null;
  onCooldown: (cooldown: PasswordCooldown) => void;
  onSignInAgain: () => void;
};

export function CIAMCard({ organization, request, cooldown, onCooldown, onSignInAgain }: Props) {
  const [configuration, setConfiguration] = useState<Awaited<ReturnType<typeof getCIAM>> | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [reload, setReload] = useState(0);
  const [action, setAction] = useState<CIAMAction | null>(null);
  const [pending, setPending] = useState(false);
  const [saving, setSaving] = useState(false);
  const [passwordError, setPasswordError] = useState<PasswordFeedback | null>(null);
  const [feedback, setFeedback] = useState<{ tone: "success" | "error" | "warning"; text: string } | null>(null);
  const mutation = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<"action" | "heading" | null>(null);
  const actionButton = useRef<HTMLButtonElement>(null);
  const canManage = organization.permissions.includes("organization.capabilities.manage");

  useEffect(() => {
    const controller = new AbortController();
    getCIAM(request, organization.id, controller.signal).then((current) => {
      if (!controller.signal.aborted) setConfiguration(current);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [organization.id, reload, request]);

  useEffect(() => () => mutation.current?.abort(), []);

  useLayoutEffect(() => {
    if (action || !returnFocus.current) return;
    const target = returnFocus.current === "action" ? actionButton.current : heading.current;
    returnFocus.current = null;
    target?.focus();
  }, [action]);

  function refresh() {
    setConfiguration(null);
    setLoadError(false);
    setReload((current) => current + 1);
  }

  function cancel() {
    mutation.current?.abort();
    mutation.current = null;
    setPending(false);
    returnFocus.current = "action";
    setAction(null);
  }

  async function confirmPassword(password: string) {
    if (!action || mutation.current) return;
    const controller = new AbortController();
    mutation.current = controller;
    const { signal } = controller;
    setPending(true);
    setPasswordError(null);

    try {
      const confirmation = reauthenticateCapability(request, organization.id, password, signal, "ciam.configuration");
      password = "";
      const { proof } = await confirmation;
      if (signal.aborted) return;
      returnFocus.current = "heading";
      setAction(null);
      setSaving(true);

      try {
        await applyCIAMTransition(request, organization.id, action.transition, proof, signal);
        if (!signal.aborted) setFeedback({ tone: "success", text: "CIAM configuration saved." });
      } catch {
        if (!signal.aborted) setFeedback({ tone: "warning", text: "The change could not be confirmed. Review the current CIAM configuration." });
      }
      if (!signal.aborted) refresh();
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.status === 429) {
        const delay = error.retryAfter && /^\d+$/.test(error.retryAfter) ? Number(error.retryAfter) : NaN;
        const fallback = !Number.isSafeInteger(delay);
        onCooldown({ deadline: Date.now() + (fallback ? 60 : delay) * 1000, fallback });
      } else if (error instanceof ApiError && error.body.code === "invalid_password") {
        setPasswordError({ text: "Current password is incorrect.", field: true });
      } else if (error instanceof ApiError && error.body.code === "reauthentication_unavailable") {
        onSignInAgain();
      } else if (error instanceof ApiError && error.body.code === "operator_not_authorized") {
        returnFocus.current = "heading";
        setAction(null);
        setFeedback({ tone: "error", text: "Operator authorization failed." });
        refresh();
      } else {
        setPasswordError({ text: "Password confirmation could not be completed. Try again." });
      }
    } finally {
      if (!signal.aborted) {
        mutation.current = null;
        setPending(false);
        setSaving(false);
      }
    }
  }

  return (
    <div className="mt-4 space-y-4 rounded-lg border border-slate-200 p-4">
      <h4 className="text-base font-semibold focus-visible:outline-blue-700" ref={heading} tabIndex={-1}>
        Customer Identity and Access Management (CIAM)
      </h4>
      {loadError ? (
        <>
          <button className={secondaryButton} onClick={refresh} type="button">Retry CIAM configuration</button>
        </>
      ) : configuration ? (
        <>
          {canManage && configuration.action && (
            <button
              className={secondaryButton}
              disabled={saving}
              onClick={() => {
                setFeedback(null);
                setPasswordError(null);
                setAction(configuration.action);
              }}
              ref={actionButton}
              type="button"
            >
              {configuration.action.label}
            </button>
          )}
        </>
      ) : <p role="status">Loading CIAM configuration…</p>}
      {loadError && <Feedback tone="error">CIAM configuration could not be loaded.</Feedback>}
      {feedback && <Feedback key={feedback.text} tone={feedback.tone} dismissible>{feedback.text}</Feedback>}
      {saving && <p role="status">Saving CIAM configuration…</p>}
      {configuration && !loadError && <p className="text-sm">Customer accounts: {configuration.enabled ? "Enabled" : "Disabled"}</p>}
      {action && (
        <CapabilityPasswordDialog
          action={action}
          cooldown={cooldown}
          error={passwordError}
          onCancel={cancel}
          onSubmit={confirmPassword}
          organization={organization.name}
          pending={pending}
        />
      )}
    </div>
  );
}
