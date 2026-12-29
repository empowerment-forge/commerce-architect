import type { OperatorAccessContext } from "../types/operator";
import { apiRequest } from "./client";
import type { AuthenticatedRequester } from "./client";

type Invitation = { invitation: string; token: string };

export function signInToManagement(username: string, password: string) {
  return apiRequest<{ access: string }>("/api/operator/sign-in/", {
    method: "POST",
    body: { username, password },
    credentials: "include",
  });
}

export function getOperatorAccessContext(request: AuthenticatedRequester, signal: AbortSignal) {
  return request<OperatorAccessContext>("/api/operator/access-context/", {
    signal,
    preserveSessionOnRefreshError: true,
  });
}

export function acceptFirstOwnerInvitation(
  request: AuthenticatedRequester,
  invitation: Invitation,
) {
  return request<void>("/api/operator/first-owner-invitations/accept/", {
    method: "POST",
    body: { ...invitation, confirmed: true },
  });
}


export function previewFirstOwnerInvitation(invitation: Invitation, signal: AbortSignal) {
  return apiRequest<{ organization_name: string; email: string }>("/api/operator/first-owner-invitations/preview/", {
    method: "POST", body: invitation, signal,
  });
}

export function registerFirstOwner(
  invitation: Invitation, username: string, password: string, passwordConfirmation: string,
) {
  return apiRequest<{ access: string }>("/api/operator/first-owner-invitations/register/", {
    method: "POST",
    body: { ...invitation, confirmed: true, username, password, password_confirmation: passwordConfirmation },
    credentials: "include",
  });
}

export async function reauthenticateCapability(
  request: AuthenticatedRequester, organizationId: number, password: string, signal: AbortSignal,
  purpose: "product_commerce.configuration" | "ciam.configuration",
) {
  const result = await request<unknown>("/api/auth/reauthenticate/", {
    method: "POST", signal, acceptJson: true,
    body: { organization_id: organizationId, purpose, password },
  });
  if (!result || typeof result !== "object" || !("proof" in result) || !("expires_in" in result) ||
    typeof result.proof !== "string" || !result.proof || typeof result.expires_in !== "number" || !Number.isFinite(result.expires_in) || result.expires_in <= 0) {
    throw new Error("Unexpected reauthentication response");
  }
  return { proof: result.proof, expiresIn: result.expires_in };
}
