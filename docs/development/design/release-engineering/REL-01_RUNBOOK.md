# REL-01 verification and cutover runbook

The release owner records the implementation entry checks and signs off on the
isolated rehearsal. Follow the existing production release procedures until the
verified cutover. [REL-01](REL-01.md) · [Build and Deployment Contract](../../../BUILD_DEPLOY.md)

## Administrative entry checks

The repository and organization reported the following during the entry review.
Read the settings again before rehearsal and before cutover.

| Area | Observed | Evidence still required |
| --- | --- | --- |
| Authority and Actions policy | The authenticated account `anthonylpeterson` has repository admin access and an active organization admin role. The organization Actions permissions and policies APIs rejected the CLI credential. Repository policy lists the `Trusted release source` exception for `pull_request_target`. | The administrator records the effective inherited and workflow-specific rules and confirms App registration, installation and federation authority under those rules. The classic CLI credential lacks `admin:org`. The administrator can supply the settings directly or use an approved credential that can read them. |
| Required checks | `main` requires strict `release-source-guard` and `release-validation` from GitHub Actions integration `15368`, and regular merges. `develop` requires strict `test` from integration `15368`. The organization installation list shows the separate Release Sync App. | Provision the dedicated gate App for the isolated repository. Record the expected App ID and observed check SHA. Verify the scope and live federation policy of the Release Sync App separately. |
| Environments | The current `production` environment has no reviewers or branch rules and allows administrator bypass. `release-sync` restricts deployments to the `main` branch and disables administrator bypass. | In the isolated repository, configure the sole owner as reviewer, allow self-review, restrict deployments to the `main` branch and disable bypass. Create the separate suspension environment and verify reads with the gate's installation token. |
| GHCR and Railway | The GitHub package settings API requires `read:packages`, which the CLI credential lacks. | Record package access and retention, writer and attestation permissions, and the exact isolated Railway topology and credential scope. Supply independent image packages, runtime services, credentials and synthetic data. |
| Dependency visibility | Dependabot alerts are enabled, automated security updates are disabled, and `main` is the default branch. The exported dependency graph includes React and Django packages. The auxiliary container-security npm inputs and their resolved transitives have unverified coverage. | Compare the default-branch graph with each production manifest and resolved input, including `scripts/container-security/npm/package-lock.json`. Verify any needed trusted graph submission before relying on security PR generation. |

