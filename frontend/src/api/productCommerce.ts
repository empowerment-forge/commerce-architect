import type { AuthenticatedRequester } from "./client";

export type Transition = "enable" | "show" | "hide" | "disable";

export type CommerceState = {
  configured: boolean;
  is_enabled: boolean;
  is_publicly_shown: boolean;
};

export type CommerceAction = {
  transition: Transition;
  label: string;
  consequence: string;
  blockers: { code: "storefront_not_configured"; detail: string }[];
};

export type CommerceCapability = {
  key: "product_commerce";
  name: "Product Commerce";
  installed: true;
  state: CommerceState;
  is_configured_storefront: boolean;
  actions: CommerceAction[];
};

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object";
}

function isState(value: unknown): value is CommerceState {
  return isObject(value) && typeof value.configured === "boolean" &&
    typeof value.is_enabled === "boolean" && typeof value.is_publicly_shown === "boolean" &&
    (!value.is_publicly_shown || value.is_enabled) && (!value.is_enabled || value.configured);
}

function isAction(value: unknown): value is CommerceAction {
  return isObject(value) &&
    (value.transition === "enable" || value.transition === "disable" ||
      value.transition === "show" || value.transition === "hide") &&
    typeof value.label === "string" && typeof value.consequence === "string" &&
    Array.isArray(value.blockers) && value.blockers.every((blocker: unknown) =>
      isObject(blocker) && blocker.code === "storefront_not_configured" && typeof blocker.detail === "string");
}

function isCapability(value: unknown): value is CommerceCapability {
  return isObject(value) && value.key === "product_commerce" && value.name === "Product Commerce" &&
    value.installed === true && isState(value.state) && typeof value.is_configured_storefront === "boolean" &&
    Array.isArray(value.actions) && value.actions.every(isAction);
}

function capabilityPath(organizationId: number) {
  return `/api/operator/organizations/${organizationId}/capabilities/`;
}

export async function getProductCommerce(
  request: AuthenticatedRequester, organizationId: number, signal: AbortSignal,
): Promise<CommerceCapability> {
  const result = await request<unknown>(capabilityPath(organizationId), { acceptJson: true, signal });
  if (!isObject(result) || result.organization_id !== organizationId ||
    !Array.isArray(result.capabilities) || result.capabilities.length !== 1 ||
    !isCapability(result.capabilities[0])) {
    throw new Error("Unexpected capability response");
  }
  return result.capabilities[0];
}

export async function applyProductCommerceTransition(
  request: AuthenticatedRequester,
  organizationId: number,
  body: { transition: Transition; operation_id: string },
  proof: string,
  signal: AbortSignal,
): Promise<CommerceState> {
  const result = await request<unknown>(capabilityPath(organizationId) + "product_commerce/transitions/", {
    method: "POST", body, recentAuthentication: proof, signal, acceptJson: true,
  });
  if (!isObject(result) || result.organization_id !== organizationId ||
    result.capability !== "product_commerce" || result.transition !== body.transition ||
    result.operation_id !== body.operation_id || !isState(result.resulting_state) || !result.resulting_state.configured) {
    throw new Error("Unexpected transition response");
  }
  return result.resulting_state;
}

export async function reauthenticateProductCommerce(
  request: AuthenticatedRequester, organizationId: number, password: string, signal: AbortSignal,
) {
  const result = await request<unknown>("/api/auth/reauthenticate/", {
    method: "POST", signal, acceptJson: true,
    body: { organization_id: organizationId, purpose: "product_commerce.configuration", password },
  });
  if (!isObject(result) || typeof result.proof !== "string" || !result.proof ||
    typeof result.expires_in !== "number" || !Number.isFinite(result.expires_in) || result.expires_in <= 0) {
    throw new Error("Unexpected reauthentication response");
  }
  return { proof: result.proof, expiresIn: result.expires_in };
}
