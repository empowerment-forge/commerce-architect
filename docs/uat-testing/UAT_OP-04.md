# UAT: OP-04 — Product Commerce state and explicit storefront initialization

## Execution record

- Date: December 25, 2026 (US Eastern).
- Tester: platform owner, Tony Peterson; independent of implementation agent.
- Environment: hosted Railway development, https://dev-commerce.empowerment-forge.com.
- Requirements: [OP-04](../development/design/operator-experience/requirements/OP-04.md).
- Implementation: [PR #162](https://github.com/empowerment-forge/commerce-architect/pull/162), head `f3d3e4396a8b2d7aa68290e85987eb8ab9594fd6`, merged commit `29f5995e46e30aa221170baad5c1f4e5a8132265`.
- Owner fixture: `ca-bus-owner01`, The Empowerment Forge, verified account and Owner role.
- Evidence: tester's Railway SSH output and browser screenshots. Exact deployed image digest and Railway environment identity were not captured in this session; SSH output is attributed to development based on the testing context. Screenshots are not attached; no credentials or personal email addresses retained.

## Core manual results

| ID | Scenario | Result | Observed evidence |
| --- | --- | --- | --- |
| 01 | Schema migration applied | PASS | `python manage.py showmigrations catalog` shows [X] 0006_product_commerce_configuration. |
| 02 | No automatic configuration seed | PASS | Read-only ProductCommerceConfiguration.objects.values() query returned an empty list. |
| 03 | Public product API regression | PASS | Development GET /api/products/ returned HTTP 200 and an empty JSON array, matching tester's reported pre-OP-04 behavior. |
| 04 | Public storefront regression | PASS | Products heading and No products available message remain visible; tester reports no change. |
| 05 | Management workspace regression | PASS | Owner sees The Empowerment Forge, Owner role, Organization and Capabilities areas; Capabilities retains the not-yet-implemented placeholder. |
| 06 | Management account panel regression | PASS | Verified Owner account panel displays within Management. |

## Automated validation

Implementation agent reported 124 focused and 437 full PostgreSQL-backed tests passing, Django checks, migration consistency and diff checks passing. Post-merge [CI run 51889800383](https://github.com/empowerment-forge/commerce-architect/actions/runs/51889800383) independently verified successful. The manual tester did not rerun the disposable PostgreSQL suite locally.

## Remaining coverage and rollout gates

- Domain transition, authorization, concurrency, replay and audit behavior rely on automated coverage; no independent manual mutation performed. OP-04 introduces no capability REST endpoint or controls.
- No pre-deployment catalog row snapshot was captured; empty public output is not proof of field-by-field catalog preservation. Automated migration coverage addresses preservation.
- Exact deployed image digest and explicit SSH environment identity not independently verified.
- Native first configuration and subsequent transitions await OP-06. Explicit intended state must be recorded and verified in each target environment before OP-07 enforcement.
- Production promotion and acceptance not performed in this session.

## Disposition

Core manual development acceptance: 6/6 PASS, with evidence limitations above. Platform owner accepts OP-04 in development and proceeds to OP-06. No confirmed functional defects. This is not production release approval or a claim of independently rerun automated tests.

Carry forward the previously requested Management header label change from Personal account to Account in OP-06; not an OP-04 defect.
