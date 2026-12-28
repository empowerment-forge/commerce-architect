# Build and Deployment Contract

This is the canonical provider-neutral contract for building, configuring,
deploying, and operating Commerce Architect. It defines what a deployment must
provide; each adopter owns the provider-specific implementation and runbook.

Commerce Architect can run on any platform that supports OCI containers,
persistent PostgreSQL, private service networking, HTTPS ingress, runtime
secrets, migrations, and health checks.

## Runtime topology

```text
Browser
  │ HTTPS
  ▼
Frontend: NGINX + built React assets
  ├── /             SPA and fallback
  ├── /api/         proxy to Django
  ├── /admin/       proxy to Django
  └── /static/      proxy to Django/WhiteNoise
                          │
                          ▼
                   Backend: Gunicorn + Django/DRF
                          │
                          ▼
                   Private persistent PostgreSQL
```

The browser-facing frontend and API are expected to share an HTTPS origin. A
different-origin deployment requires a deliberate CORS, CSRF, cookie, and
trusted-proxy review.

## Production artifacts

### Frontend

`frontend/Dockerfile` uses Node 24 to install locked dependencies, run Vitest
and ESLint, and build the TypeScript/Vite application. The runtime image contains
only the built assets and reviewed NGINX configuration; it does not run Vite.

NGINX serves the SPA and proxies `/api/`, `/admin/`, and `/static/` to the
backend. Dotfile requests are rejected before SPA fallback. Bare proxy prefixes
use relative redirects so internal hostnames, schemes, and ports do not appear
in public `Location` headers.

The hosting platform must supply the listener port and a privately reachable
backend host and port through runtime configuration.

### Backend

`backend/Dockerfile` installs Python dependencies, runs `collectstatic`, switches
to a non-root user, and launches Gunicorn. WhiteNoise serves compressed,
manifest-versioned Django static assets.

Every release must run `python manage.py migrate --noinput` before activating
the new backend. Migration failure must prevent activation. `GET /health/`
returns 503 when PostgreSQL is unavailable and should gate backend readiness.

