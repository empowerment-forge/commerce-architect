# Commerce Architect design documentation

This directory is the repository home for stable design records and approved implementation contracts.

## Operator Experience

- [Architecture and implementation status](operator-experience/OPERATOR_EXPERIENCE_ARCHITECTURE.md)
- [Working implementation plan](operator-experience/IMPLEMENTATION_PLAN.md)
- [OP-01 — Organization membership and authorization policy](operator-experience/requirements/OP-01.md)
- [OP-02 — Audit and recent-authentication primitives](operator-experience/requirements/OP-02.md)
- [OP-04 — Product Commerce state and explicit storefront initialization](operator-experience/requirements/OP-04.md)
- [OP-05 — Operator authentication, access context and management interface](operator-experience/requirements/OP-05.md)

The architecture record identifies the original plan in Git. The working plan links to authoritative packet contracts and records the current sequence. Future work is not authorized merely by being listed in the plan.

## User Administration

[USER_ADMINISTRATION.md](user-administration/USER_ADMINISTRATION.md) is the design launchpad for account administration, authenticated session inventory and revocation, individual account disabling, and separate future commercial restrictions. Proposed packets require individual authorization; the Management workspace concept is not implemented by this document.

## Catalog Portability

[CATALOG_PORTABILITY.md](../../CATALOG_PORTABILITY.md) is the authoritative reference. The [v1.0 archive](../archive/catalog-portability/v1.0/README.md) preserves the historical drafts.

## Authentication

Authentication is an independent platform foundation, not an Organization operator role or a commerce capability. Its existing documents already separate requirements, current architecture, and acceptance testing:

| Concern | Existing documentation |
| --- | --- |
| Current account/session architecture, JWT, registration, verification and recovery | [USERAUTH_ARCHITECTURE.md](../../USERAUTH_ARCHITECTURE.md) |
| Registration and email verification historical implementation assignment | [auth-registration-verification.md](../ai-prompts/auth-registration-verification.md) |
| Password recovery historical implementation assignment | [auth-password-recovery.md](../ai-prompts/auth-password-recovery.md) |
| Registration, verification, login, logout and session UAT | [UAT_REGISTRATION_VERIFICATION.md](../../uat-testing/UAT_REGISTRATION_VERIFICATION.md) |
| Password recovery UAT | [UAT_PASSWORD_RECOVERY.md](../../uat-testing/UAT_PASSWORD_RECOVERY.md) |
| Account identity, profile, email and password management UAT | [UAT_AUTH_IDENTITY_PROFILE.md](../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |

The [authentication design and traceability index](authentication/README.md) maps these records by workflow and records historical differences and open documentation gaps. Do not replace historical assignments with reverse-engineered requirements or equate a UAT checklist with evidence of completed acceptance.

## Documentation lifecycle

- Business exploration and design feedstock may remain outside the repository.
- `docs/development/design/`: stable design records and individually authorized packet contracts; distinguish approved requirements from proposed future design and observed runtime behavior.
- `docs/development/archive/`: historical design records and drafts.
- `docs/development/ai-prompts/`: historical implementation assignments, retained for provenance.
- `docs/uat-testing/`: manual acceptance procedures and any recorded results.

Before handing a new packet to an implementation agent, commit its requirements, explicit non-goals, acceptance criteria and predecessor dependencies. Record implementation PRs and test evidence separately. A code merge is not itself a requirement approval or independent acceptance.
