# Commerce Architect Operator Experience Architecture

**Documentation baseline:** 2026-12-23. This is a navigation and traceability record for the original operator design and its recovered implementation packets; it introduces no new architecture decisions or implementation authority. OP-01 and OP-02 contracts are recovered from the original planning record. OP-03 and later remain proposed work requiring explicit authorization.

## Purpose and boundaries

Django Admin administers the platform. Commerce Architect operates the business. The first Operator Experience is a purpose-built, Organization-scoped workspace in the existing application, not a separate identity system.

- One account identity: Django `User`. OrganizationMembership expresses operator access in the context of one Organization; Customer represents a separate commerce relationship. Registration does not confer Organization authority.
- Organization is the business ownership and authorization scope. An explicit Organization ID identifies the requested context; the configured public storefront is not the operator scope.
- Authorization requires live identity and membership eligibility, exact named permissions and the applicable domain/capability rules. UI navigation reflects backend decisions, not authority. No silent superuser bypass.
- Fixed initial roles: Owner, Administrator, Manager and Staff. Active, suspended and revoked memberships are retained; role permissions are code-defined and fail closed. Equal Owners are protected by the last-active-owner invariant.
- Platform bootstrap and future ownership acceptance are separate from routine administration; an Organization may initially have no owner while a legitimate initial owner is established.
- Capability availability, Organization activation, capability enablement, storefront exposure and permission are separate concepts. Disabling Product Commerce does not delete catalog records; it clears presentation to hidden. Re-enabling does not automatically publish.
- Audit and recent password authentication are shared operator security primitives; successful business mutations and their audit events must be coupled transactionally.
- The intended first proof uses the existing configured storefront and SPA. No generic storefront composition, Customer/Order/Payment work, new domain routing or full Team/Product management is implied.

The [Operator Experience design directory](./) is the authoritative working location for Operator Experience design and implementation planning.

The archive preserves four historical design and reasoning artifacts: [Operator Experience and Authorization](../../archive/operator-experience/v1.0/OPERATOR_EXPERIENCE_AUTHORIZATION.md), [Decisions](../../archive/operator-experience/v1.0/DECISIONS.md), [Organization Bootstrap and Capability Onboarding](../../archive/operator-experience/v1.0/ORGANIZATION_BOOTSTRAP_AND_CAPABILITY_ONBOARDING.md), and [Storefront Capabilities and First Operator Experience](../../archive/operator-experience/v1.0/STOREFRONT_CAPABILITIES_AND_FIRST_OPERATOR_EXPERIENCE.md). Archived proposals cannot independently establish implementation requirements or expand implementation scope.

## Implementation plan

[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) is the working implementation baseline. It preserves the byte-identical original planning artifact from 2026-09-11, including its seven detailed contracts and the recommended first Luna implementation prompt. Its SHA-256 is `2b3dea9041536a6bbc4e7941df3404ebc01f7829b972fb61726556b3117cc44f` (61,353 bytes). It was recovered from the previously untracked planning worktree. Local paths, initial migration numbers and statements about the old repository baseline are historical, not current runtime facts.

## Implementation status and traceability

Status below reflects the repository's verified `main` and `develop` heads immediately before this documentation change. “Merged” is implementation evidence, not proof of complete conformance or independent acceptance.

| Packet | Contract | Status |
| --- | --- | --- |
| OP-01 | [Organization membership and authorization policy](requirements/OP-01.md) | Merged to develop in [PR #96](https://github.com/empowerment-forge/commerce-architect/pull/96); follow-up [PR #97](https://github.com/empowerment-forge/commerce-architect/pull/97); in `main` release v0.3.5 via [PR #99](https://github.com/empowerment-forge/commerce-architect/pull/99). |
| OP-02 | [Audit and recent-authentication primitives](requirements/OP-02.md) | Merged to develop in [PR #100](https://github.com/empowerment-forge/commerce-architect/pull/100); two unresolved review findings recorded in the packet. Not in v0.3.5/main. |
| OP-03 | Accepted first-Owner bootstrap | Planned; not authorized by this documentation. |
| OP-04 | Product Commerce state and explicit storefront initialization | Planned; requires explicit existing-storefront initialization decision. |
| OP-05 | Operator access context and minimal shell | Planned. |
| OP-06 | Product Commerce capability controls | Planned. |
| OP-07 | Public storefront description and conditional Products section | Planned; enforcement gated on verified environment initialization. |

The foundation packets do not implement the end-to-end first operator experience, first Owner bootstrap, Product Commerce capability controls, or a storefront exposure gate. Do not begin the next packet merely because its contract appears in the historical plan.

## Related current foundations

- [User Authentication Architecture](../../../USERAUTH_ARCHITECTURE.md): shared identity, credentials, session lifecycle and security state.
- [Catalog Portability](../../../CATALOG_PORTABILITY.md): Organization-scoped catalog ownership and transaction/media boundaries.
- [Platform Philosophy](../../../PLATFORM_PHILOSOPHY.md): product and operational principles.
- [UX Architecture](../../../UX_ARCHITECTURE.md): application direction.

## Future documentation

Preserve the original packet text and common plan constraints. Record controlled changes to a packet contract explicitly, with decisions and evidence; never silently change requirements to match implementation. Add subsequent packet documents only after the relevant contract is reviewed and authorized.