Set the Railway backend pre-deploy command to `python manage.py migrate --noinput`
in both development and production. Existing installations use the primary
Organization stored in `InstallationConfiguration`. Fresh databases apply the
schema and start uninitialized. The completed one-time conversion is recorded
in the [OP-03 design](development/design/operator-experience/requirements/OP-03.md#railway-rollout).

### Database

PostgreSQL 16 is required. Hosted data must use persistent storage and private
network access; database credentials must be supplied at runtime. Local Compose
state is separate and documented in [DOCKER_SETUP.md](DOCKER_SETUP.md).

## Environment contract

A production-mode backend uses `COMMERCE_ENV=production`, disables debug, and
requires environment-specific values for:

- Django secret, allowed hosts, and trusted HTTPS origins;
- PostgreSQL host, port, name, user, and password;
- frontend public base URL and authentication policy;
- secure-proxy behavior appropriate to the actual ingress topology;
- a delivery-capable email backend and non-local sender.

When SMTP is selected, configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD`, TLS/SSL mode, timeout, and `DEFAULT_FROM_EMAIL`. The application
uses Django's provider-neutral mail interface and has no provider SDK dependency.
Provider credentials must never use a frontend-exposed `VITE_` variable.

Secret values belong in the hosting platform's secret store or another approved
secret manager. Do not bake them into images, commit them, print them in logs, or
copy rendered values into documentation.

### Catalog media

Hosted backends that enable catalog media set `MEDIA_STORAGE_BACKEND=s3` and
provide environment-specific values for `MEDIA_S3_ENDPOINT_URL`,
`MEDIA_S3_BUCKET`, `MEDIA_S3_REGION`, `MEDIA_S3_ACCESS_KEY_ID`,
`MEDIA_S3_SECRET_ACCESS_KEY`, `MEDIA_S3_STORAGE_CLASS`, and
`MEDIA_PUBLIC_BASE_URL`. Credentials are backend-only, bucket-scoped object
credentials; frontend builds and pull-request jobs receive none of them.

The object store and public delivery layer must preserve immutable
`sha256/<digest>` objects and their canonical content type, inline disposition,
and `public, max-age=31536000, immutable` cache policy. Public delivery requires
HTTPS with minimum TLS 1.2, `X-Content-Type-Options: nosniff`, explicit caching
of successful extension-free objects, no negative caching, no content-changing
transformation, no object listing, and no public mutation. Development and
production use distinct buckets, credentials, and public origins.

## Provisioning requirements

A new environment must provide:

1. One persistent PostgreSQL database with no unnecessary public exposure.
2. One backend service and one frontend service built from the reviewed OCI
   images.
3. Private frontend-to-backend and backend-to-database connectivity.
4. An HTTPS public domain for the frontend, with certificate and DNS ownership
   recorded by the operator.
5. Environment-unique secrets and explicit production security settings.
6. Backend migration and database-aware health gates.
7. Frontend health checking and backend proxy configuration.
8. A controlled image registry and deployment identity, preferably immutable
   image digests.
9. An approved bootstrap-data policy. Migrations do not seed products or create
   privileged users.

Provisioning is reproducible only when another authorized operator can build the
images, supply approved configuration, deploy the three runtime tiers, and pass
the acceptance checks without undocumented provider knowledge.

## Bootstrap a new installation

Use the backend `bootstrap_installation` command after migrating a fresh
PostgreSQL database. Run it once from the installed source checkout or from a
one-off container using the exact backend image and the installation's runtime
settings. Keep public registration and other writers inaccessible until the
initial transaction commits. Confirm the database target, frontend base URL and
private email delivery before initialization. Django Admin, persistent media
storage, Stripe and business capabilities are optional for this workflow.

From the source backend directory, run `python manage.py bootstrap_installation`.
For Compose, run `docker compose exec web python manage.py bootstrap_installation`
against the intended installation. A standalone container can run the same
command with its normal database network and settings. In interactive mode,
supply the Organization name, technical username and intended first Owner email.
Enter the dedicated technical password twice at the hidden prompts. The
installation supervisor holds that password.

For unattended source execution, stream a single password line from the
approved secret source to stdin. The following example assumes
`read_bootstrap_secret` is the installation supervisor's approved private
secret reader.

```sh
read_bootstrap_secret | python manage.py bootstrap_installation --no-input \
  --organization-name 'Example Shop' --technical-username 'technical-admin' \
  --owner-email 'owner@example.com'
```

For Compose, replace `python manage.py` with
`docker compose exec -T web python manage.py` in that pipeline. Use stdin without
a TTY for other container runners too. Keep the password out of arguments,
service variables, files that are not protected as secrets and shell tracing.
A matching retry reads no password and does not send another invitation.

An ordinary rerun reports the current Organization, technical administrator
and pending invitation or current ownership without prompting or sending mail.
Keep that output private. For machine-readable status, use
`python manage.py bootstrap_installation --status`.

The invited recipient opens the email link, chooses a username and password
and explicitly accepts ownership. The link verifies the invited address when the
new account and Owner membership are created. The authenticated Owner goes
directly to `/manage`. An existing account signs in with its verified matching
email before accepting. Reopen the original email if a reload or separate
verification tab loses the in-memory link. Verify the Organization is available
in Management and Product Commerce is **Not configured**.

| Exit status | Meaning |
| --- | --- |
| `0` | Completed command or read-only status. A pending invitation with submitted mail still awaits Owner acceptance. |
| `1` | Operational failure. Check the database, migrations or mail configuration and read status before retrying. |
| `2` | Invalid or missing input. Correct the arguments or password source. |
| `3` | Conflict, existing installation, or invitation cooldown. Use status to confirm the current state. |
| `4` | The committed invitation requires attention. Check delivery, expiry and issuing authority. |

The invitation expires after seven days. If mail delivery is failed or unknown,
check the intended inbox and correct the mail setup. A still-valid link may
have arrived. If reissue is needed, copy the current `invitation_version` from
status and run `bootstrap_installation --reissue --invitation-version VERSION`
through the same backend command. Wait at least 60 seconds from the last
issuance. Reissue invalidates the prior link and sends to the same address.
Before acceptance, a supervisor can instead use
`bootstrap_installation --correct-recipient --invitation-version VERSION --owner-email NEW_ADDRESS`.
Correction invalidates the previous link and records an audit event. An
inactive or demoted issuing technical account cannot issue a replacement or
authorize acceptance. Bootstrap offers no installation reset or ownership
replacement operation.

The default local console mailer displays links and is rejected by this
command. Use a private delivery backend or an isolated SMTP test inbox for
disposable installations. Disable capture of the invitation POST body in
proxy and application monitoring. Keep invitation links and mail bodies out
of logs and acceptance evidence.

See the [OP-03 bootstrap packet](development/design/operator-experience/requirements/OP-03-BOOTSTRAP.md)
for the acceptance checklist and recovery boundaries.

### Verify interrupted bootstrap in a sandbox

Use an explicitly identified disposable PostgreSQL database and a private
test relay that can pause SMTP submission. Start from a fresh migrated database
for each interruption and run bootstrap as a one-off process.

1. To interrupt before commit, hold a sandbox-only PostgreSQL `SHARE` table
   lock on `auth_user` in a separate transaction. Start bootstrap and confirm the
   intended connection is waiting to write. Cancel that blocked statement in
   the sandbox, let the command exit, and release the lock. Verify an
   uninitialized status and an empty inbox before retrying.
2. To interrupt after commit and before submission, pause the relay before it
   accepts the message. Confirm bootstrap status shows pending with unknown
   delivery, then stop the one-off process. Verify retry leaves the installation
   intact and use explicit reissue after the cooldown.
3. To interrupt after submission and before its delivery record, pause the
   relay before its final SMTP acknowledgement. After confirming that the
   installation committed, hold a sandbox-only `SHARE` table lock on
   `organizations_firstownerinvitation`. Release the SMTP acknowledgement,
   confirm the delivery update is blocked, cancel that statement, and release
   the lock. Verify the link reached the inbox and delivery status is
   unknown. Accept that link, or reissue and confirm the old link is rejected.

Record redacted status and row counts for each case. Keep credentials and SMTP
message bodies out of the evidence. Follow the packet's reset and rebuild steps
only for the identified sandbox resources.

## CI and artifact validation

| Event | Validation | Publication and development |
| --- | --- | --- |
| Pull request to `develop` | Documentation checks or full application checks. Mixed changes also check affected documentation. | Validation only |
| Documentation-only push to `develop` | Documentation checks | Repository HEAD advances independently of the deployed source SHA |
| Verified production ancestry PR and merge into `develop` | Exact tree and merge-parent checks through required `test` | Repository history advances with the same application tree and deployed images |
| Full-validation push to `develop` | Application checks and any affected documentation checks | Publish and deploy the paired images, verify development, and record the source SHA |
| Dispatch CI without inputs | Full application checks | Validation only |
| Dispatch CI for a feature artifact | Full application checks on the explicit SHA | Publish the feature backend digest |
| Dispatch CI on `develop` with `expected_sha` | Full application checks on the explicit SHA | Prepare a release in development |
| Documentation-only PR from `develop` to `main` | Classify the cumulative change and validate affected documentation | Manual owner merge advances repository history only |
| Other PR from `develop` to `main` | Validate the exact-SHA artifact pin | Manual owner merge starts promotion of the pinned digests |

Full validation builds the frontend for its image job and again for backend
proxy integration. It runs frontend tests, lint and compilation in the build,
checks NGINX and routing, runs pytest and Django migration and health checks
against disposable PostgreSQL, and scans the deployable pair with Trivy for
fixable HIGH and CRITICAL vulnerabilities. CI builds refresh the base images
and bypass cached OS-upgrade layers. CI and the
[local Podman refresh](DOCKER_SETUP.md#local-container-security-maintenance)
use the same [Trivy policy](../trivy.yaml) and
[scanner version](../scripts/ci/trivy-version). Deployment uses the validated
images by digest.

### Documentation convention

Eligible paths are regular, non-executable root Markdown, exact `README.md` and
`AGENTS.md` names outside protected automation paths, and Markdown, PNG,
JPEG, GIF, WebP, AVIF, SVG, PDF, Draw.io and Mermaid files under `docs/`.
Empty `.gitkeep` placeholders under `docs/` are also eligible. The backend
and frontend Docker contexts exclude the exact README and AGENTS names at
every depth. In particular, the frontend `LICENSE` remains a separate
application input. Never consume eligible documentation as an image build
input, runtime asset, or executable configuration. Move a file to an
application or operational path if it needs to be consumed there.

Changes under `.github/` or `scripts/`, Dockerfiles and ignore rules, dependency
files, migrations, executable or non-regular entries, and unknown files
select full validation. Git comparison uncertainty also selects full
validation. The required `test` check enforces the selected job outcomes on
PRs. See [Testing Strategy](TESTING_STRATEGY.md) for the link-check rules.

### Prepare a release

After fetching the intended `develop` head, review its full 40-character SHA.
In GitHub Actions, open **CI → Run workflow**, select `develop`, leave feature
publication disabled, and set `expected_sha` to that SHA. From an authenticated
clone of the repository, the equivalent is:

```bash
git fetch origin develop
sha=$(git rev-parse origin/develop)
gh workflow run ci.yml --ref develop -f expected_sha="$sha"
```

The run is named **Prepare release** followed by the source SHA. The workflow
checks that the input matches the dispatched commit and that the commit is
still the current `develop` head before deployment. If `develop` advances,
explicitly select the new head for a new run. Once the selected pair is
published, deployed, and verified, use the source and record digest from the
deployment summary as the release PR pin. A previously prepared SHA may
reuse its exact images and record after validation. Verify the release PR
still points to the intended SHA, and complete relevant human acceptance
before authorizing production.

### Feature candidates for Railway sandbox acceptance

Run the existing CI workflow from `develop` with a same-repository feature
branch and its full commit SHA. The classifier checks that the SHA is the
branch head. The workflow and security policy come from the dispatched
`develop` commit. The image build contexts come from the pinned feature commit.

```bash
branch=feature/example
git fetch origin "$branch"
sha=$(git rev-parse FETCH_HEAD)
gh workflow run ci.yml --ref develop -f feature_branch="$branch" -f expected_sha="$sha"
```

CI exports each tested and scanned image as an archive retained for three days.
The publication job checks the loaded image IDs and uses package-write access to
publish to the backend and frontend GHCR packages under
`feature-candidate-<full-commit-sha>`. After both registry digests are verified,
the publication job summary lists two `image@sha256:…` references. Use those
references together when configuring the backend and frontend in an existing
Railway sandbox.

A failed validation prevents publication. A registry failure can leave one tag
published. Wait for a successful publication summary containing both digests
before installing the pair. Use **Re-run failed jobs** while the original
archives are retained. Existing tags are reused only when they resolve to the
validated image content. A conflict fails publication and preserves the
existing tag. If the archives have expired and a fresh build differs from a
published image, dispatch a new feature commit.

Feature candidates are for pre-merge sandbox acceptance. Integrated release
candidates come from `develop` and require the coordinated development
deployment, smoke checks, and promotion record described below.

### Railway utility prerequisites

On Forge, put Bash, Python 3.10 or later, curl, GitHub CLI (`gh`), ORAS,
Railway CLI and OpenSSH (`ssh`) on `PATH`. Install Bash, Python, curl and
OpenSSH from your OS package manager. Install [GitHub CLI](https://cli.github.com/)
and [Railway CLI](https://docs.railway.com/cli) using their platform instructions.
The utilities list missing executables together. Authenticate `gh` for read
access to the publication repository and its Actions artifacts. Authenticate
ORAS for GHCR read access if the packages are private. Authenticate the
Railway CLI with an account that can read the exact project, environment,
variables and deployments and SSH to the relevant service. Register an SSH
key with Railway, load it into your SSH agent if required, and establish
trust in the Railway SSH host key before running unattended. The CLI and
live piped SSH transport were verified with Railway CLI 5.91.2.
[Railway SSH](https://docs.railway.com/cli/ssh)

Install ORAS 1.5.0 on Linux AMD64 with the exact published archive checksum.

```bash
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  cd "$tmp"
  archive=oras_1.5.0_linux_amd64.tar.gz
  curl -fsSLO "https://github.com/oras-project/oras/releases/download/v1.5.0/$archive"
  printf '%s  %s\n' a3f9600ede822fa0eacc1160cb27243c1253f62cf2ddada7bebe203c551e6bb6 "$archive" |
    sha256sum --check --strict
  tar -xzf "$archive" oras
  mkdir -p "$HOME/.local/bin"
  install -m 0755 oras "$HOME/.local/bin/oras"
)
export PATH="$HOME/.local/bin:$PATH"
oras version
```

[ORAS v1.5.0 release and published checksums](https://github.com/oras-project/oras/releases/tag/v1.5.0)

### Private Railway utility configuration

Select the intended environment in the Railway dashboard and open each service
there. Copy UUIDs from the URL
`https://railway.com/project/PROJECT_UUID/service/SERVICE_UUID?environmentId=ENVIRONMENT_UUID`.
Use **Copy Service ID** in the command palette if needed. **Copy Service
Instance ID** returns a different ID. If the URL omits `environmentId`, list
environment IDs and names for the project and use the ID for the exact name.

