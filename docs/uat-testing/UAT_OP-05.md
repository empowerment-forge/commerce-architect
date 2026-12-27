# UAT: OP-05 — Operator Authentication and Management Workspace

## Execution record

- Date: December 25, 2026 (US Eastern).
- Tester: platform owner, Tony Peterson; independent of implementation agent.
- Environment: hosted Railway development, https://dev-commerce.empowerment-forge.com.
- Requirements: [OP-05](../development/design/operator-experience/requirements/OP-05.md).
- Implementation: [PR #153](https://github.com/empowerment-forge/commerce-architect/pull/153), head `f267312aaf79d2ce50e41eee4d7adaefe84a815b`, merged commit `8b125f7c7b52473716814a59178a92c5b2653de4`. Exact deployed image digest was not captured during manual testing.
- Owner fixture: `ca-bus-owner01`, User 5, active verified account; Organization 1, The Empowerment Forge, active Owner membership.
- Ordinary account: `ca-dev-tester-01`, verified, denied management access.
- Evidence: tester's browser observations, screenshots and Django shell output reported during the acceptance session. Screenshots are not attached to this repository record; no passwords, tokens or personal email addresses retained here.

## Core manual results

| ID | Scenario | Result | Observed evidence |
| --- | --- | --- | --- |
| 01 | Prepare verified Owner | PASS | Normal registration and verification; development-only membership creation confirmed active owner and 15 role grants, including organization.view and organization.capabilities.view/manage. |
| 02 | Existing public session enters management | PASS | Navigated to /manage/ while signed in as Owner; workspace appeared without second login. |
| 03 | Resolve Organization and role | PASS | Correct Organization name, ID 1, active status, active membership and Owner role displayed. |
| 04 | Navigate management areas | PASS | Organization and Capabilities views rendered; Capabilities accurately states controls are not yet implemented. Exact address-bar text was not captured in screenshots. |
| 05 | Personal account access | PASS | Existing account panel displayed verified identity within management. |
| 06 | Operator sign-out | PASS | Signed out and returned to signed-out experience; operator sign-in form observed. |
| 07 | Direct operator sign-in | PASS | Signed in through operator form as Owner; authorized workspace returned. |
| 08 | Public login preserved | PASS | Owner and ordinary account could sign in at public storefront; public login did not automatically redirect to management. |
| 09 | Invalid credentials rejected | PASS | Operator form displayed generic no-active-account/credentials error. |
| 10 | Refresh and session restoration | PASS | Ctrl+Shift+R briefly displayed Restoring Session, then returned to signed-in Capabilities view without credentials. Network trace not captured. |
| 11 | Ordinary-user authorization denial | PASS | Authenticated ordinary account navigated from public storefront to /manage/; identity remained visible, explicit management access denial displayed, no Organization details or controls exposed. Personal account panel remained available. |

## Environment preparation finding

The hosted development backend intentionally uses production runtime policy (`COMMERCE_ENV=production`). The initial discovery assertion expecting development failed. No mutation was performed until Railway environment name, environment ID, service identity and runtime policy were positively confirmed. The corrected guarded transaction created the dedicated Owner membership. No runtime configuration changes were needed. The OP-05 preparation instructions require the corresponding documentation correction; this record does not change those instructions.

## Automated validation (implementation agent reported)

PR #153 report: 89 focused backend tests, 375 total backend tests and 77 frontend tests passed; Django checks, migration consistency, frontend lint/build and diff checks passed. These are reported automated results, not independently rerun by the manual tester.

## Remaining manual coverage

NOT RUN / deferred: Administrator, Manager, Staff, superuser without qualifying membership, multiple-Organization chooser and switching, membership status changes and stale authorization, cross-Organization isolation exercises, narrow viewport and keyboard coverage, detailed network/API inspection, and full public registration/recovery regression beyond the observed account preparation. Public-auth-disabled live validation awaits future capability switches. Do not treat automated results as manual evidence.

## Disposition

Core manual acceptance: 11/11 PASS; no confirmed functional defects. This is not exhaustive acceptance of every OP-05 scenario or a production release approval. The platform owner agreed to defer broader manual scenarios as the application matures.

Follow-up usability enhancement identified during testing: conditional Manage business navigation from the public account panel using operator access context; preserve personal account access inside management, remove redundant sign-out action there, and standardize authentication labels. This is an enhancement, not a failure of the original OP-05 contract.

## Follow-up execution — management navigation

- Date: December 25, 2026 (US Eastern).
- Tester: platform owner, independent of implementation agent.
- Environment: hosted Railway development; same Owner and ordinary-user fixtures as above.
- Implementation: [PR #156](https://github.com/empowerment-forge/commerce-architect/pull/156), head `165bb38908714497edcb2c69f84c67e13eeb532e`, merged commit `8918bfbbd0688ba862c58b1ad170fafdaf326084`.
- Evidence: tester explicitly reported PASS for each of the eight follow-up scenarios. Exact deployed image digest, screenshots and network traces were not captured in this record.

| ID | Scenario | Result | Confirmed behavior |
| --- | --- | --- | --- |
| 12 | Owner public account | PASS | Manage business displayed. |
| 13 | Owner Manage business | PASS | Opens /manage without signing in again. |
| 14 | Owner View site | PASS | Returns to storefront with session intact. |
| 15 | Ordinary public account | PASS | Manage business not displayed. |
| 16 | Ordinary direct management entry | PASS | Management access denied. |
| 17 | Management personal account | PASS | No redundant Sign out button. |
| 18 | Authentication terminology | PASS | Sign in and Sign out labels consistent. |
| 19 | Sign out | PASS | Session ends and protected access removed. |

Implementation agent reported 375 backend and 82 frontend tests passing, plus lint, production build, Django checks and migration consistency checks. These results were not independently rerun.

Follow-up disposition: 8/8 PASS; cumulative recorded manual scenarios 19/19 PASS across the two executions. This is not a full rerun of all original scenarios against PR #156. Core OP-05 and navigation enhancement accepted in development; broader manual coverage listed above remains deferred. No production release approval is implied.
