# Commerce Architect Operator Experience Architecture

This is a navigation and traceability record for the operator design and its implementation packets. OP-01, OP-02 and OP-05 provide the operator foundations. OP-04 provides Product Commerce persistence and domain transitions. Implementation of subsequent packets requires separate authorization.

## Purpose and boundaries

Commerce Architect Management is the authoritative interface for ordinary business operations. It is a purpose-built, Organization-scoped workspace in the existing application, using the shared account identity.

Django Admin is a restricted technical administration and recovery surface. Organization Owners and Administrators receive Django Admin access only through separate technical authority. Existing privileged maintenance and recovery can continue while a business capability is disabled. Direct PostgreSQL access is a lower-level recovery option. Normal capability configuration uses its authorized, audited domain service. Trusted catalog portability retains separate installation-level authority. A formal privileged-access and recovery policy may be developed separately.

- One account identity: Django `User`. OrganizationMembership expresses operator access in the context of one Organization; Customer represents a separate commerce relationship. Registration does not confer Organization authority.
- Organization is the business ownership and authorization scope. An explicit Organization ID identifies the requested context; the configured public storefront is not the operator scope.
- Authorization requires live identity and membership eligibility, exact named permissions and the applicable domain/capability rules. UI navigation reflects backend decisions, not authority. No silent superuser bypass.
- Fixed initial roles: Owner, Administrator, Manager and Staff. Active, suspended and revoked memberships are retained; role permissions are code-defined and fail closed. Equal Owners are protected by the last-active-owner invariant.
- Platform bootstrap and future ownership acceptance are separate from routine administration; an Organization may initially have no owner while a legitimate initial owner is established.
- Capability availability, Organization activation, capability enablement, storefront exposure and permission are separate concepts. For a valid active storefront, an absent Product Commerce configuration defaults to disabled and hidden in public. Management retains the distinction between **Not configured** and **Configured**. Disabling clears presentation to hidden and preserves catalog records. Re-enabling leaves presentation hidden.
- Audit and recent password authentication are shared operator security primitives; successful business mutations and their audit events must be coupled transactionally.
- The intended first proof uses the existing configured storefront and SPA. No generic storefront composition, Customer/Order/Payment work, new domain routing or full Team/Product management is implied.

The [Operator Experience design directory](./) is the authoritative working location for Operator Experience design and implementation planning.

The archive preserves four historical design and reasoning artifacts: [Operator Experience and Authorization](../../archive/operator-experience/v1.0/OPERATOR_EXPERIENCE_AUTHORIZATION.md), [Decisions](../../archive/operator-experience/v1.0/DECISIONS.md), [Organization Bootstrap and Capability Onboarding](../../archive/operator-experience/v1.0/ORGANIZATION_BOOTSTRAP_AND_CAPABILITY_ONBOARDING.md), and [Storefront Capabilities and First Operator Experience](../../archive/operator-experience/v1.0/STOREFRONT_CAPABILITIES_AND_FIRST_OPERATOR_EXPERIENCE.md). Archived proposals cannot independently establish implementation requirements or expand implementation scope.

## Implementation plan

[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) is the working implementation baseline. Its original 2026-09-11 text is preserved in Git at `677f57b`. The retained repository inventory, initial migration numbers and planning paths describe that historical baseline.

[OP-05.md](requirements/OP-05.md) is the authoritative OP-05 contract. It establishes `/manage` as the operator entry point with dedicated sign-in and a read-only Organization workspace. Business capability configuration belongs in Management, with the same operator authorization for the first explicit state and later changes. It uses the OP-01 and OP-02 foundations and works with a prepared development membership independently of OP-03 bootstrap and OP-04 capability configuration. [OP-04.md](requirements/OP-04.md) is the authoritative contract for Product Commerce state and explicit storefront initialization. [OP-06.md](requirements/OP-06.md) is the authoritative contract for native Product Commerce controls, including the first explicit state and subsequent transitions. [OP-07.md](requirements/OP-07.md) is the authoritative contract for backend public eligibility, the storefront description and conditional Product rendering. The rollout sequence is OP-06, OP-07, then OP-03 and clean-installation sandbox validation.

## Implementation status and traceability

The status entries record implementation and release evidence. Acceptance evidence is recorded in the individual contracts.

| Packet | Contract | Status |
| --- | --- | --- |
| OP-01 | [Organization membership and authorization policy](requirements/OP-01.md) | Merged to develop in [PR #96](https://github.com/empowerment-forge/commerce-architect/pull/96); follow-up [PR #97](https://github.com/empowerment-forge/commerce-architect/pull/97); in `main` release v0.3.5 via [PR #99](https://github.com/empowerment-forge/commerce-architect/pull/99). |
| OP-02 | [Audit and recent-authentication primitives](requirements/OP-02.md) | Merged to develop in [PR #100](https://github.com/empowerment-forge/commerce-architect/pull/100). Follow-up fixes and v0.3.6 release are recorded in the packet. |
| OP-05 | [Operator authentication, access context and management interface](requirements/OP-05.md) | Implemented in [PR #153](https://github.com/empowerment-forge/commerce-architect/pull/153). Independent development results and follow-ups are recorded in [OP-05 UAT](../../../uat-testing/UAT_OP-05.md). |
| OP-04 | [Product Commerce state and explicit storefront initialization](requirements/OP-04.md) | Schema and domain service implemented. An authorized operator records each existing storefront’s intended state through OP-06 Management before enforcement rollout. |
| OP-06 | [Product Commerce capability controls](requirements/OP-06.md) | Merged to develop in [PR #166](https://github.com/empowerment-forge/commerce-architect/pull/166). Independent development acceptance remains pending. |
| OP-07 | [Public storefront description and capability enforcement](requirements/OP-07.md) | Implementation prepared for review under the [merge hold](requirements/OP-07.md#development-merge-authorization). Existing-storefront rollout requires verified owner-approved configuration. Independent acceptance is **NOT RUN**. |
| OP-08 | [Optional customer identity and access management](requirements/OP-08.md) | Targeted for v0.3.10. |
| OP-03 | [Permanent bootstrap and first Owner onboarding](requirements/OP-03-BOOTSTRAP.md) | Initial independent sandbox pass completed. Revised design and acceptance scope recorded for PR #178. |

First Owner bootstrap and end-to-end clean-installation validation remain planned.

## Related current foundations

- [User Authentication Architecture](../../../USERAUTH_ARCHITECTURE.md): shared identity, credentials, session lifecycle and security state.
- [Catalog Portability](../../../CATALOG_PORTABILITY.md): Organization-scoped catalog ownership and transaction/media boundaries.
- [Platform Philosophy](../../../PLATFORM_PHILOSOPHY.md): product and operational principles.
- [UX Architecture](../../../UX_ARCHITECTURE.md): application direction.

## Future documentation

Preserve the original packet text and common plan constraints. Record controlled changes to a packet contract explicitly, with decisions and evidence; never silently change requirements to match implementation. Add subsequent packet documents only after the relevant contract is reviewed and authorized.
