import type { OperatorAccessContext } from "../types/operator";
import type { AuthenticatedRequester } from "./client";

export function getOperatorAccessContext(request: AuthenticatedRequester, signal: AbortSignal) {
  return request<OperatorAccessContext>("/api/operator/access-context/", {
    signal,
    preserveSessionOnRefreshError: true,
  });
}
