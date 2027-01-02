# Build and Deployment Contract

[Architecture](#architecture-at-a-glance) · [Branch protection and validation](#branch-protection-and-validation) ·
[Git and artifact identity](#git-and-artifact-identity) · [Automation and authentication](#automation-and-authentication) ·
[Release procedures](#release-procedures) · [Runtime and provisioning](#runtime-and-provisioning) ·
[Deployment acceptance](#deployment-acceptance) · [Release completion](#release-completion-checklist)

**Release invariant. After every successful production release, `develop` must contain `main`'s ancestry without unnecessarily rebuilding or redeploying unchanged application code. A production release is operationally complete only after this invariant has been verified.**

GitHub Actions, GHCR and Railway implement this lifecycle for the maintained
project. Adopters may use other providers that satisfy the runtime and
deployment contract below.

## Architecture at a glance

```mermaid
flowchart TD
    F["Feature branch"] --> P["PR to develop and required test check"]
    F -. "Optional sandbox candidate" .-> FC["Dispatch CI from develop with feature SHA"]
    FC --> FT["Build, test and Trivy-scan both feature images"]
    FT --> FP["Publish verified digest pair and receipt to GHCR"]
    FP --> SB["Install the pair in a disposable Railway sandbox"]
    P --> M["Integrate reviewed change into develop"]
    M --> C{"Classify the integrated change"}
    C -->|"Application or operational"| B["Build or validate the exact-SHA images, test and scan"]
    C -->|"Documentation only"| D["Check affected documentation"]
    C -->|"Verified ancestry only"| A["Prove merge parents and identical develop tree"]
    B --> I["Publish the validated backend and frontend digests to GHCR"]
    I --> RD["Railway development: migrate, deploy and verify both digests"]
    RD --> R["Write immutable promotion record to GHCR"]
    R --> PF["Read-only production promotion preflight"]
    D --> PF
    PF --> PR["Review develop-to-main PR and artifact pin when required"]
    PR --> PM["Owner creates regular merge commit on main"]
    PM -->|"Application release"| PD["Deploy pinned digests to Railway production"]
    PD --> V["Verify running digests, health and public routes"]
    PM -->|"Docs-only release"| DV["Verify documentation and retain deployed digests"]
    V --> RS["Trusted default-branch synchronization verifies the completed promotion"]
    DV --> RS
    RS --> S["App opens protected PR and merges after verified CI"]
    S --> A
    A --> E["Verify main is an ancestor and zero commits are exclusive to main"]
    E --> T["Complete release and annotate main for a versioned application release"]
```

## Branch protection and validation

| Branch | Active GitHub rulesets | Required GitHub Actions check | Permitted merges |
| --- | --- | --- | --- |
| `develop` | [Protect develop](https://github.com/empowerment-forge/commerce-architect/rules/20674005) | `test` | Merge, squash or rebase. Ancestry synchronization and PR #186 require a regular merge commit. |
| `main` | [Protect main](https://github.com/empowerment-forge/commerce-architect/rules/20674004) and [Main release merge commits](https://github.com/empowerment-forge/commerce-architect/rules/30380928) | `release-validation` and `release-source-guard` | Regular merge commit only. Owner reviews and merges the promotion PR manually. |

Both branches require PRs, strict up-to-date status checks, and resolved review
conversations. The rulesets block deletion and force-pushes and have no bypass
actors. The configured minimum approving review count is zero. Code-owner
approval and last-push approval are disabled. The extra approval setting for
unattributed Copilot changes has no effect with a zero approval minimum. The
project requires owner review of production promotions as an operating procedure.

The required `release-source-guard` runs from the base branch via
`pull_request_target` and admits only same-repository `develop` as the source.
The active workflow-specific Actions policy `Trusted release source` permits
this event for `.github/workflows/release-source.yml`. The job has empty token
permissions and uses no checkout or external actions. Keep that exception
scoped to the guard. [Issue #123](https://github.com/empowerment-forge/commerce-architect/issues/123)
tracks live release governance acceptance.

### Validation and effects

| Path | Required validation | Build, test and scan images | Publish | Deploy |
| --- | --- | --- | --- | --- |
| Application or operational change | Full `test` on the PR and integrated push. Check affected docs where selected. | Yes | Integrated push publishes both exact-SHA images and records successful development deployment | Railway development on integrated push |
| Documentation-only change | Affected Markdown links and CI tooling tests | Skip | Skip | Skip |
| Verified ancestry synchronization | `test` proves same-repository PR identity, production merge parents, and identical `develop` tree. Integrated push verifies merge topology and tree again. | Skip | Skip | Skip |
| Feature candidate publication | Trusted `develop` dispatch verifies feature branch head, then validates both exact images | Yes | Both `feature-candidate-<sha>` image tags and a digest-pair receipt | Optional separate sandbox operation |
| Application production promotion | `release-validation` checks source, current ancestry, exact head, immutable record digest and images | Skip | Skip | Exact validated digests to Railway production after merge |
| Documentation-only production promotion | Verify cumulative PR contribution, merge tree and links | Skip | Skip | Skip. Retain the existing production images. |

The aggregate `test` job succeeds only when classification succeeds and the
observed outcomes match the selected path. Full validation requires both
image jobs, plus docs checks when selected. The docs path requires docs checks
and skipped image jobs. The ancestry path requires verified topology and tree
identity with the other jobs skipped. Failed or unexpectedly skipped jobs block
integration. Explicit validation dispatches run full checks. Only an exact-SHA
dispatch on `develop` without a feature branch prepares a development release.

Full validation covers frontend tests, lint and compilation, NGINX and
proxy routing, backend pytest against disposable PostgreSQL, Django checks,
migrations, health and Trivy scanning of the deployable pair. See the
[CI workflow](../.github/workflows/ci.yml), [Trivy policy](../trivy.yaml),
[pinned scanner version](../scripts/ci/trivy-version) and
[testing strategy](TESTING_STRATEGY.md).

Only regular eligible Markdown and documentation assets qualify for the
docs path. Documentation inputs include root Markdown, exact `README.md` and
`AGENTS.md` names outside automation paths, and approved assets under `docs/`.
Keep them out of build and runtime inputs. Automation, dependencies, Docker
inputs, migrations, executable or non-regular files, and uncertain comparisons
use full validation. See the [classifier](../scripts/ci/changes.py).

## Git and artifact identity

Arrows point from parent to child. `D′` may include development changes made
while production was deploying. With no concurrent changes, `D′` is `D`.
`S` and `M` both preserve the tree at `D′`.

```mermaid
flowchart LR
    A["A · Previous main"] --> D["D · Approved develop SHA"]
    A --> P["P · Production merge and release tag target"]
    D --> P
    D --> N["D′ · Current develop"]
    N --> S["S · Synchronization candidate"]
    P --> S
    N --> M["M · Protected PR merge on develop"]
    S --> M
```

| Identity | Purpose |
| --- | --- |
| Git commit SHA | Identifies a tree, its parents and commit metadata. `D` and `P` have identical trees and different parents. The same distinction applies to `D′`, `S` and `M`. |
| OCI image digest | Identifies the exact frontend or backend image tested and deployed. Production uses `image@sha256:…`. |
| Immutable promotion record | GHCR tag `<develop-sha>` locates a `commerce-architect-promotion/v1` record. Its manifest digest pins the source SHA, both image digests and successful development deployment evidence. CI refuses to replace a different record under the same SHA. |
| Annotated release tag | Marks the production merge `P` by version after release completion. The review record retains the source SHA, OCI record digest and two image digests. |

An ancestry-only merge changes history while preserving the complete tree.
It produces no images, promotion record or deployment. `develop` may therefore
point to a different SHA from the deployed development source. If concurrent
development has added unreleased application changes by the time synchronization
completes, explicitly prepare and validate the new `develop` tip when those
changes are ready for promotion.

## Automation and authentication

| Boundary | Identity and authority |
| --- | --- |
| Validation | PR and candidate checks use read-only repository or package access where needed. Feature PRs receive no deployment credentials. |
| Publication and hosting | Trusted CI jobs publish to the exact GHCR packages. Separate Railway credentials control development and production. The production credential is used by the promotion job in the GitHub `production` environment, which currently has no additional environment protection rules. |
| Ancestry synchronization | A private GitHub App creates a protected PR and requests a regular merge of its tested head. Existing checks and rules decide whether GitHub accepts the merge. |
| Commerce Architect runtime | Railway runs NGINX, Django and PostgreSQL using application secrets and private service networking. The synchronization App has no Railway or runtime access. |

The synchronization identity must create a PR that starts normal CI and a
merge that emits the normal `develop` push event. PRs created using the
workflow's built-in `GITHUB_TOKEN` require workflow approval and pushes made
with it suppress push-triggered workflows. A repository-scoped GitHub App
lets the ordinary events run without a bypass role. OIDC limits authentication
to the trusted workflow on `main` in the synchronization environment. It yields
short-lived installation tokens without a stored private key or PAT.
[GitHub workflow event behavior](https://docs.github.com/en/actions/concepts/security/github_token)

### Administrator setup for synchronization

1. Install the private organization-owned Commerce Architect Release Sync App
   on this repository only. Grant repository **Contents** and **Pull requests**
   write access and the standard **Metadata** read access. Grant no bypass,
   workflow-write, package-write or Railway permissions.
2. Keep the `release-sync` environment restricted to the `main` branch and
   set its `RELEASE_SYNC_APP_CLIENT_ID` variable to the App's client ID.
3. Keep or configure the exact federation policy for this standalone workflow.

| Claim | Required value |
| --- | --- |
| Issuer | `https://token.actions.githubusercontent.com` |
| Audience | `https://github.com/login/oauth` |
| Repository | `empowerment-forge/commerce-architect` |
| Branch ref | `refs/heads/main` |
| Workflow ref | `empowerment-forge/commerce-architect/.github/workflows/release-synchronization.yml@refs/heads/main` |
| Event | `workflow_run` |
| Environment | `release-sync` |

The standalone workflow uses the same policy for promotion and CI completions.
Keep GitHub's default issuer and the audience used by the pinned
`actions/create-github-app-token` action. After this version is active on
`main`, the former production caller policy
`commerce-architect-release-sync` is obsolete. Retain
`commerce-architect-release-sync-ci` if it matches the table.
[GitHub App workload federation](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app)

A reusable workflow inherits the caller's Actions event context. In v0.3.9,
the merged-event expression and checked-out commit identified `main`, while
the environment evaluated the caller's PR deployment ref. The standalone
`workflow_run` uses the protected default branch for its workflow and code.
Verify both environment admission and installation token issuance in live
runs. The change is operational when this version is on `main` and the
initial and final synchronization runs have passed.

For a federation HTTP 401, compare the claims logged by the pinned token
action with the App's workload federation policy and confirm the environment
variable identifies that App. The v0.3.9
[controlled probe](https://github.com/empowerment-forge/commerce-architect/actions/runs/52405450144)
reached the environment on `main` and received an OIDC token. GitHub rejected
the App authentication exchange. After correcting the policy or client ID,
rerun that probe to verify installation token issuance and the already
integrated no-op. The probe has no production deployment job.

## Release procedures

For the independent maintenance entry checks and isolated rehearsal, see the
[REL-01 verification and cutover runbook](development/design/release-engineering/REL-01_RUNBOOK.md).
The promotion and synchronization procedures below govern releases until the
owner completes the REL-01 cutover.

### Feature candidates for Railway sandbox acceptance

From an authenticated clone, dispatch trusted CI on `develop` with the exact
head SHA of a same-repository feature branch. The workflow validates that SHA
and takes only the image build contexts from the feature commit.

```bash
branch=feature/example
git fetch origin "$branch"
sha=$(git rev-parse FETCH_HEAD)
gh workflow run ci.yml --ref develop -f feature_branch="$branch" -f expected_sha="$sha"
```

Use both `image@sha256:…` references from a successful publication summary
together in a disposable Railway sandbox. Validation failure prevents
publication. A registry failure can leave one tag published. Retry while the
validated archives remain available for three days. The publisher reuses a
matching immutable tag and refuses a conflict. If archives expire and a new
build conflicts, validate a new feature commit. [GitHub CI runs](https://github.com/empowerment-forge/commerce-architect/actions/workflows/ci.yml)

### Development validation

- Integrated application changes automatically run full CI and publish the
  validated pair. The development job deploys the backend before the frontend,
  checks both Railway identities and public routes, and writes the promotion
  record after both services succeed.
- Automatic pushes and explicit preparation share a non-cancelling
  development deployment queue. Before deployment, CI checks freshness and
  newer published evidence. Docs or a verified ancestry-only update can
  preserve an eligible queued candidate. A newer material change requires the
  current eligible head.
- For validation alone, dispatch `gh workflow run ci.yml --ref develop`.
  For explicit preparation, use the preflight in the next section.

### Prepare and promote a release

The existing preparation entry point is [CI → Run workflow](https://github.com/empowerment-forge/commerce-architect/actions/workflows/ci.yml)
on `develop` with `expected_sha` and no `feature_branch`. The owner then
selects the immutable pin and opens the production PR manually. Use Python 3.10+,
Git and [ORAS](https://oras.land/docs/commands/use_oras_cli/) with read access
to the release packages. The preflight reads canonical GitHub refs directly,
ignores local tracking refs, and rechecks the remote tips before reporting
success. It writes neither remote state nor local branch refs.

1. Run `python3 scripts/ci/promotion_preflight.py [FULL_DEVELOP_SHA]` before
   selecting a record or opening a PR. The optional SHA must match current
   `develop`. The command checks current `main` ancestry before querying GHCR.
   Identical trees need no release. A docs-only contribution needs no pin.
   For an application release, it validates the immutable record, completed
   development deployment evidence, and both registry digests, then prints
   the exact PR pin block. Only the trusted development job writes this
   evidence after image validation and deployment verification.
2. If the exact application candidate needs its own record, first check the
   branches and dispatch explicit preparation. Run the normal preflight again
   after the successful `Prepare release <sha>` run.

   ```bash
   sha=$(python3 scripts/ci/promotion_preflight.py --prepare) &&
     gh workflow run ci.yml --ref develop -f expected_sha="$sha"
   ```

3. Complete relevant human acceptance. Open the PR with `base=main` and
   `head=develop`. For an application release, include the output pin block
   verbatim and review the source SHA, record digest and two image digests.
   The owner selects **Create a merge commit** after both required checks pass.
   [New production PR comparison](https://github.com/empowerment-forge/commerce-architect/compare/main...develop?expand=1)
4. The [production workflow](../.github/workflows/production-promotion.yml)
   independently verifies ancestry, PR source, exact head and current record
   digest. A head update or body edit triggers revalidation. If the pinned
   candidate moves, close the PR, rerun preflight, and review a fresh pin in a
   new PR. The closed event checks the merged commit's identity and parents.
   Application promotion pulls the reviewed record by manifest digest and
   deploys the exact backend and frontend digests without building. Docs-only
   promotion verifies documentation and retains production's deployed images.

`--prepare` checks the current branches and reports the exact application
candidate SHA before dispatch. The normal preflight verifies deployment
evidence and is the gate before selecting a pin or opening a PR. An
ancestry-only CI run cannot satisfy that evidence check. Changes to the
synchronization workflow or its scripts classify as operational. Integrating
them into `develop` runs the existing full CI and development publication
and deployment. Activating them on `main` requires a planned, owner-approved
application promotion with its reviewed immutable pin.

### Synchronize production history back to development

1. In [Production promotion](https://github.com/empowerment-forge/commerce-architect/actions/workflows/production-promotion.yml),
   verify the completed merged run for the production PR. For application
   releases, the production job must deploy both pinned digests and pass
   identity, health and route checks. For docs-only releases, the release
   policy must verify the merged tree and documentation and skip deployment.
2. The [synchronization workflow](../.github/workflows/release-synchronization.yml)
   handles the completion on `main`. Its read-only job validates the
   registered upstream workflow, repository, event, run attempt, exact
   merged PR and Git parents, and relevant successful jobs. The App job
   opens or reuses a deterministic synchronization PR. Its output names
   the pending PR while the required `test` check runs.
3. Completion of that PR's CI starts a second synchronization run on
   `main`. It verifies CI for the exact head, the App authorship and
   preserved tree, then requests a regular merge through GitHub's
   protection rules. A success log records the merge SHA and verified
   ancestry. An already integrated release succeeds without another PR.
   Keep the next production PR closed until this completes. If `develop`
   advances, strict checks protect the merge and the App prepares a new
   candidate against the current tip.

On the integrated `develop` push, open the `classify` job in CI and check
for `ancestry validation` with identical tree evidence. The aggregate
`test` must pass. Both image jobs, candidate publication and development
deployment must be skipped. No new GHCR tags or promotion record are
expected for the integrated SHA.

For deployed image identities, open the active backend and frontend
deployments in the Railway environment, or list deployments with
`railway deployment list --project PROJECT_ID --environment ENVIRONMENT_ID --service SERVICE_ID --json`.
Check the current successful deployment IDs and the `meta.image` digest
references against the reviewed record pulled with
`oras pull ghcr.io/empowerment-forge/commerce-architect-promotion-records@RECORD_DIGEST`.
Use the completed promotion run's route and identity verification and the
[live production health route](https://commerce.empowerment-forge.com/health/)
to confirm service health.

After the synchronization PR merges, verify using an authenticated clone of
the canonical repository. The count must be `0 N` with zero on the left.

```bash
git fetch origin main develop &&
  git merge-base --is-ancestor origin/main origin/develop &&
  git rev-list --left-right --count origin/main...origin/develop
```

### Failure recovery

| Failure | Recovery |
| --- | --- |
| Synchronization failed after successful promotion | Resolve the blocker and rerun the standalone **Release synchronization** run using `gh run rerun SYNC_RUN_ID`. If the PR's CI failed, resolve the cause and rerun the entire CI run for the exact PR head. Use the protected manual procedure below if the standalone run is missing or its upstream attempt is no longer current. |
| Missing ancestry before promotion | Complete synchronization or protected manual recovery, then verify both refs before retrying preflight. |
| Development deployment interrupted | Inspect both Railway services and migration state. Resolve pending operations. Rerun failed jobs if the candidate and archives are eligible, or prepare current `develop`. If editing to the same digest leaves a failed deployment untouched, redeploy that exact digest in Railway development after checking migration state, then retry preparation. |
| Production deployment failed | Resolve the Railway failure and rerun the original merged promotion as an authorized production operation to verify the approved digests and start synchronization. A docs-only merge does not clear an earlier deployment failure. |
| Rollback required | Check schema compatibility and use the recorded last known-good digests. An image rollback does not undo migrations. Prefer a forward fix when compatibility is uncertain. |

To recover manually, first verify the production deployment evidence, current
branch tips and the exact reviewed tree. Resolve open production or
synchronization PRs before creating a candidate. From the current
`origin/develop`, create a branch such as `recovery/RELEASE-ancestry` outside
the App's `release-sync/**` namespace. Merge current `origin/main` with
`--no-ff` and preserve the full current development tree, including any
concurrent changes. Verify the candidate has parents `[develop, main]` in
that order and the exact original development tree. Open a PR to `develop`,
wait for its required `test` check, and select **Create a merge commit**.
If `develop` advances, rebuild the candidate from the new tip and revalidate.
The manual PR uses normal validation, which can build both images. The
verified ancestry-only integrated push skips publication and deployment.
Rerun or recover synchronization independently of the production workflow.

The [OP-03 production release](https://github.com/empowerment-forge/commerce-architect/pull/174)
records the cleanup rollback pair for source `7b4875fd57b70c880fc7e6d7e5c6280ad8140c77`.
For that rollback, retain current runtime settings, the migration-only hook,
and the existing database. Verify the persisted primary association and public
storefront state after deployment.

## Runtime and provisioning

The maintained Railway project hosts development and production in separate
environments. [Railway project](https://railway.com/project/3ee1b9eb-3197-4b93-9ddd-de9e3f09c433) ·
[Development storefront](https://dev-commerce.empowerment-forge.com) ·
[Production storefront](https://commerce.empowerment-forge.com)

```mermaid
flowchart LR
    Browser -->|"HTTPS same origin"| Web["NGINX and React SPA"]
    Web -->|"Private API, admin, static and health proxy"| API["Gunicorn and Django"]
    API -->|"Private connection"| DB["Persistent PostgreSQL 16"]
    API -. "Optional catalog media" .-> Media["Bucket-scoped S3 storage"]
    API -. "Invitation and account mail" .-> Mail["Private delivery backend"]
```

| Tier | Contract |
| --- | --- |
| Frontend | [Dockerfile](../frontend/Dockerfile) builds locked dependencies under Node 24. NGINX serves compiled assets and SPA fallback. It rejects dotfile requests, uses relative redirects for bare proxy prefixes, and needs a listener port and privately reachable backend host and port. |
| Backend | [Dockerfile](../backend/Dockerfile) collects static assets, runs as non-root and starts Gunicorn. WhiteNoise serves versioned static files. |
| Database | Use privately networked, persistent PostgreSQL 16 with environment-specific runtime credentials. [Local Compose setup](DOCKER_SETUP.md) |

### Backend

Set Railway's backend pre-deploy command to `python manage.py migrate --noinput`
in development and production. A migration failure must prevent activation.
Use `/health/` as the backend gate. It returns 503 when PostgreSQL is
unreachable. Fresh databases start uninitialized. Existing installations use
the primary Organization stored in `InstallationConfiguration`.
[OP-03 rollout](development/design/operator-experience/requirements/OP-03.md#railway-rollout)

Set `COMMERCE_ENV=production`, disable debug, and configure Django secrets,
allowed hosts, trusted HTTPS origins, database credentials, authentication
policy, public frontend URL and trusted-proxy behavior. Share the browser
origin for web and API. A different origin needs an explicit CORS, CSRF,
cookie and ingress review. Configure a private email delivery backend and
non-local sender. For SMTP use `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD`, TLS/SSL mode, timeout and `DEFAULT_FROM_EMAIL`.
[Environment configuration](development/design/Environment_Configuration.md)

### Catalog media

For hosted media, set `MEDIA_STORAGE_BACKEND=s3`. Supply
`MEDIA_S3_ENDPOINT_URL`, `MEDIA_S3_BUCKET`, `MEDIA_S3_REGION`,
`MEDIA_S3_ACCESS_KEY_ID`, `MEDIA_S3_SECRET_ACCESS_KEY`,
`MEDIA_S3_STORAGE_CLASS` and `MEDIA_PUBLIC_BASE_URL`. Isolate buckets,
credentials and origins per environment. Grant bucket-scoped object access
to the backend only.

Serve immutable `sha256/<digest>` objects with canonical content type, inline
disposition, HTTPS with TLS 1.2 or newer, `nosniff`, and
`public, max-age=31536000, immutable` for successful extension-free objects.
Preserve bytes. Disable public mutation, listing and negative caching.

### Deployment sequence

Provision private backend and database routes, an HTTPS domain, distinct
runtime secrets, a controlled OCI registry, readiness gates and a bootstrap
policy. Build, validate and publish the approved images, record their digests,
deploy the backend with migrations, verify database health, deploy the
frontend and verify DNS, HTTPS, image identities and [acceptance](#deployment-acceptance).
Development, sandbox and production use separate configuration, credentials,
data, domains and approvals.

### Bootstrap a new installation

Run `python manage.py bootstrap_installation` from the installed backend
after migrations against a verified fresh database. For Compose, run
`docker compose exec web python manage.py bootstrap_installation`. Use the
exact installed backend image and runtime settings. Keep registration and
other database writers inaccessible until bootstrap commits. Confirm the
frontend base URL and private delivery backend first. The console mailer is
rejected. The installation supervisor holds the dedicated technical password.

For unattended mode, stream one password line from an approved secret reader.

```sh
read_bootstrap_secret | python manage.py bootstrap_installation --no-input \
  --organization-name 'Example Shop' --technical-username 'technical-admin' \
  --owner-email 'owner@example.com'
```

Use `docker compose exec -T web python manage.py` in the Compose pipeline.
Keep passwords out of arguments, unprotected files, logs and tracing. A
matching retry reads no password and sends no additional mail.

The recipient follows the private email link, registers or signs in with the
matching verified email, and explicitly accepts ownership. After acceptance,
verify access to `/manage/` and **Not configured** for Product Commerce.

- Use `bootstrap_installation --status` for private machine-readable status.
  Exit `0` means success, `1` operational failure, `2` invalid input, `3`
  conflict or cooldown, and `4` an invitation needing attention.
- Invitations expire after seven days. When delivery is unknown, check the
  inbox before reissuing. After the 60-second cooldown, use
  `--reissue --invitation-version VERSION`. To correct the address before
  acceptance, use `--correct-recipient --invitation-version VERSION --owner-email NEW_ADDRESS`.
  Use the current version from status. Both operations invalidate the old link.
- Disable capture of invitation POST bodies. Keep links and mail bodies
  out of logs and acceptance evidence. Use a disposable database and private
  pause-capable test relay for interruption scenarios.
  [Bootstrap failure and sandbox verification](development/design/operator-experience/requirements/OP-03-BOOTSTRAP.md#independent-railway-acceptance)

### Railway sandbox reset and verified bootstrap

Tools on `PATH` include Bash, Python 3.10+, curl, GitHub CLI, ORAS, Railway CLI
and SSH. Authenticate for read access to GitHub Actions artifacts, GHCR, exact
Railway resources and SSH to the target services. Establish Railway host-key
trust before unattended use. Use checksum-verified tooling.
[GitHub CLI](https://cli.github.com/) · [Railway CLI and SSH](https://docs.railway.com/cli/ssh) · [ORAS releases](https://github.com/oras-project/oras/releases)

From the repository root, create the private configuration only when the
file does not already exist.

```sh
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/commerce-architect"
(umask 077 && mkdir -p "$config_dir")
install -m 0600 scripts/railway-sandbox-reset.example.json "$config_dir/railway-sandbox-reset.json"
install -m 0600 scripts/railway-bootstrap.example.json "$config_dir/railway-bootstrap.json"
"${EDITOR:-vi}" "$config_dir/railway-sandbox-reset.json" "$config_dir/railway-bootstrap.json"
```

Use the [reset schema example](../scripts/railway-sandbox-reset.example.json)
and [bootstrap schema example](../scripts/railway-bootstrap.example.json).
Fill in exact project, environment and service UUIDs and names, database and
owner fields, HTTPS public origin and trusted image packages. Copy the
**Service ID** rather than the instance ID. Use an absolute
`XDG_CONFIG_HOME` or `--config /path/to/private.json`. Keep files outside the
repository with caller ownership and mode `0600`. Keep provider tokens and
runtime secrets in their approved stores.

| Action | Procedure |
| --- | --- |
| Verify a disposable reset | `./scripts/railway-sandbox-reset.sh --dry-run "$sha"`. Use the full published feature SHA. Dry run checks the exact sandbox, private service bindings, migration hook, health and database identity. |
| Reset a disposable sandbox | `./scripts/railway-sandbox-reset.sh "$sha"`. Authorize the destructive operation and type the terminal confirmation for the hostname and environment UUID. Reset stops frontend and backend, recreates only the chosen application database, rotates the sandbox backend Django secret and redeploys the verified digest pair. |
| Verify bootstrap target | `./scripts/railway-bootstrap.sh --dry-run "$sha"`. For released images also pass `--promotion-record sha256:…` to every bootstrap invocation. Supply the source SHA and immutable record digest from the approved pin. |
| Initialize verified target | `read_bootstrap_secret \| ./scripts/railway-bootstrap.sh "$sha"`. Use a private secret reader and keep shell tracing off. The utility verifies the remote target before reading stdin. |
| Verify a matching retry | `./scripts/railway-bootstrap.sh "$sha" </dev/null`. Check pending and accepted ownership status and that only the original invitation was sent. |

The reset utility accepts only an explicitly disposable sandbox with
the exact private topology. It relies on successful trusted feature
publication evidence for both registry digests. It accepts the publication
receipt or qualifying historical evidence. A missing or partial pair requires
revalidation. Bootstrap verifies the already-deployed images, runtime topology,
public health, migrations and Django command state. It accepts feature
publication evidence or the reviewed release record by digest.

If reset stops mid-operation, inspect both Railway deployments and database
state, resolve pending operations and active PostgreSQL connections, and run
another dry run. A confirmed retry recreates the application database again
and erases data entered since the previous reset. For uncertain bootstrap
delivery, check status and the inbox, then follow versioned invitation recovery.

## Deployment acceptance

| Request | Expected result |
| --- | --- |
| `GET /` and `GET /a-client-route` | 200 and React shell. Verify SPA routing. |
| `GET /manage/` | 200 SPA shell. Uninitialized shows **This site is currently being prepared.** without sign-in. Initialized, including pending first Owner, presents operator sign-in when signed out. An eligible signed-in operator enters Management. |
| `GET /api/installation/description/` and `GET /api/products/` | Active and visible `200/200`. Active and hidden `200/404`. Inactive `200/503`. Uninitialized `503/503` with `installation_uninitialized`. Pending first Owner `200/404` with `setup_pending: true` and empty description sections. Both endpoints send `Cache-Control: private, no-store`. `/api/storefront/description/` is the temporary description alias. |
| `GET /api/auth/me/` without credentials | 401 |
| `GET /api/` | 404 |
| `GET /admin/` | 302 to login |
| `GET /static/admin/css/base.css` | 200 |
| `GET /health/` through the proxy and direct backend readiness | 200 with database status `ok`. Unavailable PostgreSQL yields 503 and `unreachable`. |
| Bare `/api`, `/admin`, `/static` and `/health` | 308 to the matching relative trailing-slash path. |

With media enabled, verify authenticated origin readback and public GET/HEAD
using a harmless known object. Check bytes, MIME, immutable headers and
`nosniff`, successful cache reuse, uncached 404 responses, nonlisting root and
blocked public PUT/POST/DELETE. Keep the smoke object in the immutable corpus.
Verify relevant operator, authentication and email journeys independently of
the route checks. [Validation standards](VALIDATION_STANDARDS.md)

## Operational requirements

Keep runtime secrets out of images, repositories, logs and frontend-exposed
`VITE_` variables. Scope and rotate secrets and deployment credentials
separately. Maintain private procedures for access review, monitoring and
incident ownership, migration and rollback, superuser administration, DNS
and TLS, trusted proxy, CSP and HSTS, capacity and data retention. Set backup
retention and RPO/RTO. Test recovery in an isolated restore before relying on
hosted data for live commerce.

## Release completion checklist

- [ ] Record the production merge SHA, reviewed develop source, promotion
  record digest and both expected image digests. For a docs-only release,
  record the retained production image identities.
- [ ] Verify successful Railway deployments and matching running image digests
  for both services. Confirm migrations, database health, proxy routes and
  relevant user journeys.
- [ ] Verify the protected synchronization PR merged successfully and the
  ancestry-only check proved the develop tree was preserved.
- [ ] Fetch current branches, confirm `git merge-base --is-ancestor origin/main origin/develop`
  succeeds, and confirm zero commits exclusive to `main`. This is required
  before declaring completion or tagging.
- [ ] For a versioned application release, create an annotated tag on the
  verified **production merge SHA**, then push only that tag. Docs-only
  releases require synchronization and do not create application release tags.

```bash
version=vX.Y.Z
release_sha=FULL_PRODUCTION_MERGE_SHA
git tag -a "$version" "$release_sha" -m "Commerce Architect $version"
git push origin "refs/tags/$version"
```