Review [issue #123](https://github.com/empowerment-forge/commerce-architect/issues/123)
as part of the transition. The replacement must enforce the feature path
while the existing required checks are still active.

## Isolated rehearsal

1. Use an administrator-designated repository with the same GitHub protection
   features and a protected default branch named `main`. Use sanitized
   fixtures, a separate App installation and isolated GHCR and Railway
   resources. The organization is on GitHub Free, where the required
   environment reviewers used here are available for public repositories.
   Keep production secrets, packages with production write access and live
   service credentials out of the rehearsal. [GitHub environment protections](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
2. Configure the dedicated GitHub App with Commit statuses write and the
   necessary reads for admission. Bind federation to the exact protected
   workflow, ref, event and environment. Register the App's reported context
   as required with the expected App producer. Configure strict freshness,
   regular merges and an empty bypass list. Record the status producer,
   commit SHA and actual mergeability for each test. [GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) · [GitHub App federation](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app)
3. Verify the controls below against actual GitHub PRs and deployment requests.
   Retain the PR, workflow run and attempt, approval and deployment IDs,
   exact Git identities, package and record digests and observed side effects.
   Keep credentials and private operational details out of evidence.

| Scenario | Required observation |
| --- | --- |
| App check identity | An identically named result from a candidate workflow cannot satisfy the rule. The App result satisfies the rule on the SHA GitHub actually requires. Check stale base and head, shared head across PR identities, a changed pin and an upstream validation failure. Verify a fork, impersonation, disallowed file change and unauthorized dispatch fail closed. |
| Independent maintenance | With divergent `develop`, merge a verified Dependabot security PR and an owner emergency PR from current `main`. Capture the linear contribution, exact regular merge and tree, attested record, paired digests and successful isolated rollout. Verify that only the maintenance contribution enters the production tree. |
| Owner approval and recovery | The owner records review of an owner-authored PR and merges it manually. The same owner separately approves a fixed request that shows the operation, Git identities, record and image digests, run and attempt. Verify a non-owner, non-`main` ref, admin bypass and a previously invalidated approval cannot release it. Exercise a distinct recovery request with fresh approval. |
| Feature compatibility | Replay application and docs-only promotion and routine Dependabot validation on `develop`. Verify the original development evidence and docs outcomes, no unnecessary build after approval or a pin-only recheck, and no production work on clean PR close. Verify legacy-to-new synchronization across the tooling release. |
| Publication and rollout failure | Test partial publication, mismatched provenance, a superseding merge, duplicate delivery, failed migration and frontend interruption. Compare live deployment IDs and digests before a retry or rollback. Failed or mixed pairs cannot count as verified production completion or start synchronization. |
| Synchronization | Test content-changing and ancestry-only integration, equivalent correction, development advance, conflict, stale or missing completion and App interruption. Verify a second maintenance release succeeds from the verified main tip, feature promotion waits, and both production corrections survive final reconciliation. |
| Suspension | With a green PR, pending approval and queued work, disable maintenance and verify the live gate rejects new and queued operations. Invalidate outstanding results and requests. Exercise the temporary main-wide merge freeze with zero bypass actors and show that a rollout past its first mutation reaches a known safe state. |

### Capture local Git evidence

Use a trusted clone containing the commits from the isolated rehearsal. Read
the current base and PR head from canonical GitHub refs and PR metadata. After
merge, retain the pre-merge approved base and head, take the merge SHA from
the canonical merged PR, and take the tree SHA from its verified validation
record.

```sh
python3 scripts/ci/maintenance_git.py --base "$base" --head "$head"
python3 scripts/ci/maintenance_git.py --base "$base" --head "$head" \
  --merge "$merge" --validated-tree "$validated_tree"
```

The utility emits the verified Git identities for evidence collection. It
checks a linear, nonempty tree contribution and, after merge, the ordered
parents and validated tree. Establish repository, PR, actor, review,
dependency scope, runtime state and record provenance through the isolated
controls above. The local tooling tests run with
`python -m unittest discover -s scripts/ci` in the documentation CI virtual
environment described in the [CI workflow](../../../../.github/workflows/ci.yml).

## Owner-controlled cutover and incident response

Keep maintenance closed while staging the compatible implementation through
the existing pinned feature promotion. Complete and verify the tooling
release and its synchronization. With maintenance still closed, verify
parallel reporting on the feature path before requiring the App result.
Record the reviewer, ref and bypass settings, credential scopes and proof
that older workflow runs cannot obtain the replacement credentials. Retire
legacy access and drain or account for queued runs and reruns. The owner
chooses a brief freeze if the two credential boundaries cannot safely overlap.

Before enabling maintenance, confirm all rehearsal evidence and reconcile any
outstanding production rollout and synchronization. Confirm the exact last
verified production merge and deployed pair, including both Railway deployment
IDs and migration status. The owner approves the cutover and the updated
operating contract. Security PR generation is a separate decision after the
maintenance gates are ready.

When suspending maintenance, set the dedicated environment value to disabled,
stop selecting maintenance merges, and invalidate green maintenance checks
and pending approvals. Use the temporary main-wide merge freeze when merges
need an immediate mechanical stop. Check the current merge and both Railway
services before recovery. A rollout past the first mutation must finish in a
verified safe state or enter protected recovery. A rollback to a known-good
image pair leaves schema changes in place. Reconcile both deployment IDs,
digests, migrations and Git history before normal releases resume. For a
synchronization conflict, retain production evidence and use an owner-reviewed
PR that incorporates the actual verified main history and all outstanding fixes.
Keep feature promotion blocked until ancestry is verified.
