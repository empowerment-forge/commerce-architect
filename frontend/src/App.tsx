import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import {
  changePassword,
  changeEmail,
  getCurrentUser,
  loginAccount,
  logoutAccount,
  refreshAccessToken,
  registerAccount,
  resendVerificationAuthenticated,
  updatePersonalInformation,
} from "./api/auth";
import type { AuthUser } from "./api/auth";
import { getOperatorAccessContext, signInToManagement } from "./api/operator";
import { getInstallationDescription } from "./api/storefront";
import { ApiError, createAuthenticatedRequester, SessionExpiredError, SESSION_EXPIRED_MESSAGE } from "./api/client";
import type { AuthenticatedRequester } from "./api/client";
import { KnownEmailResend } from "./components/KnownEmailResend";
import { PasswordInput } from "./components/PasswordInput";
import { PasswordRecoveryRequestForm } from "./components/PasswordRecoveryRequestForm";
import { ResendVerificationForm } from "./components/ResendVerificationForm";
import { FirstOwnerAcceptancePage } from "./pages/FirstOwnerAcceptancePage";
import { OperatorWorkspace } from "./pages/OperatorWorkspace";
import { PublicStorefront } from "./pages/PublicStorefront";
import { PasswordResetPage } from "./pages/PasswordResetPage";
import { VerificationPage } from "./pages/VerificationPage";

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof SessionExpiredError) return SESSION_EXPIRED_MESSAGE;
  if (!(error instanceof ApiError)) return fallback;
  if (error.body.code === "email_not_verified") {
    return "Verify your current email address before signing in.";
  }
  if (error.body.detail) return error.body.detail;
  const fieldError = Object.values(error.body).find(Array.isArray);
  return Array.isArray(fieldError) && typeof fieldError[0] === "string"
    ? fieldError[0]
    : fallback;
}

type AuthPanelProps = {
  onClose?: () => void;
  operator?: boolean;
  signInOnly?: boolean;
  onLogin: (access: string) => Promise<void>;
};

type RegistrationField = "username" | "first_name" | "last_name" | "phone" | "email" | "password";
type RegistrationFieldErrors = Partial<Record<RegistrationField, string[]>>;

const registrationFields: RegistrationField[] = ["username", "first_name", "last_name", "phone", "email", "password"];

function registrationErrors(error: ApiError): RegistrationFieldErrors {
  return Object.fromEntries(
    registrationFields.flatMap((field) => {
      const value = error.body[field];
      const messages = Array.isArray(value)
        ? value.filter((item): item is string => typeof item === "string")
        : [];
      return messages.length ? [[field, messages]] : [];
    }),
  );
}

function registrationGlobalError(error: ApiError): string {
  if (typeof error.body.detail === "string") return error.body.detail;
  const nonFieldErrors = error.body.non_field_errors;
  if (Array.isArray(nonFieldErrors)) {
    const messages = nonFieldErrors.filter((item): item is string => typeof item === "string");
    if (messages.length) return messages.join(" ");
  }
  return "Registration failed. Please try again.";
}

function FieldErrors({ field, errors }: { field: RegistrationField; errors?: string[] }) {
  if (!errors?.length) return null;
  return (
    <ul className="mt-1 list-disc pl-5 text-sm font-normal text-red-700" id={`${field}-errors`} role="alert">
      {errors.map((message, index) => <li key={`${field}-${index}`}>{message}</li>)}
    </ul>
  );
}