```sh
railway api 'query($id: String!) { project(id:$id) { name environments { edges { node { id name } } } services { edges { node { id name } } } } }' \
  --variables '{"id":"PROJECT_UUID"}'
```

From the repository root, create the needed private file with restrictive
permissions. Skip the corresponding `install` command if you already have
that file.

```sh
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/commerce-architect"
(umask 077 && mkdir -p "$config_dir")
install -m 0600 scripts/railway-sandbox-reset.example.json "$config_dir/railway-sandbox-reset.json"
install -m 0600 scripts/railway-bootstrap.example.json "$config_dir/railway-bootstrap.json"
"${EDITOR:-vi}" "$config_dir/railway-sandbox-reset.json" "$config_dir/railway-bootstrap.json"
```

Replace every placeholder. Use absolute `XDG_CONFIG_HOME` or pass `--config`
with the path to a different external JSON file. Keep real configuration,
credentials and provider tokens outside the repository. Bootstrap requires
the config to be owned by the caller with no group or other permissions.

### Reset a disposable Railway acceptance sandbox

Copy the [generic JSON example](../scripts/railway-sandbox-reset.example.json)
outside this repository and replace every placeholder with values for your
installation. The default path is
`${XDG_CONFIG_HOME:-$HOME/.config}/commerce-architect/railway-sandbox-reset.json`.
Use `--config` for another external file. The format has these required fields.

