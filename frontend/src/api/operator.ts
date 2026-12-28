import type { OperatorAccessContext } from "../types/operator";
import { apiRequest } from "./client";
import type { AuthenticatedRequester } from "./client";

type Invitation = { invitation: string; token: string };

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
