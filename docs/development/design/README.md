# Commerce Architect design documentation

This directory is the repository home for stable design records and approved implementation contracts.

## Operator Experience

- [Architecture and implementation status](operator-experience/OPERATOR_EXPERIENCE_ARCHITECTURE.md)
- [Recovered original implementation plan (2026-09-11)](operator-experience/IMPLEMENTATION_PLAN.md)
- [OP-01 — Organization membership and authorization policy](operator-experience/requirements/OP-01.md)
- [OP-02 — Audit and recent-authentication primitives](operator-experience/requirements/OP-02.md)

The original plan is preserved exactly as authored, including its historical draft status and local paths. A packet's historical contract is distinct from implementation and acceptance evidence. Future work is not authorized merely by being listed in the plan.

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