| Field | Value |
| --- | --- |
| `disposable_sandbox` | JSON boolean `true` for a disposable installation. |
| `project_id`, `environment` | Exact Railway project UUID and environment `id` and `name`. The name must include `sandbox` as a word and exclude development and production labels. |
| `services` | Exact `id` and `name` for each `backend`, `frontend`, and `postgres` service. |
| `database` | Application `name`, a different `maintenance_database`, and the `username` that owns the application database and can recreate it over Railway SSH. Use simple lowercase SQL identifiers. |
| `public_url` | The HTTPS origin of the sandbox frontend's Railway custom domain, with no path or port. |
| `publication` | `github_repository` in owner/repository form, plus the untagged `backend_image` and `frontend_image` GHCR package names. Use the repository and packages from the feature-pair publication workflow. |

Keep tokens, database passwords, Django secret keys, and mail credentials in
their existing authorized tools and secret stores. The configuration accepts
only the fields above, including within nested objects.

Run from the repository root with the full source SHA of a published feature
candidate that serves `/api/installation/description/`.

```sh
./scripts/railway-sandbox-reset.sh --dry-run <full-commit-sha>
./scripts/railway-sandbox-reset.sh <full-commit-sha>
./scripts/railway-sandbox-reset.sh --config /path/to/sandbox.json --dry-run <full-commit-sha>
```

