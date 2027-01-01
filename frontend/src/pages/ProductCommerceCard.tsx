import { useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import { Feedback } from "../components/Feedback";

import { ApiError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import {
  applyProductCommerceTransition, getProductCommerce,
} from "../api/productCommerce";
import { reauthenticateCapability } from "../api/operator";
import type { CommerceAction, CommerceCapability, CommerceState } from "../api/productCommerce";
import type { OperatorOrganization } from "../types/operator";
import {
  destructiveButton, DisableProductCommerceDialog, primaryButton, CapabilityPasswordDialog,
  publicPresentationNotice, secondaryButton,
} from "./ProductCommerceDialogs";
import type { PasswordFeedback } from "./ProductCommerceDialogs";
import type { PasswordCooldown, ProductCommerceProof } from "./productCommerceProof";

const storefrontBlocker = "This organization has no configured public storefront route.";
const changed = "The configuration changed. Review the current state before choosing an action.";
const uncertain = "The operation could not be confirmed. Refresh the configuration before trying again.";
const recorded = "The operation was recorded. The panel shows the latest configuration.";
const recordedRefreshFailure = "The operation was recorded. Current configuration could not be loaded.";
const proofRejected = "Recent authentication is required. Review the current state before choosing an action.";
const safeErrors: ReadonlyMap<string, string> = new Map([
  ["invalid_request", "The request is invalid."],
  ["invalid_operation_id", "An operation UUID is required."],
  ["invalid_transition", changed],
  ["storefront_not_configured", storefrontBlocker],
  ["operation_id_conflict", "The operation ID is already in use."],
  ["catalog_busy", "Product Commerce configuration is busy. Refresh and try again."],
  ["capability_unavailable", "Product Commerce is unavailable."],
  ["not_acceptable", "Request a JSON response."],
  ["unsupported_media_type", "Send a JSON request body."],
  ["method_not_allowed", "This method is unavailable."],
]);

type Intent = {
  operationId: string;
  action: CommerceAction;
  before: CommerceState;
  availability: string;
  recoveredProof: boolean;
};
type Phase = "loading" | "ready" | "confirm" | "password" | "saving" | "error";
type RefreshReason = { saved: CommerceState } | { uncertain: Intent } | { feedback: string };

type Props = {
  organization: OperatorOrganization;
  request: AuthenticatedRequester;
  proof: ProductCommerceProof;
  cooldown: PasswordCooldown | null;
  onCooldown: (cooldown: PasswordCooldown) => void;
  onAuthorizationLost: () => void;
  onSignInAgain: () => void;
  onTransitionSaved?: () => void;
  accessDenied: boolean;
};

function sameState(a: CommerceState, b: CommerceState) {
  return a.configured === b.configured && a.is_enabled === b.is_enabled && a.is_publicly_shown === b.is_publicly_shown;
}

function stillAvailable(intent: Intent, current: CommerceCapability) {
  return sameState(intent.before, current.state) && current.actions.some(
    (action) => action.transition === intent.action.transition && action.blockers.length === 0,
  );
}

function actionAvailability(actions: CommerceAction[]) {
  return actions.map(({ transition, blockers }) => `${transition}:${blockers.length === 0}`).join(",");
}

export function ProductCommerceCard({
  organization, request, proof, cooldown, onCooldown, onAuthorizationLost, onSignInAgain, onTransitionSaved, accessDenied,
}: Props) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [capability, setCapability] = useState<CommerceCapability | null>(null);
  const [dialogIntent, setDialogIntent] = useState<Intent | null>(null);
  const [retryIntent, setRetryIntent] = useState<Intent | null>(null);
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" | "warning" } | null>(null);
  const [passwordPending, setPasswordPending] = useState(false);
  const [passwordError, setPasswordError] = useState<PasswordFeedback | null>(null);
  const requestInFlight = useRef<AbortController | null>(null);
  const pendingIntent = useRef<Intent | null>(null);
  const refreshReason = useRef<RefreshReason | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<HTMLButtonElement | null>(null);

  function authorizationLost(error: unknown, recheck = true) {
    if (!(error instanceof ApiError) || error.status !== 403 || error.body.code !== "operator_not_authorized") {
      return false;
    }
    proof.clear();
    pendingIntent.current = null;
    refreshReason.current = null;
    if (recheck) {
      requestInFlight.current?.abort();
      onAuthorizationLost();
    } else {
      setPhase("error");
      setMessage({ text: "Operator authorization failed.", tone: "error" });
    }
    return true;
  }

  function run(task: (signal: AbortSignal) => Promise<void>) {
    if (requestInFlight.current) return;
    const controller = new AbortController();
    requestInFlight.current = controller;
    void task(controller.signal).finally(() => {
      if (requestInFlight.current === controller) requestInFlight.current = null;
    });
  }

  async function read(
    signal: AbortSignal, failure = "Product Commerce configuration could not be loaded.", recheck = true,
  ) {
    setCapability(null);
    setPhase("loading");
    setMessage(null);
    try {
      const current = await getProductCommerce(request, organization.id, signal);
      if (signal.aborted) return null;
      setCapability(current);
      setPhase("ready");
      return current;
    } catch (error) {
      if (!signal.aborted && !authorizationLost(error, recheck)) {
        setPhase("error");
        setMessage({ text: failure, tone: "error" });
      }
      return null;
    }
  }

  async function refresh(signal: AbortSignal, reason: RefreshReason | null = refreshReason.current, recheck = true) {
    refreshReason.current = reason;
    const failure = reason && "saved" in reason ? recordedRefreshFailure :
      reason && "uncertain" in reason ? uncertain :
        reason && "feedback" in reason ? reason.feedback + " Current configuration could not be loaded." : undefined;
    const current = await read(signal, failure, recheck);
    if (!current || signal.aborted) return;
    refreshReason.current = null;
    if (reason && "saved" in reason) {
      const text = sameState(current.state, reason.saved) ? "Product Commerce configuration saved." : recorded;
      setMessage({ text, tone: "success" });
    } else if (reason && "uncertain" in reason) {
      const unchanged = stillAvailable(reason.uncertain, current) &&
        reason.uncertain.availability === actionAvailability(current.actions);
      if (unchanged) setRetryIntent(reason.uncertain);
      setMessage({ text: unchanged ? uncertain : changed, tone: "warning" });
    } else if (reason && "feedback" in reason) {
      setMessage({ text: reason.feedback, tone: "error" });
    }
  }

  const initialRead = useEffectEvent(() => {
    run((signal) => refresh(signal, accessDenied ? { feedback: "Operator authorization failed." } : null, !accessDenied));
  });
  useLayoutEffect(() => {
    initialRead();
    return () => {
      requestInFlight.current?.abort();
      requestInFlight.current = null;
      pendingIntent.current = null;
      refreshReason.current = null;
    };
  }, []);

  useLayoutEffect(() => {
    if ((phase !== "ready" && phase !== "error") || !returnFocus.current) return;
    const target = returnFocus.current;
    returnFocus.current = null;
    if (target.isConnected && !target.disabled) target.focus();
    else heading.current?.focus();
  }, [phase]);

  function endIntent() {
    pendingIntent.current = null;
    setDialogIntent(null);
    setPasswordError(null);
    setPasswordPending(false);
  }

  function cancel() {
    requestInFlight.current?.abort();
    requestInFlight.current = null;
    endIntent();
    setPhase("ready");
  }

  function openPassword(intent: Intent) {
    setDialogIntent(intent);
    setPasswordError(null);
    setPasswordPending(false);
    setPhase("password");
  }

  async function save(intent: Intent, recentProof: string, signal: AbortSignal) {
    setPhase("saving");
    setDialogIntent(null);
    setPasswordError(null);
    setPasswordPending(false);

    let result: CommerceState;
    try {
      result = await applyProductCommerceTransition(request, organization.id, {
        transition: intent.action.transition, operation_id: intent.operationId,
      }, recentProof, signal);
    } catch (error) {
      if (signal.aborted || authorizationLost(error)) return;
      if (error instanceof ApiError && error.status === 403 && error.body.code === "recent_authentication_required") {
        proof.clear();
        if (!intent.recoveredProof) {
          const current = await read(signal);
          if (signal.aborted) return;
          if (current && stillAvailable(intent, current)) {
            intent.recoveredProof = true;
            openPassword(intent);
          } else {
            endIntent();
            if (current) setMessage({ text: changed, tone: "warning" });
          }
          return;
        }
        endIntent();
        await refresh(signal, { feedback: proofRejected });
        return;
      }

      endIntent();
      const safeDetail = error instanceof ApiError ? safeErrors.get(error.body.code ?? "") : undefined;
      if (error instanceof ApiError && (error.status === 409 ||
        (safeDetail && (error.status < 500 || error.status === 503 && error.body.code === "capability_unavailable")))) {
        const text = safeDetail ?? "The operation was rejected. Review the current configuration.";
        await refresh(signal, { feedback: text });
      } else {
        await refresh(signal, { uncertain: intent });
      }
      return;
    }
    if (signal.aborted) return;
    endIntent();
    onTransitionSaved?.();
    await refresh(signal, { saved: result });
  }

  function proceed() {
    const intent = pendingIntent.current;
    if (!intent || requestInFlight.current) return;
    const recentProof = proof.read();
    if (recentProof) run((signal) => save(intent, recentProof, signal));
    else openPassword(intent);
  }

  function select(button: HTMLButtonElement, action: CommerceAction, retry?: Intent) {
    if (phase !== "ready" || !capability || pendingIntent.current || requestInFlight.current || action.blockers.length) return;
    const intent = retry ?? {
      operationId: crypto.randomUUID(), action, before: capability.state,
      availability: actionAvailability(capability.actions), recoveredProof: false,
    };
    pendingIntent.current = intent;
    returnFocus.current = button;
    setRetryIntent(null);
    setMessage(null);
    if (!retry && action.transition === "disable" && capability.state.is_enabled) {
      setPhase("confirm");
    } else {
      proceed();
    }
  }

  function confirmPassword(password: string) {
    const intent = pendingIntent.current;
    if (!intent || requestInFlight.current || (cooldown && cooldown.deadline > Date.now())) return;
    run(async (signal) => {
      setPasswordPending(true);
      setPasswordError(null);
      const startedAt = Date.now();
      // Release the password from this interaction as soon as the request owns it.
      const pending = reauthenticateCapability(request, organization.id, password, signal, "product_commerce.configuration");
      password = "";
      try {
        const result = await pending;
        if (signal.aborted || pendingIntent.current !== intent) return;
        proof.save(result.proof, startedAt + result.expiresIn * 1000);
        const recentProof = proof.read();
        if (recentProof) {
          await save(intent, recentProof, signal);
          return;
        }
        setPasswordError({ text: "Password confirmation expired. Confirm your password again." });
      } catch (error) {
        if (signal.aborted || authorizationLost(error)) return;
        if (error instanceof ApiError && error.status === 429) {
          const retryAfter = error.retryAfter;
          const delay = retryAfter && /^\d+$/.test(retryAfter) ? Number(retryAfter) : NaN;
          const fallback = !Number.isSafeInteger(delay);
          onCooldown({ deadline: Date.now() + (fallback ? 60 : delay) * 1000, fallback });
        } else if (error instanceof ApiError && error.status === 400 && error.body.code === "invalid_password") {
          setPasswordError({ text: "Current password is incorrect", field: true });
        } else if (error instanceof ApiError && error.status === 400) {
          endIntent();
          await refresh(signal, { feedback: "Password confirmation could not be processed. Choose an action again." });
        } else if (error instanceof ApiError && error.status === 403 && error.body.code === "reauthentication_unavailable") {
          proof.clear();
          endIntent();
          onSignInAgain();
        } else {
          setPasswordError({ text: "Password confirmation could not be completed. Try again." });
        }
      } finally {
        if (!signal.aborted) setPasswordPending(false);
      }
    });
  }

  return (
    <div className="mt-4 space-y-4 rounded-lg border border-slate-200 p-4">
      <h4 className="text-base font-semibold focus-visible:outline-blue-700" ref={heading} tabIndex={-1}>
        Product Commerce
      </h4>
      {phase === "loading" && <p role="status">Loading Product Commerce configuration…</p>}
      {phase === "saving" && <p role="status">Saving Product Commerce configuration…</p>}
      {phase === "error" && (
        <button
          className={secondaryButton}
          onClick={(event) => {
            returnFocus.current = event.currentTarget;
            run((signal) => refresh(signal));
          }}
          type="button"
        >
          Refresh configuration
        </button>
      )}
      {capability && (
        <>
          <div className="space-y-3">
            {retryIntent && (
              <button className={secondaryButton} onClick={(event) => select(event.currentTarget, retryIntent.action, retryIntent)} type="button">
                Retry operation
              </button>
            )}
            {capability.actions.length === 0 && <p className="text-sm">No actions are available for this configuration.</p>}
            {capability.actions.map((action) => (
              <div className="flex flex-col items-start gap-2 sm:flex-row sm:items-baseline sm:gap-4" key={action.transition}>
                <button
                  className={action.label === "Disable" ? destructiveButton : action.transition === "disable" ? secondaryButton : primaryButton}
                  disabled={phase !== "ready" || action.blockers.length > 0}
                  onClick={(event) => select(event.currentTarget, action)}
                  type="button"
                >
                  {action.label}{action.blockers.length > 0 && " — unavailable"}
                </button>
                <div className="space-y-1 text-sm">
                  <p>{action.consequence}</p>
                  {action.blockers.map((blocker) => <p key={blocker.code}>{blocker.detail}</p>)}
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      {message && <Feedback key={message.text} tone={message.tone} dismissible>{message.text}</Feedback>}
      {capability && <>
          <dl className="space-y-2 text-sm">
            {[
              ["Configuration", capability.state.configured ? "Configured" : "Not configured"],
              ["Capability", capability.state.is_enabled ? "Enabled" : "Disabled"],
              ["Public presentation", capability.state.is_publicly_shown ? "Shown" : "Hidden"],
            ].map(([label, value]) => (
              <div className="grid gap-0.5 sm:grid-cols-[12rem_1fr] sm:gap-3" key={label}>
                <dt className="font-medium">{label}</dt><dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="text-sm">{capability.is_configured_storefront
            ? "This organization is the configured public storefront." : storefrontBlocker}</p>
          {capability.is_configured_storefront && <p className="text-sm">{publicPresentationNotice}</p>}
      </>}
      {phase === "confirm" && (
        <DisableProductCommerceDialog
          isConfiguredStorefront={capability?.is_configured_storefront === true}
          organization={organization.name}
          onCancel={cancel}
          onConfirm={proceed}
        />
      )}
      {phase === "password" && dialogIntent && (
        <CapabilityPasswordDialog
          action={dialogIntent.action}
          cooldown={cooldown}
          error={passwordError}
          onCancel={cancel}
          onSubmit={confirmPassword}
          organization={organization.name}
          pending={passwordPending}
        />
      )}
    </div>
  );
}
