# Authentication design and traceability

Authentication is a platform foundation, separate from organization roles and commerce capabilities. This index preserves existing records in place. It does not approve new requirements or establish acceptance.

## Sources by concern

The [authentication architecture](../../../USERAUTH_ARCHITECTURE.md) describes the documented current implementation and its future direction. The assignments below are historical implementation requirements, including their original acceptance criteria and baseline assumptions. UAT documents are procedures, not evidence that acceptance was completed.

| Concern | Architecture and historical requirements | Acceptance procedure |
| --- | --- | --- |
| Registration | [Architecture: endpoints](../../../USERAUTH_ARCHITECTURE.md#endpoints); [registration assignment](../../../ai-prompts/auth-registration-verification.md) | [Registration and verification UAT](../../../uat-testing/UAT_REGISTRATION_VERIFICATION.md); [identity UAT](../../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |
| Email verification and address change | [Architecture: email verification](../../../USERAUTH_ARCHITECTURE.md#email-verification); [registration assignment](../../../ai-prompts/auth-registration-verification.md) | [Registration and verification UAT](../../../uat-testing/UAT_REGISTRATION_VERIFICATION.md); [identity UAT](../../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |
| Login | [Architecture: endpoints and request flow](../../../USERAUTH_ARCHITECTURE.md#current-request-flow); [registration assignment](../../../ai-prompts/auth-registration-verification.md) | [Registration and verification UAT](../../../uat-testing/UAT_REGISTRATION_VERIFICATION.md); [identity UAT](../../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |
| Session management and logout | [Architecture: token lifecycle](../../../USERAUTH_ARCHITECTURE.md#rotation-blacklisting-and-logout); [recovery assignment](../../../ai-prompts/auth-password-recovery.md) | [Registration and verification UAT](../../../uat-testing/UAT_REGISTRATION_VERIFICATION.md); [recovery UAT](../../../uat-testing/UAT_PASSWORD_RECOVERY.md) |
| Password recovery | [Architecture: account security state](../../../USERAUTH_ARCHITECTURE.md#password-recovery-and-account-security-state); [recovery assignment](../../../ai-prompts/auth-password-recovery.md) | [Recovery UAT](../../../uat-testing/UAT_PASSWORD_RECOVERY.md) |
| Profile management | [Architecture: email verification and account profile](../../../USERAUTH_ARCHITECTURE.md#email-verification) | [Identity and profile UAT](../../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |
| Credential management | [Architecture: endpoints and account security state](../../../USERAUTH_ARCHITECTURE.md#password-recovery-and-account-security-state); [recovery assignment](../../../ai-prompts/auth-password-recovery.md) | [Identity and credential UAT](../../../uat-testing/UAT_AUTH_IDENTITY_PROFILE.md) |

## Reconciliation and open questions

- The registration assignment describes its original username/email/password form and earlier baseline. The architecture subsequently documents required first and last names, optional phone, and username or email login; the identity UAT covers these later expectations. Historical examples should not be treated as the complete current request contract.
- The recovery assignment's completion boundary describes authenticated password-change revocation as future work. The architecture now describes an authenticated password-change operation that revokes refresh sessions. Direct administrator password changes remain outside that workflow. The historical boundary is preserved rather than rewritten.
- The architecture documents verification enforcement as configurable and disabled by default, with local Compose enabling it. Deployment-specific configuration and actual email delivery need verification in the target environment; neither the UAT checklist nor this index proves acceptance.
- Profile and authenticated credential management have architecture and UAT coverage, but no separate historical implementation assignment is indexed here. Confirm provenance and any approved detailed requirements before treating those checklists as a complete contract.
- The architecture presents OAuth/OIDC and a possible BFF as future direction, not implemented behavior or an authorization to build them. Their detailed contracts remain to be decided.
- UAT results and independently recorded acceptance are not established by these documents. Compare the current implementation and test evidence with the intended release before resolving discrepancies or making policy decisions.