Reset also requires SSH access to the pinned PostgreSQL service. It uses the
PostgreSQL client already installed there and local temporary space for the
publication receipt.

The feature publication job writes a compact Actions receipt after verifying
both commit-specific GHCR tags. The utility requires a successful publication
job from the manually dispatched `develop` workflow and checks the receipt's
SHA, digest pins and validated image IDs against both GHCR manifests. For a
Buildx index, it verifies the single Linux/AMD64 runtime manifest and keeps
the top-level digest for deployment. For a candidate published before receipts,
the validation artifact metadata must identify the same successful run and
the trusted publication step log must identify both exact GHCR digests. If
the record has expired or lacks digest evidence, revalidate and republish
through the feature workflow. The utility rejects an unverified tag or a
partial pair.

Dry run reads GitHub, GHCR, Railway settings and database identity using
SSH. It performs no mutations. The destructive run repeats preflight and
requires typing the displayed confirmation at a terminal, including the
configured public hostname and environment UUID. It verifies the configured
project, environment and service identities, the public domain association,
private bindings, and the backend migration hook and health check. The
external file supplies every target, irrespective of the current Railway
CLI link.
The utility removes the frontend deployment first and then the backend. It
verifies both are offline before recreating only the configured application
database with its verified owner. PostgreSQL refuses the drop if a connection remains.
The script verifies an empty database, rotates only the sandbox backend Django
secret, deploys the backend by digest, and waits for Railway's `/health/` check
before deploying the frontend by digest. Final checks use the public HTTPS
origin and require a healthy database and the explicit uninitialized API
responses. Keep service definitions, the PostgreSQL server and volume,
credentials, unrelated variables, domain associations, networking and DNS
in place. Bootstrap and Owner onboarding are separate acceptance steps.

**Recover from an interrupted reset.** Use the last printed result and
Railway's deployment state to establish what completed. Avoid concurrent
resets or other sandbox changes during the reset. If a deployment is still
transitioning, wait for it to settle. Resolve active database connections,
permissions, or failed deployments before retrying. Ask all clients and
operators to disconnect from the application database before attempting the
drop. A fresh `--dry-run` verifies the target again. The destructive command
always repeats the reset after a new confirmation, even if a previous run
created the database or started an application deployment. A missing
application database is recoverable when the pinned PostgreSQL service is
healthy and both application services are offline. Rerunning after any
bootstrap or data entry erases that new data. Secrets are generated again on
each confirmed reset. Deployments and database DDL are separate operations, so
a stopped run may leave application services offline. Inspect the exact stage
in Railway before retrying an operation with an uncertain outcome.

### Bootstrap the verified Railway installation

Use [the bootstrap example](../scripts/railway-bootstrap.example.json) and the
private configuration procedure above. Bootstrap accepts sandbox and production
environments. Supply the exact Railway `project_id` and `project_name`, the
environment and three service IDs and names, the database `name` and
`username`, the HTTPS custom frontend `public_url`, and `publication` as for
reset. Set `bootstrap.organization_name`, `bootstrap.technical_username` and
`bootstrap.owner_email` to the original initialization inputs. Keep the technical
administrator separate from the business Owner.

The full source SHA identifies the already deployed software. Bootstrap verifies
the exact Railway project, environment, services, private PostgreSQL and frontend
bindings, public origin, successful active deployments, digest-pinned sources,
public database health and the Django bootstrap state. It needs a migrated
backend with `bootstrap_installation --check` and `--no-input`. It performs
no reset, secret rotation, provisioning or deployment.

- **Feature candidates.** Use the default publication mode. The utility requires
  trusted `develop` workflow evidence for the exact candidate pair, with the same
  receipt and historical log verification as reset. Expired receipts whose
  qualifying artifacts and logs are also unavailable cannot establish provenance.
