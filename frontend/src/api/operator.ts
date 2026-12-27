import type { OperatorAccessContext } from "../types/operator";
import type { AuthenticatedRequester } from "./client";

export function getOperatorAccessContext(request: AuthenticatedRequester, signal: AbortSignal) {
  return request<OperatorAccessContext>("/api/operator/access-context/", {
    signal,
    preserveSessionOnRefreshError: true,
  });
}

export function acceptFirstOwnerInvitation(
  request: AuthenticatedRequester,
  invitation: { invitation: string; token: string },
) {
  return request<void>("/api/operator/first-owner-invitations/accept/", {
    method: "POST",
    body: { ...invitation, confirmed: true },
  });
}
