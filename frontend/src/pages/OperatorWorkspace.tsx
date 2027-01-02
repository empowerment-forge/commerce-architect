import { useEffect, useState } from "react";
import { Feedback } from "../components/Feedback";
import type { ReactNode } from "react";

import { ApiError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import { getOperatorAccessContext } from "../api/operator";
import type { ManagementArea, OperatorOrganization } from "../types/operator";
import { InvoicingArea } from "./InvoicingArea";
import { ProductsArea } from "./ProductsArea";
import { ContactsArea } from "./ContactsArea";
import { WebsiteSettings } from "./WebsiteSettings";
import { CIAMCard } from "./CIAMCard";
import { ProductCommerceCard } from "./ProductCommerceCard";
import { createProductCommerceProof } from "./productCommerceProof";
import type { PasswordCooldown } from "./productCommerceProof";

type Selection = { organizationId: number; area?: ManagementArea };

type AccessCheck = { selection: Selection | null; authorizationLost?: boolean };

type AccessResult = {
  check: AccessCheck;
} & (
  | { status: "ready"; organizations: OperatorOrganization[] }
  | { status: "error" }
);

const areaPermissions = {
  contacts: "contacts.view",
  invoicing: "invoices.view",
  products: "product_commerce.products.view",
  capabilities: "organization.capabilities.view",
  organization: "organization.view",
};
const areaLabels = { contacts: "Contacts", invoicing: "Invoicing", products: "Products", capabilities: "Capabilities", organization: "Organization" };
const areaOrder: ManagementArea[] = ["contacts", "invoicing", "products", "capabilities", "organization"];
const roleLabels = {
  owner: "Owner",
  administrator: "Administrator",
  manager: "Manager",
  staff: "Staff",
};
const buttonStyle = "rounded-md border border-slate-300 px-4 py-2 text-sm font-medium";

type Props = {
  request: AuthenticatedRequester;
  onAccessDenied: () => void;
  onSignInAgain: () => void;
  renderPage: (content: ReactNode, authorized?: boolean) => ReactNode;
};

export function OperatorWorkspace({ request, onAccessDenied, onSignInAgain, renderPage }: Props) {
  const [check, setCheck] = useState<AccessCheck>({ selection: null });
  const [accessRefresh, setAccessRefresh] = useState<{ check: AccessCheck; selection: Selection } | null>(null);
  const [result, setResult] = useState<AccessResult | null>(null);
  const [proof] = useState(createProductCommerceProof);
  const [cooldown, setCooldown] = useState<PasswordCooldown | null>(null);

  const selection = check.selection ?? (accessRefresh?.check === check ? accessRefresh.selection : null);

  useEffect(() => proof.clear, [proof]);

  useEffect(() => {
    const controller = new AbortController();
    getOperatorAccessContext(request, controller.signal).then(
      (context) => {
        if (controller.signal.aborted) return;
        const organizations = context?.organizations;
        if (!Array.isArray(organizations)) {
          setResult({ check, status: "error" });
        } else if (organizations.length === 0) {
          proof.clear();
          onAccessDenied();
        } else {
          const target = selection
            ? organizations.find(({ id }) => id === selection.organizationId)
            : organizations.length === 1 ? organizations[0] : undefined;
          if (!target?.areas.includes("capabilities") || !target.permissions.includes(areaPermissions.capabilities)) {
            proof.clear();
          }
          setResult({ check, status: "ready", organizations });
        }
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 403 && error.body.code === "operator_not_authorized") {
          proof.clear();
          onAccessDenied();
        } else {
          setResult({ check, status: "error" });
        }
      },
    );
    return () => controller.abort();
  }, [accessRefresh, check, onAccessDenied, proof, request, selection]);

  // Changing scope replaces the check and immediately hides the previous response.
  // A retry can have the same selection, so compare the request object itself.
  const current = result?.check === check ? result : null;
  if (!current) {
    return renderPage(<p role="status">Checking management access…</p>);
  }
  if (current.status === "error") {
    return renderPage(
      <div className="space-y-3">
        <button className={buttonStyle} onClick={() => setCheck({ ...check, selection })} type="button">
          Try again
        </button>
        <Feedback tone="error">Management access could not be checked. Try again.</Feedback>
      </div>
    );
  }

  const { organizations } = current;
  const selectedOrganization = organizations.find(({ id }) => id === selection?.organizationId);
  const organization = selectedOrganization ?? (
    (!selection || (selection.area === "products" && check.authorizationLost)) && organizations.length === 1
      ? organizations[0]
      : undefined
  );
  const areas = areaOrder.filter((area) =>
    organization?.areas.includes(area) && organization.permissions.includes(areaPermissions[area]));
  const requestedArea = selection?.area;
  const canFallback = !requestedArea || requestedArea === "contacts" || requestedArea === "products" || check.authorizationLost;
  const area = selectedOrganization && requestedArea && areas.includes(requestedArea) ? requestedArea : canFallback ? areas[0] : undefined;
  const unavailable = Boolean((selection || organization) && !area);

  return renderPage(
    <div className="space-y-5">
      {(organizations.length > 1 || !organization || unavailable) && (
        <div>
          <label className="block text-sm font-medium" htmlFor="management-organization">Organization to manage</label>
          <select
            className="mt-1 w-full max-w-md rounded-md border border-slate-300 px-3 py-2"
            id="management-organization"
            onChange={(event) => {
              const target = organizations.find(({ id }) => String(id) === event.currentTarget.value);
              if (target && target.id !== organization?.id) {
                proof.clear();
                setCheck({ selection: { organizationId: target.id } });
              } else if (target && unavailable) {
                setCheck({ selection: { organizationId: target.id } });
              }
            }}
            value={unavailable ? "" : organization?.id ?? ""}
          >
            <option disabled value="">Select an Organization</option>
            {organizations.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
          </select>
        </div>
      )}
      {unavailable && <Feedback tone="error">The selected management context is unavailable.</Feedback>}
      {organization && area && (
        <>
          <div>
            <h2 className="break-words text-xl font-semibold">{organization.name}</h2>
            <p className="text-sm text-slate-700">Organization role: {roleLabels[organization.role]}</p>
          </div>
          <nav aria-label="Management areas" className="flex flex-wrap gap-2">
            {areas.map((destination) => (
              <button
                aria-current={destination === area ? "page" : undefined}
                className={`${buttonStyle} ${destination === area ? "bg-slate-900 text-white" : "bg-white"}`}
                key={destination}
                onClick={() => setCheck({ selection: { organizationId: organization.id, area: destination } })}
                type="button"
              >
                {areaLabels[destination]}
              </button>
            ))}
          </nav>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            {area !== "contacts" && area !== "invoicing" && area !== "products" && <h3 className="text-lg font-semibold">{areaLabels[area]}</h3>}
            {area === "contacts" ? (
              <ContactsArea
                key={organization.id}
                organizationId={organization.id}
                permissions={organization.permissions}
                request={request}
                onSignInAgain={onSignInAgain}
                onAuthorizationLost={() => setCheck({
                  selection: { organizationId: organization.id, area: "contacts" },
                  authorizationLost: true,
                })}
              />
            ) : area === "invoicing" ? (
              <InvoicingArea
                key={organization.id}
                organizationId={organization.id}
                permissions={organization.permissions}
                request={request}
                onSignInAgain={onSignInAgain}
                onAuthorizationLost={() => setCheck({
                  selection: { organizationId: organization.id, area: "invoicing" },
                  authorizationLost: true,
                })}
              />
            ) : area === "products" ? (
              <ProductsArea
                key={organization.id}
                organizationId={organization.id}
                permissions={organization.permissions}
                request={request}
                onSignInAgain={onSignInAgain}
                onAuthorizationLost={() => setCheck({
                  selection: { organizationId: organization.id, area: "products" },
                  authorizationLost: true,
                })}
              />
            ) : area === "organization" ? (
              <>
                <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
                  <dt>Organization ID</dt><dd>{organization.id}</dd>
                  <dt>Organization status</dt><dd>Active</dd>
                  <dt>Your membership</dt><dd>Active</dd>
                  <dt>Your role</dt><dd>{roleLabels[organization.role]}</dd>
                </dl>
                {organization.website_settings_available &&
                  <WebsiteSettings key={organization.id} organizationId={organization.id} request={request} />}
              </>
            ) : (
              <>
                <ProductCommerceCard
                  accessDenied={Boolean(check.authorizationLost)}
                  cooldown={cooldown}
                  onAuthorizationLost={() => setCheck({
                    selection: { organizationId: organization.id, area: "capabilities" },
                    authorizationLost: true,
                  })}
                  onCooldown={setCooldown}
                  onSignInAgain={onSignInAgain}
                  onTransitionSaved={() => setAccessRefresh({
                    check,
                    selection: { organizationId: organization.id, area: "capabilities" },
                  })}
                  organization={organization}
                  proof={proof}
                  request={request}
                />
                <CIAMCard
                  key={organization.id}
                  cooldown={cooldown}
                  onCooldown={setCooldown}
                  onSignInAgain={onSignInAgain}
                  organization={organization}
                  request={request}
                />
              </>
            )}
          </section>
        </>
      )}
    </div>,
    true,
  );
}