- **Released images.** Pass `--promotion-record sha256:…` with the reviewed
  digest from the release PR or authorized release preparation. The utility pulls
  the `commerce-architect-promotion/v1` record by digest from
  `ghcr.io/<owner>/<repository>-promotion-records`, the trusted package used by
  the release workflow. It verifies the source SHA, completed development
  deployment flag, exact image packages and digests, and the registry images.
  Use only the release workflow's approved pin.
- Mutable tags, direct Railway source builds, images from other registries,
  missing publication evidence and deployments that use a different private
  service topology are unsupported. Images built before the backend preflight
  command was added need an updated verified deployment for this utility.

Run acceptance commands against a separately authorized disposable sandbox.
Set `sha` to the exact published and deployed candidate SHA. For a legitimate
new released installation use the promoted SHA and pass `--promotion-record`
to both bootstrap invocations.

```bash
sha=FULL_COMMIT_SHA
./scripts/railway-sandbox-reset.sh --dry-run "$sha"
./scripts/railway-sandbox-reset.sh "$sha"   # Disposable acceptance sandbox only. Review and type the confirmation.
./scripts/railway-bootstrap.sh --dry-run "$sha"
```

After reset, check the public setup page and `/manage/`. Management should show
the setup message without sign-in controls. The dry run checks SSH using a
disposable nonce and verifies that the remote process has no TTY and returns
its expected exit status. The same SSH path guards the remote service,
deployment and database identity before the command reads stdin.

For a first run, supply exactly one password line from an approved local
secret provider with unattended access. For example, select the trusted
fingerprint of the supervisor's encryption key using `gpg --list-keys`.
Use a unique file for each installation and create it once.

```bash
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/commerce-architect"
credential="$config_dir/railway-bootstrap-password.gpg"
fingerprint=SUPERVISOR_ENCRYPTION_KEY_FINGERPRINT
(
  set -euo pipefail
  umask 077
  test ! -e "$credential"
  python3 -c 'import secrets; print(secrets.token_urlsafe(32))' |
    gpg --batch --no-tty --recipient "$fingerprint" --output "$credential" --encrypt
)
```

Use the authorized, already unlocked GPG agent in the unattended session.
The decrypt command fails if the key requires an interactive prompt.

```bash
set -o pipefail
gpg --batch --no-tty --pinentry-mode error --decrypt "$credential" |
  ./scripts/railway-bootstrap.sh "$sha"
```

Keep shell tracing disabled. The utility reads the password only after the
read-only checks find an uninitialized installation. It sends the line over
SSH stdin, and suppresses child output that could contain private values.

A successful first run reports initialization and submitted invitation. Verify
that the intended recipient received one message. Repeat with no provider
while ownership is pending and again after acceptance.

```bash
./scripts/railway-bootstrap.sh "$sha" </dev/null
# The invited Owner opens the email link, registers or signs in, and explicitly accepts.
./scripts/railway-bootstrap.sh "$sha" </dev/null
```

Verify the first repeat reports pending, the second reports established
ownership, and the original invitation was the only message. Pending
ownership permits normal Management sign-in, account recovery and invitation
acceptance under the existing authorization rules. After acceptance, verify
the Owner can sign in and enter Management. Check the public description at
`/api/installation/description/` and the temporary compatibility alias
`/api/storefront/description/` at each stage.

