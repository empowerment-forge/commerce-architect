# REL-01 — Independent production maintenance and emergency delivery

## Purpose

Allow security updates, dependency maintenance and emergency fixes to reach production without releasing unfinished development work or bypassing security controls.

## Requirements

### Release paths and authorization

- Retain the existing develop-to-main feature promotion path.
- Establish an independent maintenance path based on current main, supporting dependency updates and emergency application fixes.
- Support Dependabot security PRs targeting main even when routine version updates target develop. Preserve the monthly routine update policy.
- Define trusted source, authorship, permitted branch patterns, required checks and explicit production approval for each path. A branch name, PR label or untrusted PR content alone must not confer deployment privileges.
- Reject unauthorized sources and stale candidates. Never execute untrusted PR code with privileged credentials.
- Do not require a release tag.

### Validation and artifacts

- Validate the exact maintenance candidate against current production ancestry, including relevant regression tests, dependency/security checks and image validation.
- Define evidence reuse rules keyed to immutable source, artifact and validation inputs. Do not rerun equivalent validation or rebuild identical verified artifacts unnecessarily. Changes affecting evidence validity require appropriate revalidation.
- Produce immutable backend/frontend artifact identities and a release record for maintenance candidates. Verify the exact record and digests before production deployment.
- Provide isolated candidate acceptance where needed without replacing the persistent development deployment.
- Preserve existing production approval, deployment health verification, traceability and rollback guarantees.

### Workflow routing and efficiency

- Route feature promotion, maintenance validation, production deployment and synchronization to their applicable workflows only.
- Do not run feature-only promotion validation against ordinary Dependabot PRs or obsolete PR closure events. Required checks must still report an appropriate result without weakening protection.
- Prevent duplicate expensive executions for the same validated candidate; define concurrency and stale-run handling without canceling an active production deployment unsafely.
- Ensure dependency graph submission and security scanning remain functional.
- Document the expected workflow sequence and evidence for each delivery path.

### Synchronization and cleanup

- Automatically reconcile successful production maintenance into develop through protected, auditable synchronization.
- Preserve independent development changes. Do not force-push or silently resolve conflicting content; stop and report conflicts with a documented recovery procedure.
- Avoid redundant builds and deployments for ancestry-only synchronization when tree identity and evidence permit.
- Close superseded dependency PRs and remove obsolete source branches where safe. Never delete active or protected branches.
- Prevent overlapping promotions from invalidating candidate evidence or synchronization.

## Acceptance criteria

- A Dependabot security update targeting main can be delivered while develop contains unrelated unreleased changes; those changes do not reach production.
- An authorized emergency fix based on main follows the same independent delivery guarantees.
- Unauthorized, stale or mismatched candidates cannot deploy.
- Production deploys verified immutable artifacts without rebuilding them.
- Synchronization preserves development work; conflicting changes stop safely and provide recovery guidance.
- Existing develop-to-main promotion continues to function.
- Demonstrate workflow routing for PR open/update/close, successful promotion, synchronization and obsolete dependency PR cleanup, including evidence of avoided redundant jobs.
- Update the Build and Deployment Contract and any affected operational documentation; document required repository ruleset, permissions and administrator changes.
- Validate the release tooling and workflow changes with automated tests and representative end-to-end scenarios before enabling the new path in production.

## Scope

Release engineering, CI/CD, dependency delivery, artifact verification and synchronization. No unrelated application feature changes. Exact implementation and repository configuration must be reviewed against the existing operational contract.
