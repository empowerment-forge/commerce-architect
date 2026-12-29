import type { AuthenticatedRequester } from "./client";

type Transition = "enable" | "disable";

export type CIAMAction = {
  transition: Transition;
  label: string;
  consequence: string;
};

function isAction(value: unknown): value is CIAMAction {
  return Boolean(value && typeof value === "object" && "transition" in value &&
    (value.transition === "enable" || value.transition === "disable") &&
    "label" in value && typeof value.label === "string" &&
    "consequence" in value && typeof value.consequence === "string");
}

function capabilityPath(organizationId: number) {
  return `/api/operator/organizations/${organizationId}/capabilities/ciam/`;
}

export async function getCIAM(request: AuthenticatedRequester, organizationId: number, signal: AbortSignal) {
  const result = await request<{
    organization_id: number;
    key: string;
    state: { is_enabled: boolean; configured: boolean };
    actions: unknown[];
  }>(capabilityPath(organizationId), { acceptJson: true, signal });
  if (result?.organization_id !== organizationId || result.key !== "ciam" ||
    typeof result.state?.is_enabled !== "boolean" || typeof result.state.configured !== "boolean" ||
    !Array.isArray(result.actions) || result.actions.length > 1 || !result.actions.every(isAction)) {
    throw new Error("Unexpected CIAM response");
  }
  return { enabled: result.state.is_enabled, action: result.actions[0] ?? null };
}

export async function applyCIAMTransition(
  request: AuthenticatedRequester, organizationId: number, transition: Transition, proof: string, signal: AbortSignal,
) {
  const operationId = crypto.randomUUID();
  const result = await request<{
    organization_id: number;
    capability: string;
    transition: Transition;
    operation_id: string;
    resulting_state: { configured: boolean; is_enabled: boolean };
  }>(capabilityPath(organizationId) + "transitions/", {
    method: "POST", body: { transition, operation_id: operationId }, recentAuthentication: proof, signal, acceptJson: true,
  });
  if (result?.organization_id !== organizationId || result.capability !== "ciam" ||
    result.transition !== transition || result.operation_id !== operationId ||
    result.resulting_state?.configured !== true || result.resulting_state?.is_enabled !== (transition === "enable")) {
    throw new Error("Unexpected CIAM transition response");
  }
}