Bootstrap exits 0 for a successful dry run, newly initialized installation,
matching pending ownership or matching accepted ownership. The message
identifies the outcome. Exit 1 indicates an operational or verification
failure, 2 indicates invalid usage or rejected Django inputs, 3 indicates a
conflict, and 4 means ownership or invitation delivery needs attention.
Dry-run performs no initialization or email delivery. If SSH fails after
invocation or delivery is uncertain, inspect Django `--status` in the verified
backend, check the invited inbox, and follow the versioned [invitation recovery
procedure](#bootstrap-a-new-installation). Resolve any mismatch before retrying.
Matching initialized runs do not read a password or resend an invitation.

### Development coordination and recovery

Application pushes and preparation share one non-cancelling development
deployment group with up to 100 pending jobs. Docs validation never joins
that group. Jobs can finish validation out of commit order, so a queued
candidate is checked against current `develop` and published descendant
evidence before deployment. An intervening docs-only change normally lets
the queued application candidate proceed. A newer material change or later
published candidate requires using the current eligible head.

The job checks for image and record conflicts, publishes both digests,
deploys the backend before the frontend, and checks public smoke routes and
both Railway deployment identities before recording success. The services
activate separately. An interruption may leave one service updated or a
Railway operation still running. Check the deployment job summary and the
latest Railway deployments for both services, including migration status.
Resolve any pending operations before retrying. A documentation-only run
does not clear a failed application deployment or prove what is live.

Use **Re-run failed jobs** when the original candidate remains eligible and
its validated archives are available. Otherwise prepare the current
`develop` SHA explicitly. An exact-SHA retry validates already published
digests and will refuse a conflicting immutable reference. A same-digest
configuration edit may leave a failed Railway deployment untouched. If this
happens, verify the published digest and migration state, redeploy that exact
digest in Railway development, then retry preparation for the record. Never
derive a record from only one healthy service or assume an image rollback
undoes a migration. See [Deployment sequence](#deployment-sequence).

All application changes enter `develop` before `main`. Production releases use
pull requests from `develop` to `main` and a regular merge commit that preserves
the release branch's ancestry. Do not squash or rebase a release pull request.
Feature pull requests targeting `develop` may use the repository's established
merge conventions. The immutable artifact pin and production approval controls
remain required for every release.

After both development deployments and public smoke checks succeed, CI writes a
small promotion record as an OCI artifact in GHCR. Its tag is the full develop
source SHA, and its payload records that SHA plus the immutable frontend and
backend digests. The v1 format allows production to consume the same record
from either a normal development push or explicit release preparation.
CI refuses to replace a different record at the same tag.

Production PRs must originate from this repository's `develop` branch and
the owner merges them manually. Before opening a production PR or selecting
its pin, confirm `git merge-base --is-ancestor origin/main origin/develop`
after fetching both branches. The required `release-validation` check
rejects a candidate missing the current `main` ancestry and
compares the complete contribution since the merge base and the exact PR
merge tree against `main`. A docs-only PR passes after classification and
link validation succeed, without an artifact pin. A head update triggers
validation of the new cumulative change. The closed event checks the actual
merge commit against its first parent and checks the merged `develop`
contribution again. A verified docs-only merge leaves production at its
previous application digests and creates no new release tag or record.
Repository HEAD and deployed application source SHA may therefore differ.

Every other release candidate, including an uncertain comparison, requires
an artifact pin. Release validation resolves the promotion-record tag and
requires the reviewed PR body to pin both the `develop` SHA and its OCI
manifest digest. PR body edits retrigger validation. A head update
invalidates an older pin if the new candidate requires application
promotion. Prepare the selected SHA in development if it has no record.
After merge, production retrieves the record by manifest digest, verifies
both application digests still exist, and deploys backend before frontend
without building images. A merge event whose commit or parent identities
cannot be verified stops before deployment.

During rollout, the first PR that carries these workflow changes into
`main` is operational and requires a full release pin. A later PR qualifies
as docs-only only if its entire cumulative change is eligible. A docs-only
merge leaves any previous production deployment failure for the operator to
resolve separately.

### Synchronize production history back to development

A regular production merge creates a new commit on `main` even when its
tree is identical to the reviewed `develop` commit. After production's digest
and route checks succeed, or after a verified docs-only release, the
**Release synchronization** workflow opens a protected PR to `develop`.
The PR includes the release merge as a parent and preserves the current
`develop` tree. The required `test` check proves the tree and parent
identities. A trusted completion workflow then requests a regular merge
through GitHub using the checked PR head SHA. It runs with the ordinary
branch protections and review requirements. A verified ancestry-only merge
does not build, publish, or deploy images or create a promotion record.

Keep subsequent production PRs closed until synchronization completes.
The workflow blocks on an open same-repository `develop`-to-`main` PR and
never edits an artifact pin. A production PR opened during synchronization
also fails release validation if its head lacks current `main` ancestry or
has moved away from its pin. If a new change reaches `develop` during the sync,
GitHub's strict up-to-date rule prevents a stale candidate from merging. The
workflow opens or reuses a replacement against the new tip and retires the
stale PR. It exits successfully if the release is already in `develop`.

Before the first production release using this lifecycle, an organization
owner or GitHub App manager must install a private organization-owned GitHub
App on this repository only. Grant repository **Contents** and **Pull
requests** write access, with no bypass role. Set up the `release-sync`
environment for `main` only, and set its `RELEASE_SYNC_APP_CLIENT_ID` variable.
Configure [workload federation](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app)
for `refs/heads/main` and the `release-sync` environment using these policies.

- `.github/workflows/production-promotion.yml` with the `pull_request` event and
  `job_workflow_ref` set to
  `empowerment-forge/commerce-architect/.github/workflows/release-synchronization.yml@refs/heads/main`.
- `.github/workflows/release-synchronization.yml` with the `workflow_run` event.

The App uses short-lived installation tokens and needs no private key, PAT,
workflow write permission, or production credentials. Keep `release-validation`
required on `main`. To complete [issue #123](https://github.com/empowerment-forge/commerce-architect/issues/123),
the repository owner must also make the base-branch `release-source-guard`
required and verify the authorized and unauthorized release source cases live.

If synchronization fails, inspect the failed job before preparing another
release. Resolve the recorded blocker and rerun the failed synchronization job
or the PR CI that triggered it, as appropriate. If a production deployment
failed, rerun the failed jobs of the original merged promotion so successful
verification can start synchronization. Where a conflict or missing App
prevents automation, branch from current `develop`, merge current `main`
with a regular merge commit, and open a PR to `develop` for the required
checks and review. Integrate it using **Create a merge commit**. After either
route, fetch both branches and verify `git merge-base --is-ancestor origin/main
origin/develop` and `git rev-list --left-right --count origin/main...origin/develop`
reports zero commits exclusive to `main`.

The maintained Railway and GitHub implementation is operational automation for
the project maintainers; the runtime contract in this document remains
provider-neutral for adopters.

Feature branches and pull requests must not receive deployment credentials.
Registry and deployment credentials must be narrowly scoped, separated by
purpose, rotated by their owners, and available only to trusted deployment jobs.

## Deployment sequence

For any provider:

1. Build and validate the frontend and backend production images.
2. Publish the approved images to a controlled OCI registry.
3. Resolve and record immutable image digests.
4. Deploy the backend digest, running migrations before activation.
5. Require the backend database health check to pass.
6. Deploy the frontend digest with private backend routing configured.
7. Require the frontend health check to pass.
8. Verify DNS, HTTPS, service identity, and the acceptance endpoints.

Never assume rolling back an application image reverses a database migration.
Before rollback, confirm schema compatibility and identify the last known-good
digests. Prefer a forward fix when compatibility is unknown.

The accepted OP-03 artifact pair from commit `7b4875fd57b70c880fc7e6d7e5c6280ad8140c77`
is the rollback baseline for the cleanup in development and production. Use the
backend and frontend digests in the [OP-03 production release record](https://github.com/empowerment-forge/commerce-architect/pull/174).
Redeploy those digests with current environment settings, the migration-only
pre-deploy command and the existing database. Railway's historical deployment
snapshots can restore the temporary conversion settings. For this rollback,
deploy the pinned images under the current settings and verify the persisted
primary association, health and expected public storefront state.

## Deployment acceptance

From an authorized client, verify:

| Request | Expected result |
| --- | --- |
| `GET /` | 200 frontend |
| `GET /a-client-route` | 200 SPA fallback |
| `GET /api/installation/description/` and `GET /api/products/` | Verify the approved public state through the frontend proxy. An active primary returns 200/200 when shown and 200/404 when hidden. An inactive primary returns 200/503. An uninitialized installation returns 503/503 with `installation_uninitialized`. A pending first Owner returns 200 with `setup_pending: true` and empty sections. The old description path is a temporary alias. |
| `GET /api/auth/me/` without credentials | 401 |
| `GET /api/` | 404; no API index exists |
| `GET /admin/` | redirect to login |
| representative `/static/admin/...` asset | 200 |
| backend `GET /health/` | 200 with database status `ok` |

For existing hosted storefronts, verify the primary association and expected public state
privately during acceptance. The automated hosted storefront smoke checks the
eligible and hidden response pairs for an active primary. Both public endpoints
send `Cache-Control: private, no-store`.

When catalog media is enabled, also verify authenticated origin readback and
public GET/HEAD of a harmless valid image, exact bytes and MIME, immutable
headers, `nosniff`, successful-object cache reuse, uncached 404 responses,
nonlisting root behavior, and rejection of public PUT/POST/DELETE. Retain the
known smoke object as part of the immutable corpus; do not use an existing
catalog object for destructive guard probes.

Also verify that bare `/api`, `/admin`, and `/static` redirects remain relative,
that PostgreSQL has persistent private storage, and that running services match
the intended image digests. Expected 401, 404, and redirect responses are not
deployment failures.

Authentication or email changes require feature-specific acceptance beyond
these route checks. Distinguish CI validation, deployment success, and human UAT
according to [VALIDATION_STANDARDS.md](VALIDATION_STANDARDS.md).

## Operational requirements

Operators must maintain provider-specific private procedures for:

- deployment status, logs, and sanitized diagnosis;
- credential inventory, ownership, least scope, and rotation;
- migration failure and rollback decisions;
- interactive superuser administration;
- monitoring, alerts, incident ownership, and service objectives;
- backup retention, RPO/RTO, and isolated restoration tests;
- DNS, certificate, trusted-proxy, CSP, and HSTS changes;
- capacity, region, replicas, access review, and data policy.

Do not treat hosted data as recoverable until an isolated restore has been
successfully exercised. Do not claim a deployment is accepted until its health,
identity, routing, and relevant user journeys have been verified.

## Release and data boundaries

The repository's release identity is the pinned tuple of develop source SHA,
frontend digest, and backend digest. A later semantic version tag can be applied
to the resulting main release commit without changing those artifact identities.
Development, UAT, and production use separate configuration, credentials, data,
domains, and approval policy.

Commerce Architect is currently an early-stage platform. Backup/restore,
rollback, monitoring, and incident-response maturity remain required before
revenue-critical workloads or real customer commerce data depend on it.