function AuthPanel({ onClose, onLogin, operator = false, signInOnly = false }: AuthPanelProps) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<RegistrationFieldErrors>({});
  const [registrationEmail, setRegistrationEmail] = useState<string | null>(null);
  const [recoveryOpen, setRecoveryOpen] = useState(false);
  const [passwordRecoveryOpen, setPasswordRecoveryOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError(null);
    setMessage(null);
    setFieldErrors({});
    setRegistrationEmail(null);
    const data = new FormData(form);
    try {
      if (mode === "register") {
        const result = await registerAccount(
          String(data.get("username")),
          String(data.get("first_name")),
          String(data.get("last_name")),
          String(data.get("phone")),
          String(data.get("email")),
          String(data.get("password")),
        );
        setError(null);
        setFieldErrors({});
        setMessage(result.detail);
        setRegistrationEmail(result.email);
        setRecoveryOpen(false);
        form.reset();
      } else {
        const signIn = operator ? signInToManagement : loginAccount;
        const result = await signIn(
          String(data.get("username")),
          String(data.get("password")),
        );
        await onLogin(result.access);
      }
    } catch (requestError) {
      setMessage(null);
      if (mode === "register" && requestError instanceof ApiError) {
        const nextFieldErrors = registrationErrors(requestError);
        setFieldErrors(nextFieldErrors);
        const hasFieldErrors = Object.keys(nextFieldErrors).length > 0;
        setError(hasFieldErrors ? null : registrationGlobalError(requestError));
      } else {
        if (
          mode === "login"
          && requestError instanceof ApiError
          && requestError.body.code === "email_not_verified"
        ) {
          setRecoveryOpen(true);
        }
        setError(errorMessage(requestError, `${mode === "login" ? "Sign in" : "Registration"} failed. Please try again.`));
      }
    } finally {
      setBusy(false);
    }
  }

  if (passwordRecoveryOpen) {
    return <PasswordRecoveryRequestForm onCancel={() => setPasswordRecoveryOpen(false)} />;
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      {onClose && <div className="flex justify-end">
        <button className="text-sm font-medium text-slate-600 underline" onClick={onClose} type="button">Close</button>
      </div>}
      {!operator && !signInOnly && <div className="flex gap-2" aria-label="Authentication mode">
        {(["login", "register"] as const).map((item) => (
          <button
            aria-label={item === "login" ? "Show sign in form" : "Show register form"}
            aria-pressed={mode === item}
            className={`rounded-md px-4 py-2 text-sm font-medium ${mode === item ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
            key={item}
            onClick={() => { setMode(item); setError(null); setMessage(null); setFieldErrors({}); setRegistrationEmail(null); setRecoveryOpen(false); }}
            type="button"
          >
            {item === "login" ? "Sign in" : "Register"}
          </button>
        ))}
      </div>}
      <h2 className="mt-5 text-xl font-semibold">{operator ? "Operator sign-in" : mode === "login" ? "Welcome back" : "Create account"}</h2>
      <form className="mt-4 space-y-4" onSubmit={submit}>
        <div>
          <label className="block text-sm font-medium" htmlFor="auth-username">{mode === "login" ? "Username or Email" : "Username"}</label>
          <input aria-describedby={fieldErrors.username ? "username-errors" : undefined} aria-invalid={Boolean(fieldErrors.username)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" id="auth-username" name="username" required autoComplete="username" />
          {mode === "register" && <FieldErrors errors={fieldErrors.username} field="username" />}
        </div>
        {mode === "register" && (
          <>
            <div>
              <label className="block text-sm font-medium" htmlFor="auth-first-name">First name *</label>
              <input aria-describedby={fieldErrors.first_name ? "first_name-errors" : undefined} aria-invalid={Boolean(fieldErrors.first_name)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" id="auth-first-name" name="first_name" required />
              <FieldErrors errors={fieldErrors.first_name} field="first_name" />
            </div>
            <div>
              <label className="block text-sm font-medium" htmlFor="auth-last-name">Last name *</label>
              <input aria-describedby={fieldErrors.last_name ? "last_name-errors" : undefined} aria-invalid={Boolean(fieldErrors.last_name)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" id="auth-last-name" name="last_name" required />
              <FieldErrors errors={fieldErrors.last_name} field="last_name" />
            </div>
            <div>
              <label className="block text-sm font-medium" htmlFor="auth-phone">Phone <span className="font-normal text-slate-500">(optional)</span></label>
              <input aria-describedby={fieldErrors.phone ? "phone-errors" : undefined} aria-invalid={Boolean(fieldErrors.phone)} autoComplete="tel" className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" id="auth-phone" inputMode="tel" name="phone" />
              <FieldErrors errors={fieldErrors.phone} field="phone" />
            </div>
            <div>
              <label className="block text-sm font-medium" htmlFor="auth-email">Email</label>
              <input aria-describedby={fieldErrors.email ? "email-errors" : undefined} aria-invalid={Boolean(fieldErrors.email)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" id="auth-email" name="email" required type="email" />
              <FieldErrors errors={fieldErrors.email} field="email" />
            </div>
          </>
        )}
        <div>
          <label className="mb-1 block text-sm font-medium" htmlFor="auth-password">Password</label>
          <PasswordInput aria-describedby={fieldErrors.password ? "password-errors" : undefined} aria-invalid={Boolean(fieldErrors.password)} id="auth-password" name="password" required autoComplete={mode === "login" ? "current-password" : "new-password"} visibilityLabel="Hold to show password" />
          {mode === "register" && <FieldErrors errors={fieldErrors.password} field="password" />}
        </div>
        <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={busy} type="submit">
          {busy ? "Working…" : mode === "login" ? "Sign in" : "Register"}
        </button>
      </form>
      {message && <p className="mt-4 text-sm text-emerald-700" role="status">{message}</p>}
      {error && <p className="mt-4 text-sm text-red-700" role="alert">{error}</p>}
      {registrationEmail ? (
        <KnownEmailResend email={registrationEmail} />
      ) : recoveryOpen ? (
        <ResendVerificationForm onCancel={() => setRecoveryOpen(false)} />
      ) : mode === "login" ? (
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            className="text-sm font-medium text-blue-700 underline"
            onClick={() => {
              setError(null);
              setMessage(null);
              setPasswordRecoveryOpen(true);
            }}
            type="button"
          >
            Forgot password?
          </button>
          <span className="flex items-center gap-4">
            <span aria-hidden="true" className="h-4 border-l border-slate-300" />
            <button
              className="text-sm font-medium text-blue-700 underline"
              onClick={() => {
                setError(null);
                setMessage(null);
                setRecoveryOpen(true);
              }}
              type="button"
            >
              Need another verification email?
            </button>
          </span>
        </div>
      ) : (
        <ResendVerificationForm
          collapsed
          triggerLabel="Need another verification email?"
        />
      )}
    </section>
  );
}

type AccountPanelProps = {
  request: AuthenticatedRequester;
  user: AuthUser;
  onUserChange: (user: AuthUser) => void;
  onPasswordChanged: (message: string) => void;
  onLogout?: () => void;
  showManagementLink?: boolean;
  onClose: () => void;
};

function AccountPanel({ request, user, onUserChange, onPasswordChanged, onLogout, showManagementLink, onClose }: AccountPanelProps) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [profileMessage, setProfileMessage] = useState<string | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [emailMessage, setEmailMessage] = useState<string | null>(null);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [profileBusy, setProfileBusy] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [resendBusy, setResendBusy] = useState(false);
  const [resendMessage, setResendMessage] = useState<string | null>(null);
  const [resendError, setResendError] = useState<string | null>(null);

  function clearFeedback() {
    setProfileMessage(null);
    setProfileError(null);
    setEmailMessage(null);
    setEmailError(null);
    setPasswordError(null);
    setResendMessage(null);
    setResendError(null);
  }

  async function resendCurrentEmail() {
    setResendBusy(true);
    setResendMessage(null);
    setResendError(null);
    try {
      const result = await resendVerificationAuthenticated(request);
      setResendError(null);
      setResendMessage(result.detail);
    } catch (requestError) {
      setResendMessage(null);
      setResendError(errorMessage(requestError, "Unable to resend verification email. Please try again."));
    } finally {
      setResendBusy(false);
    }
  }

  function closeSettings() {
    clearFeedback();
    setSettingsOpen(false);
  }

  async function submitProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProfileBusy(true);
    setProfileMessage(null);
    setProfileError(null);
    const data = new FormData(event.currentTarget);
    try {
      const result = await updatePersonalInformation(
        request,
        String(data.get("first_name")),
        String(data.get("last_name")),
        String(data.get("phone")),
      );
      onUserChange({
        ...user,
        first_name: result.first_name,
        last_name: result.last_name,
        phone: result.phone,
      });
      setProfileMessage("Personal information updated.");
    } catch (requestError) {
      setProfileError(errorMessage(requestError, "Unable to update personal information. Please try again."));
    } finally {
      setProfileBusy(false);
    }
  }

  async function submitEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setEmailBusy(true);
    setEmailMessage(null);
    setEmailError(null);
    const email = String(new FormData(form).get("email"));
    try {
      const result = await changeEmail(request, email);
      onUserChange({ ...user, email: result.email, email_verified: false, email_verified_at: null });
      setEmailError(null);
      setEmailMessage(result.detail);
      form.reset();
    } catch (requestError) {
      setEmailMessage(null);
      if (
        requestError instanceof ApiError
        && requestError.body.code === "verification_delivery_failed"
        && typeof requestError.body.email === "string"
      ) {
        onUserChange({
          ...user,
          email: requestError.body.email,
          email_verified: false,
          email_verified_at: null,
        });
      }
      setEmailError(errorMessage(requestError, "Unable to change email. Please try again."));
    } finally {
      setEmailBusy(false);
    }
  }

  async function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setPasswordBusy(true);
    setPasswordError(null);
    const data = new FormData(form);
    try {
      const result = await changePassword(
        request,
        String(data.get("current_password")),
        String(data.get("new_password")),
        String(data.get("new_password_confirmation")),
      );
      form.reset();
      onPasswordChanged(result.detail);
    } catch (requestError) {
      setPasswordError(errorMessage(requestError, "Unable to change password. Please try again."));
    } finally {
      setPasswordBusy(false);
    }
  }

  if (settingsOpen) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold">Update account</h2>
          </div>
          <div aria-label="Update account actions" className="flex flex-wrap gap-3" role="group">
            <button className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium disabled:opacity-60" disabled={profileBusy || emailBusy || passwordBusy} onClick={closeSettings} type="button">Back to account</button>
          </div>
        </div>
        <form className="mt-6 space-y-4" onSubmit={submitProfile}>
          <h3 className="text-lg font-semibold">Personal information</h3>
          <label className="block min-w-0 text-sm font-medium">First name
            <input className="mt-1 w-full min-w-0 rounded-md border border-slate-300 px-3 py-2" defaultValue={user.first_name} name="first_name" required />
          </label>
          <label className="block min-w-0 text-sm font-medium">Last name
            <input className="mt-1 w-full min-w-0 rounded-md border border-slate-300 px-3 py-2" defaultValue={user.last_name} name="last_name" required />
          </label>
          <label className="block min-w-0 text-sm font-medium">Phone <span className="font-normal text-slate-500">(required for SMS messages)</span>
            <input autoComplete="tel" className="mt-1 w-full min-w-0 rounded-md border border-slate-300 px-3 py-2" defaultValue={user.phone} inputMode="tel" name="phone" />
          </label>
          <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={profileBusy} type="submit">{profileBusy ? "Updating…" : "Update information"}</button>
          {profileMessage && <p className="text-sm text-emerald-700" role="status">{profileMessage}</p>}
          {profileError && <p className="text-sm text-red-700" role="alert">{profileError}</p>}
        </form>
        <form className="mt-6 space-y-4 border-t border-slate-200 pt-6" onSubmit={submitEmail}>
          <h3 className="text-lg font-semibold">Email</h3>
          <p><span className="font-medium">Current email:</span> {user.email}</p>
          <label className="block min-w-0 text-sm font-medium">New email
            <input className="mt-1 w-full min-w-0 rounded-md border border-slate-300 px-3 py-2" name="email" required type="email" />
          </label>
          <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={emailBusy} type="submit">{emailBusy ? "Changing…" : "Send verification to new email"}</button>
          {emailMessage && <p className="text-sm text-emerald-700" role="status">{emailMessage}</p>}
          {emailError && <p className="text-sm text-red-700" role="alert">{emailError}</p>}
        </form>
        <form className="mt-6 space-y-4 border-t border-slate-200 pt-6" onSubmit={submitPassword}>
          <h3 className="text-lg font-semibold">Password</h3>
          <div>
            <label className="mb-1 block text-sm font-medium" htmlFor="account-current-password">Current password</label>
            <PasswordInput autoComplete="current-password" id="account-current-password" name="current_password" required visibilityLabel="Hold to show current password" />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium" htmlFor="account-new-password">New password</label>
            <PasswordInput autoComplete="new-password" id="account-new-password" name="new_password" required visibilityLabel="Hold to show new password" />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium" htmlFor="account-confirm-password">Confirm new password</label>
            <PasswordInput autoComplete="new-password" id="account-confirm-password" name="new_password_confirmation" required visibilityLabel="Hold to show new password confirmation" />
          </div>
          <button className="rounded-md bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-60" disabled={passwordBusy} type="submit">{passwordBusy ? "Changing…" : "Change password"}</button>
          {passwordError && <p className="text-sm text-red-700" role="alert">{passwordError}</p>}
        </form>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">Account</h2>
          <p className="mt-2"><span className="font-medium">Username:</span> {user.username}</p>
          <p><span className="font-medium">Name:</span> {[user.first_name, user.last_name].filter(Boolean).join(" ") || "Not set"}</p>
          <p><span className="font-medium">Phone:</span> {user.phone || "Not set"}</p>
          <p><span className="font-medium">Email:</span> {user.email}</p>
          <p>
            <span className="font-medium">Account status:</span>{" "}
            {user.email_verified ? "Verified" : "Not Verified"}
            {!user.email_verified && (
              <button className="ml-3 text-sm font-medium text-blue-700 underline disabled:opacity-60" disabled={resendBusy} onClick={resendCurrentEmail} type="button">
                {resendBusy ? "Sending…" : "Resend verification email"}
              </button>
            )}
          </p>
          {resendMessage && <p className="mt-2 text-sm text-emerald-700" role="status">{resendMessage}</p>}
          {resendError && <p className="mt-2 text-sm text-red-700" role="alert">{resendError}</p>}
        </div>
        <div aria-label="Account actions" className="flex flex-wrap gap-3" role="group">
          <button className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium" onClick={() => { clearFeedback(); setSettingsOpen(true); }} type="button">Update account</button>
          {showManagementLink && (
            <ManageBusinessLink key={`${user.id}:${user.email}:${user.email_verified}`} request={request} />
          )}
          {onLogout && (
            <button className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium" onClick={onLogout} type="button">Sign out</button>
          )}
          <button className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium" onClick={() => { clearFeedback(); onClose(); }} type="button">Close</button>
        </div>
      </div>
    </section>
  );
}

function ManageBusinessLink({ request }: { request: AuthenticatedRequester }) {
  const [eligible, setEligible] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getOperatorAccessContext(request, controller.signal)
      .then(({ organizations }) => {
        if (!controller.signal.aborted) setEligible(Array.isArray(organizations) && organizations.length > 0);
      })
      .catch(() => {
        // The account panel remains usable when management eligibility is unavailable.
      });
    return () => controller.abort();
  }, [request]);

  return eligible ? (
    <a className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium" href="/manage">
      Manage business
    </a>
  ) : null;
}

function ManagementReadiness({ children, renderPage }: {
  children: ReactNode;
  renderPage: (content: ReactNode) => ReactNode;
}) {
  const [readiness, setReadiness] = useState<"loading" | "uninitialized" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getInstallationDescription(controller.signal)
      .then((description) => {
        if (!controller.signal.aborted) {
          setReadiness(description.setupPending && description.uninitialized ? "uninitialized" : "ready");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setReadiness("error");
      });
    return () => controller.abort();
  }, [attempt]);

  if (readiness === "ready") return children;
  if (readiness === "loading") return renderPage(<p role="status">Checking installation readiness…</p>);
  if (readiness === "uninitialized") return renderPage(<p>This site is currently being prepared.</p>);
  return renderPage(
    <div className="space-y-3">
      <p role="alert">Management is temporarily unavailable. Try again.</p>
      <button
        className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium"
        onClick={() => {
          setReadiness("loading");
          setAttempt((value) => value + 1);
        }}
        type="button"
      >
        Try again
      </button>
    </div>,
  );
}

function App() {
  const [publicEntry, setPublicEntry] = useState(0);
  useLayoutEffect(() => {
    const enter = () => setPublicEntry((entry) => entry + 1);
    const restore = (event: PageTransitionEvent) => {
      if (event.persisted) enter();
    };
    window.addEventListener("popstate", enter);
    window.addEventListener("pageshow", restore);
    return () => {
      window.removeEventListener("popstate", enter);
      window.removeEventListener("pageshow", restore);
    };
  }, []);

  const management = ["/manage", "/manage/"].includes(window.location.pathname);
  const ownershipAcceptance = window.location.pathname === "/accept-organization-ownership";
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [visiblePanel, setVisiblePanel] = useState<"auth" | "account" | null>(
    window.location.pathname === "/login" ? "auth" : null,
  );
  const authTrigger = useRef<HTMLButtonElement>(null);
  const [sessionMessage, setSessionMessage] = useState<string | null>(null);
  const [sessionMessageSuccess, setSessionMessageSuccess] = useState(false);
  const accessTokenRef = useRef<string | null>(null);
  const sessionController = useRef<AbortController | null>(null);
  const refreshStarted = useRef(false);
  const refreshRequest = useRef<ReturnType<typeof refreshAccessToken> | null>(null);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [restoreFailed, setRestoreFailed] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [managementDenied, setManagementDenied] = useState(false);

  const markManagementDenied = useCallback(() => {
    if (!accessTokenRef.current) return;
    setVisiblePanel(null);
    setManagementDenied(true);
  }, []);

  const storeAccessToken = useCallback((access: string | null) => {
    accessTokenRef.current = access;
    setAccessToken(access);
  }, []);

  const clearSession = useCallback(() => {
    sessionController.current?.abort();
    sessionController.current = null;
    storeAccessToken(null);
    setUser(null);
  }, [storeAccessToken]);

  // The getter closes over the ref but reads it only when a request executes.
  // eslint-disable-next-line react-hooks/refs
  const [authenticatedRequest] = useState<AuthenticatedRequester>(() =>
    createAuthenticatedRequester({
      getAccessToken: () => accessTokenRef.current,
      preserveSessionOnRefreshError: management || ownershipAcceptance,
      getSessionSignal: () => {
        sessionController.current ??= new AbortController();
        return sessionController.current.signal;
      },
      refreshAccessToken: () => {
        const pending = refreshAccessToken().finally(() => {
          refreshRequest.current = null;
        });
        refreshRequest.current = pending;
        return pending;
      },
      onAccessToken: (access) => {
        if (accessTokenRef.current) storeAccessToken(access);
      },
      onSessionExpired: () => {
        clearSession();
        setVisiblePanel("auth");
        setSessionMessage(SESSION_EXPIRED_MESSAGE);
        setSessionMessageSuccess(false);
      },
    }),
  );

  useEffect(() => {
    if (refreshStarted.current) return;
    refreshStarted.current = true;
    refreshAccessToken()
      .then(async ({ access }) => {
        storeAccessToken(access);
        const currentUser = await getCurrentUser(authenticatedRequest);
        setUser(currentUser);
      })
      .catch((error: unknown) => {
        clearSession();
        if (management && !(error instanceof SessionExpiredError)
          && !(error instanceof ApiError && error.status === 401)) {
          setRestoreFailed(true);
        }
      })
      .finally(() => setRestoring(false));
  }, [authenticatedRequest, clearSession, management, restoreAttempt, storeAccessToken]);

  if (window.location.pathname === "/verify-email") return <VerificationPage />;
  if (window.location.pathname === "/reset-password") {
    return (
      <PasswordResetPage
        onReset={() => {
          storeAccessToken(null);
          setUser(null);
          setVisiblePanel("auth");
          setSessionMessage(null);
          setSessionMessageSuccess(false);
        }}
      />
    );
  }

  async function logout() {
    setSigningOut(true);
    clearSession();
    // Let a rotating refresh finish before deleting and blacklisting its cookie.
    await refreshRequest.current?.catch(() => undefined);
    try {
      await logoutAccount();
      setManagementDenied(false);
      setSessionMessage(null);
    } catch {
      setSessionMessage(managementDenied ? "Sign-out could not be completed. Try again." : null);
    } finally {
      clearSession();
      setVisiblePanel(null);
      setSessionMessageSuccess(false);
      setSigningOut(false);
    }
  }

  async function completeLogin(access: string) {
    storeAccessToken(access);
    try {
      setUser(await getCurrentUser(authenticatedRequest));
    } catch (error) {
      if (management || ownershipAcceptance) clearSession();
      throw error;
    }
    setSessionMessage(null);
    setSessionMessageSuccess(false);
    setVisiblePanel(null);
  }

  function finishPasswordChange(message: string) {
    clearSession();
    setVisiblePanel("auth");
    setSessionMessage(message);
    setSessionMessageSuccess(true);
  }

  function toggleAccountPanel() {
    setVisiblePanel((panel) => panel === "account" ? null : "account");
  }

  function closeAuthPanel() {
    setVisiblePanel(null);
    setSessionMessage(null);
    authTrigger.current?.focus();
  }

  function renderManagementPage(content: ReactNode, authorized = false) {
    return (
      <>
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-5 sm:px-6">
            <h1 className="text-2xl font-bold">Commerce Architect Management</h1>
            <div className="flex flex-wrap items-center gap-4">
              <a className="text-sm font-semibold text-blue-700 underline" href="/">View site</a>
              {authorized && user && accessToken && (
                <>
                  <span className="break-all text-sm">Signed in as {user.username}</span>
                  <button
                    aria-expanded={visiblePanel === "account"}
                    className="text-sm font-semibold text-blue-700 underline"
                    onClick={toggleAccountPanel}
                    type="button"
                  >
                    Account
                  </button>
                  <button className="text-sm font-semibold text-blue-700 underline" onClick={logout} type="button">
                    Sign out
                  </button>
                </>
              )}
            </div>
          </div>
        </header>
        <main className="mx-auto max-w-6xl space-y-5 px-4 py-8 sm:px-6">
          {sessionMessage && <p role={sessionMessageSuccess ? "status" : "alert"}>{sessionMessage}</p>}
          {authorized && user && visiblePanel === "account" && (
            <AccountPanel
              request={authenticatedRequest}
              onClose={() => setVisiblePanel(null)}
              onPasswordChanged={finishPasswordChange}
              onUserChange={setUser}
              user={user}
            />
          )}
          {content}
        </main>
      </>
    );
  }

  if (ownershipAcceptance) {
    return (
      <FirstOwnerAcceptancePage
        authPanel={
          <>
            {sessionMessage && <p role="alert">{sessionMessage}</p>}
            <AuthPanel onLogin={completeLogin} signInOnly />
          </>
        }
        onRegistered={completeLogin}
        onAccepted={() => {
          window.history.replaceState(null, "", "/manage");
          setPublicEntry((entry) => entry + 1);
        }}
        onSignOut={logout}
        request={authenticatedRequest}
        restoring={restoring || signingOut}
        user={user}
      />
    );
  }

  function managementContent() {
    if (restoring || signingOut) {
      return renderManagementPage(<p role="status">{restoring ? "Restoring your session…" : "Signing out…"}</p>);
    }
    if (managementDenied) {
      return renderManagementPage(
        <div className="space-y-3">
          <p role="alert">You do not have access to the management workspace.</p>
          <p>Sign out to use a different account.</p>
          <button
            className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium"
            onClick={logout}
            type="button"
          >
            Sign out
          </button>
        </div>,
      );
    }
    if (restoreFailed) {
      return renderManagementPage(
        <div className="space-y-3">
          <p role="alert">Your session could not be restored. Try again.</p>
          <button
            className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium"
            onClick={() => {
              refreshStarted.current = false;
              setRestoreFailed(false);
              setRestoring(true);
              setRestoreAttempt((attempt) => attempt + 1);
            }}
            type="button"
          >
            Try again
          </button>
        </div>,
      );
    }
    if (user && accessToken) {
      return (
        <OperatorWorkspace
          key={`${user.id}:${user.email}:${user.email_verified}`}
          request={authenticatedRequest}
          onAccessDenied={markManagementDenied}
          onSignInAgain={() => {
            clearSession();
            setVisiblePanel("auth");
            setSessionMessage("Sign in again before reauthenticating.");
            setSessionMessageSuccess(false);
          }}
          renderPage={renderManagementPage}
        />
      );
    }
    return renderManagementPage(<AuthPanel onLogin={completeLogin} operator />);
  }

  if (management) {
    return <ManagementReadiness renderPage={renderManagementPage}>{managementContent()}</ManagementReadiness>;
  }

  const publicPanelVisible = !restoring && !signingOut && visiblePanel !== null;
  const authPanelOpen = publicPanelVisible && visiblePanel === "auth" && !user && !accessToken;

  const renderPublicShell = (showControls: boolean, customerIdentityEnabled: boolean) => (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-start justify-between gap-4 px-4 py-5 sm:px-6">
          <div>
            <h1 className="text-2xl font-bold">Commerce Architect</h1>
            {showControls && <p className="mt-1 text-sm text-slate-600">Authentication and catalog development surface</p>}
          </div>
          {showControls && customerIdentityEnabled && !restoring && !signingOut && (
            user && accessToken ? (
              <button
                aria-expanded={visiblePanel === "account"}
                className="text-sm font-semibold text-blue-700 underline"
                onClick={toggleAccountPanel}
                type="button"
              >
                {user.username}
              </button>
            ) : (
              <button
                aria-controls="public-auth-panel"
                aria-expanded={authPanelOpen}
                className="text-sm font-semibold text-blue-700 underline"
                onClick={() => {
                  if (authPanelOpen) closeAuthPanel();
                  else {
                    setVisiblePanel("auth");
                    authTrigger.current?.focus();
                  }
                }}
                ref={authTrigger}
                type="button"
              >
                Sign in | Register
              </button>
            )
          )}
        </div>
      </header>
      {showControls && customerIdentityEnabled && <main className="mx-auto max-w-6xl px-4 pt-8 sm:px-6" hidden={!publicPanelVisible}>
        {publicPanelVisible && sessionMessage && (
          <p
            className={`mb-4 text-sm ${sessionMessageSuccess ? "text-emerald-700" : "text-red-700"}`}
            role={sessionMessageSuccess ? "status" : "alert"}
          >
            {sessionMessage}
          </p>
        )}
        {publicPanelVisible && visiblePanel === "account" && user && accessToken && (
          <AccountPanel
            request={authenticatedRequest}
            onClose={() => setVisiblePanel(null)}
            onLogout={logout}
            onPasswordChanged={finishPasswordChange}
            onUserChange={setUser}
            showManagementLink
            user={user}
          />
        )}
        <div hidden={!authPanelOpen} id="public-auth-panel">
          {authPanelOpen && <AuthPanel onClose={closeAuthPanel} onLogin={completeLogin} />}
        </div>
      </main>}
    </>
  );

  return <PublicStorefront key={publicEntry} renderShell={renderPublicShell} />;
}

export default App;
