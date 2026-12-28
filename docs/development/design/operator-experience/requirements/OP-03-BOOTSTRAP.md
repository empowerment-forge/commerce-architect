# OP-03 — Permanent installation bootstrap

**Status:** Revised requirements after the first independent sandbox pass on
`feat/op-03-permanent-bootstrap`, PR #178. That pass demonstrated bootstrap,
invitation delivery, Owner registration and verification, ownership acceptance,
subsequent sign-in, Management access and clean public presentation with zero
capabilities. Transient DNS and connectivity failures had no confirmed
application cause. PR #178 includes the revised behavior below. Independent
acceptance is pending for the revised candidate. The [installation configuration
foundation](OP-03.md), hosted conversion and legacy cleanup are complete.

Independent acceptance of candidate `f7e8aee` confirmed sandbox reset,
deployment, HTTP 200 health and the uninitialized 503 contract. The follow-up
promotes `/api/installation/description/` and adds an intentional public
setup page before the first Owner accepts.

## Required outcome

An authorized installation supervisor can initialize a migrated installation
interactively or from an unattended script. Source and container distributions
expose the same application command, inputs, outcomes and recovery behavior.
The workflow requires neither Django Admin nor an interactive Django shell.

The supervisor supplies the initial Organization name and the intended first
Owner's email. Bootstrap creates a dedicated technical superuser and an active
Organization, persists the Organization as the installation's primary
association, and issues a first-Owner invitation. Ownership requires explicit
acceptance by the invited recipient. Redemption creates and verifies the new
account. An existing account continues
through ordinary authentication and must have the verified matching email.
That Owner can use Management with zero enabled or configured capabilities.
Technical authority and Organization membership remain separate.

Use the existing [environment contract](../../Environment_Configuration.md),
[distribution and lifecycle design](../../Distribution_And_Lifecycle.md) and
[security lifecycle design](../../Security_Handling.md). Infrastructure
provisioning, universal installer integration, general invitations, ownership
transfer and privileged account recovery remain outside this packet.

## Command and prerequisites

- Provide a Django management command, `bootstrap_installation`. Run it from
  the installed backend source or inside the matching backend image as an
  explicit one-off task. Both paths use the same service and connect to the
  intended database with the installation's normal settings. Keep it separate
  from startup, health checks and migration hooks. A future `ca` installer can
  call it. Railway belongs only to the acceptance procedure.
- Apply migrations first using the normal release procedure. Preflight the
  schema, required settings and normalized inputs before mutations. Use the
  existing naming, username and email validation, configured frontend URL and
  Django mail backend. Deployment configuration, including hosts, origins and
  credentials, keeps its existing validation and overrides.
- Keep public account registration and other installation writers inaccessible
  until the initial database transaction completes. The command can then
  report mail submission separately. The intended Owner uses the invitation
  onboarding page.
- The command interface uses an interactive default and Django-style
  `--no-input` for scripts. Collect Organization name, technical username and
  intended Owner email. Prompt twice without echo for a new technical password.
  In unattended mode supply it through a dedicated protected stdin stream.
  Validate with Django's password validators against the proposed technical
  identity and hash through Django's superuser creation path. Use no default or
  shared password. Keep secrets out of arguments, persistent service variables,
  images and output. Read a password only when creating the account.
- Preserve read-only JSON `--status`, including existing state names, delivery,
  expiry and `invitation_version` where applicable. Keep contacts out of JSON
  and operational logs. Preserve established exit outcomes for conflict,
  operational failure and invitation attention. Report mail submission
  separately from inbox receipt and ownership.
- After schema and option checks, resolve state before reading stdin, opening
  a mail connection or asking for input. A fresh migrated database retains
  the current interactive workflow. Recheck eligibility and competing
  initialization inside the existing transaction.
- For an initialized installation with an outstanding invitation, ordinary
  invocation prints the live Organization name and technical username,
  recorded invitation recipient, invitation state, submission state and
  applicable expiry. For expiry or failed delivery, direct the supervisor
  to `--status` and `--reissue --invitation-version VERSION` after resolving
  delivery issues and observing the cooldown. For unknown delivery, check
  the inbox first. If the recipient is wrong, use
  `--correct-recipient --invitation-version VERSION --owner-email NEW_ADDRESS`.
  For ineligibility, report the blocking condition and require authorized
  review before recovery.
- With ownership established, print the live Organization name, technical
  username and current contact information from active Owner memberships.
  Use live account email, identifying it as unavailable where missing. If multiple current
  Owners exist, report each. A consumed invitation is historical evidence.
  If it has no corresponding current ownership state, report acceptance
  history and missing current ownership for review.
- Keep human contact output in the trusted interactive runtime. Initialized
  ordinary invocation performs no writes or mail submissions. For explicit
  unattended initialization inputs, compare supplied normalized values to the
  original bootstrap inputs, even after a rename or recipient correction.
  A conflicting or malformed invocation fails before reading a password.
  Preserve JSON output with `--no-input` for unattended scripts. Keep both
  recovery operations explicitly version-protected.
- For a primary association without permanent bootstrap provenance, report
  an existing installation and halt. For partial state, such as application
  data without an association, missing or multiple current invitations, or
  unexpected memberships before acceptance, report the inconsistency for
  trusted review. Avoid attributing ownership to a recipient or guessing a
  technical account. Keep database and schema errors distinct from these
  states. Derive human status from a coherent committed view so concurrent
  initialization, replacement or redemption does not mix different versions.

## Persistence, authorization and audit

### Initialization transaction

Use the [existing association service](../../../../../backend/organizations/installation.py).
In one outer PostgreSQL transaction, validate first-run eligibility, create the
technical superuser through Django's user manager, create the active
Organization, call `associate_primary_organization()` with that saved object,
and persist bootstrap provenance, the invitation and required audit events.
The association service already locks the target and arbitrates singleton
inserts with the database constraint. Let a conflict escape the outer
transaction so the losing attempt leaves no User, Organization, offer or audit
rows. After rollback, reread the committed winner to distinguish a matching
retry from conflicting inputs. Apply the same reclassification to a recognized
technical username uniqueness race. Propagate unrelated database failures.

Media storage, Stripe and business capabilities are optional and outside
bootstrap prerequisites.

Use a schema-only additive migration for bootstrap provenance and invitation
state. Scope an immutable bootstrap record to the existing installation
singleton. Keep the original validated Organization name, original normalized recipient
and protected technical account reference, so retries are independent of later
Organization renames and account lifecycle changes. Store one unresolved
invitation at a time per bootstrap record, enforced by a database constraint,
and retain consumed or superseded state. A separate bootstrap record
distinguishes an installation initialized by this workflow from an existing
association, including migrated installations. An initialized association
without that record stops with an existing-installation outcome and zero
writes. With no association, require a migrated database with no existing application
Users or Organizations. Stop on partial or unidentified state.

Create the technical account with active staff and superuser authority only.
Create no Organization membership for it. Reject a technical username that
normalizes to the intended Owner email so ordinary email registration can
proceed. Never adopt, elevate, recreate or reset an existing
account on retry. Treat a change from the recorded bootstrap inputs as a
conflict. Bootstrap creates no product or capability configuration rows.

### Invitation issuance and recovery

Issue a purpose-specific, single-use random token valid for seven days. Keep only its
digest, using the existing accounts token utilities and constant-time
comparison pattern. Record issuance, expiry, consumption or supersession, and
mail submission state separately. Send the link only to the intended mailbox,
through the configured Django mail backend after the database commit. Build
it from the configured frontend base URL. Use private delivery in shared or
hosted environments. An invitation or its email never
verifies an account on its own. [Accounts services](../../../../../backend/accounts/services.py)

Record confirmed submission only if the backend reports a sent message for
the matching invitation version. Treat a
crash after commit and before that record as an unknown delivery outcome. An
exact retry reads the committed state, including expiry, and never rotates a
valid link or sends automatically. The explicit reissue operation
locks the bootstrap Organization and current invitation, supersedes the old
credential, and issues a new token to the recorded address after a 60-second
cooldown. Require the caller
to name the invitation version observed in status so concurrent or replayed
reissue requests for that version cannot rotate it twice. Send after commit.
If a superseded message arrives late, its link fails closed. A mail timeout
can leave a usable link if the message arrived. Recovery after that timeout
can invalidate that link deliberately. Never return the raw token to the
supervisor or persist it for background delivery. The supervisor may explicitly
correct a mistyped recipient before acceptance using the same version guard.
Replace the current recipient, supersede the old credential, issue a new
invitation and audit the correction atomically. Retain the original recipient
for exact retry comparison and the current recipient for delivery. Invitation
history and audits do not carry copies of recipient addresses. Correction
ends at acceptance.

### First Owner onboarding and acceptance

Keep existing invitation links usable through the current SPA landing route
and fragment format. Strip the fragment promptly and keep the credential in
memory. Opening a link, including in a scanner that runs JavaScript, has
no account, verification, membership or invitation effects. Use a read-only
preview via a non-cacheable POST with the credential in the body. Only a
valid current credential may reveal the Organization name and invited
address. A separate non-cacheable submission requires explicit confirmation.
Keep credentials and passwords out of URLs, referrers, browser storage,
telemetry, request-body logs and error reports. Use the existing DRF scoped
source throttling pattern for preview and new-account redemption, with the
deployment's existing proxy
configuration. Keep the durable per-account limit on signed-in acceptance.
Require JSON for preview and new-account redemption. For session issuance,
check any browser Origin against the configured frontend origin. The SPA
restores any existing session before offering new-account creation. Use
bounded inputs and generic invalid-invitation responses.

- **New account.** Show the Organization and fixed invited email. Ask for
  username, password and confirmation, and label the action as creating the
  account and accepting ownership. Resolve the email server-side from the
  current invitation. Apply existing username, normalized identity and password
  rules. Leave optional profile fields for later completion. If an identity
  already exists or wins a concurrent registration or email-change race,
  refuse creation and guide the recipient to sign in. Check existing User
  identities as well as verification records, including accounts with missing
  verification metadata. Keep account discovery behind the invitation proof.
- **Existing account.** Offer sign-in within onboarding and resume explicit
  acceptance with the existing authenticated, active account whose verified
  current email matches the invitation. Reuse existing recovery and email
  verification if needed. A recipient completing those flows in another tab
  can reopen the original link. Keep credentials and verification policy for
  existing accounts intact. A wrong signed-in account can sign out and switch
  accounts without transferring the invitation to that identity.
- **Atomic redemption.** Share invitation and membership eligibility checks
  across both paths. Preserve User and security-state locking before
  Organization and invitation locking, and serialize with reissue and
  correction on the Organization row. Recheck issuer authority, active
  primary Organization, absence of memberships, current invitation version,
  expiry, token digest and recipient binding under lock. For existing accounts
  recheck live identity, session generation and verification under lock.
  Create new Users without staff or superuser privileges, and create their
  security state and verified email record in the same transaction. Set the
  verified timestamp from redemption and create no standalone verification
  credential or mail. Rely on database uniqueness at write time and resolve
  recognized collisions after rollback. Preserve the existing cross-field
  identity checks used by ordinary registration and email change.
- **Audit and session.** In the same transaction create one active Owner
  membership, consume the invitation, clear its digest and append acceptance
  and membership audit events with the Owner as actor via
  [OP-02](OP-02.md). Acceptance is the provenance of invitation-based email
  proof. Keep tokens, passwords and email addresses out of audit state.
  Preserve technical-actor audit for bootstrap and invitation issuance,
  reissue and correction. After commit, mint the platform's normal access
  token and HttpOnly refresh cookie for the new Owner, with current session
  generation and session ID. Initialize the existing frontend authentication
  state and navigate directly to `/manage`. Retain the authenticated session
  for existing-account acceptance. If session issuance or response delivery
  fails after commit, the Owner can sign in normally. Replays never issue
  another session or ownership mutation.

Management loads the existing OP-05 access context and shows Product Commerce
**Not configured**. OP-06 retains its permissions and recent-authentication
requirements. After ownership acceptance, the public page resumes its normal
shell with no Products section when zero capabilities are configured. See
[OP-05](OP-05.md), [OP-06](OP-06.md) and [OP-07](OP-07.md).

## Failure and retry contract

| Observation | Required behavior |
| --- | --- |
| Missing schema, invalid inputs or failed database write before commit | Return a bounded failure. No partial bootstrap rows survive. Correct the prerequisite and retry against the same target. |
| Concurrent initializations | Only one transaction can establish the association. Equivalent requests converge on that installation. Conflicting inputs fail without side effects. |
| Process interrupted after commit or mail submission fails | Status reports the committed installation and recorded delivery outcome, or uncertainty. Use the original link if received and still valid, or reissue explicitly after correcting delivery. |
| Identical rerun after submission or acceptance | Report persisted state without sending mail, changing credentials or issuing membership again. A retry remains safe after ordinary changes to the business or its users. |
| Acceptance write or audit fails | Roll back new identity and verification, membership, audit and consumption together. The still-current, unexpired invitation remains usable. |
| Acceptance response lost, link replayed or concurrent acceptance | At most one successful membership mutation and audit event. A consumed link grants nothing further. The successful Owner can sign in normally and enter Management. |
| Existing installation, changed bootstrap inputs or conflicting membership | Preserve credentials, association, memberships and business data. Surface a conflict or existing-installation status for authorized review. |

## Implementation and automated verification

| Sequence | Affected components and verification |
| --- | --- |
| 1. Inspect state before input | `backend/organizations/management/commands/bootstrap_installation.py`, `organizations/bootstrap.py` and `test_installation_bootstrap.py`. Assert no input, password read, mail setup or mutation for initialized interactive pending, accepted, expired, failed or unknown-delivery states. Assert current versus original contact/name reporting, existing installation and inconsistent state, JSON/version/exit compatibility, conflicting unattended inputs, stale recovery versions and initialization races. |
| 2. Add preview and transactional redemption | `organizations/{bootstrap,views,urls,audit}.py`, `accounts/{services,serializers,views,throttling}.py` and throttling settings. Cover valid preview and fixed recipient, anonymous scanner/GET/preview safety, missing confirmation, malformed and invalid credentials, expiry, supersession, replay, wrong identity, revoked session, issuer ineligibility and changed email. Inject write and audit failures and assert full rollback and no authenticated response. Race redemption with itself, recovery, and identity creation or email change. Test the existing scoped and per-account limits and replay after a lost success response. |
| 3. Wire the onboarding page and session | `frontend/src/pages/FirstOwnerAcceptancePage.tsx`, `App.tsx`, `api/operator.ts` and auth API/session integration. Verify fragment cleanup, no automatic submission, fixed email, password validation, existing-account continuation and direct Management navigation. Verify normal login, refresh, logout and session revocation behavior. Keep public registration fields, separate verification mail, sign-in enforcement, resend and recovery regression coverage. |
| 4. Describe installation readiness | [OP-03 foundation](OP-03.md#public-site-and-installation-boundary) tracks public endpoints, frontend and smoke consumers. Verify canonical routing and the compatibility alias, both intentional setup states, genuine errors, and normal zero-capability rendering after acceptance. |
| 5. Validate and publish the candidate | Run PostgreSQL, frontend, OP-01–OP-07 and exact-image regression checks through the existing feature workflow. Publish the verified immutable backend/frontend pair for the pinned source SHA through existing CI, then use the recorded digests for independently authorized sandbox acceptance. Update the supported source/container procedure in [Build and Deploy](../../../../BUILD_DEPLOY.md). |

Retain the existing singleton, bootstrap, invitation and email verification
schema and data where possible. Current pending invites retain their expiry,
version and digest, so no resend or token migration is required. Keep the
authenticated acceptance endpoint and its response contract. Preview and
new-account redemption use separate invitation-specific endpoints. These
changes require no schema migration.

## Independent Railway acceptance

**Status:** Revised scenarios pending. The platform owner runs these against
a separately authorized disposable sandbox using the exact candidate digests
and source SHA. Railway is the reference environment.

1. Verify the isolated service, PostgreSQL binding, mail inbox and frontend
   origin. Apply migrations, prove empty application state, and verify public
   DNS and HTTPS and technical health independently. Both description and
   Products must return the exact uninitialized 503 body before bootstrap.
   Visit the public root and verify **Commerce Architect**, **Coming soon**,
   and **This site is currently being prepared.** Verify there are no ordinary
   account links, development subtitle, storefront error or retry button.
2. Bootstrap interactively from the backend image. Verify one technical
   administrator, one primary Organization, one outstanding invitation, one
   delivered email and no memberships or capability state. Verify the
   canonical description returns 200 with `{"sections":[],"setup_pending":true}`,
   the compatibility alias matches, and the public page still shows the
   neutral setup view without a Products request. Repeat ordinary
   interactive invocation with no input and compare stored state, mail and
   audit counts. Check read-only JSON with version and conflicting unattended
   inputs. Verify correct guidance against expired, failed and unknown
   delivery cases and exercise explicit versioned reissue and correction.
3. Open or prefetch the link in an isolated browser and simulate link
   scanning, including preview. Compare identity, verification, invitation,
   membership and audit records before submission. Confirm the page identifies
   the Organization and fixed invited email, then establish the new account
   with explicit acceptance. Verify one email total, verified identity, one
   Owner membership, consumed invitation, expected audit and direct
   authenticated `/manage` access. Refresh, sign out and sign in normally.
   Verify the Owner lacks technical privileges and the technical account lacks
   Management access. Expect **Not configured**, public description 200 with
   `{"sections":[]}`, no browser Products fetch and direct Products 404
   `storefront_section_unavailable`. Reopen the public site and confirm normal
   presentation returns and the setup copy disappears. Verify that a genuine
   description failure still shows the error and retry. Rerun interactive bootstrap after
   acceptance and verify current Owner contact and zero changes.
4. On a separate clean run, use an existing account with the invited address.
   Verify ordinary authentication and verified-email enforcement, wrong-account
   refusal, and explicit acceptance without changing credentials or creating
   a second account. Verify ordinary public registration still sends its
   separate verification email.
5. Exercise sandboxes or controlled PostgreSQL test harnesses for pre-commit
   failure, interruption after commit before mail and after submission before
   recording it, audit rollback, concurrent redemption
   and competing recovery. Verify only the committed winner receives
   ownership, prior and replayed links fail, and any rolled-back current offer
   remains usable. Repeat the unattended proof with no TTY from the candidate
   image and pinned source on separate fresh migrated databases. Use only
   authorized disposable targets for any reset.
6. Record operator, candidate SHA and both digests, sanitized target and
   evidence, mail and row counts, and pass/fail/not-run per check. Track DNS or
   connectivity separately with evidence and rerun affected checks. Keep
   passwords, raw links, contacts and connection values out of artifacts.
   Require passing independent acceptance before merge consideration.

## Review decisions and scope boundaries

- Repeat independent sandbox acceptance on the revised candidate. Anonymous
  endpoints follow the existing cache-backed throttling and proxy settings.
  A rate-limiting architecture change and an account uniqueness redesign
  require separate scope. Preserve the existing database uniqueness checks
  and fail-closed handling of ambiguous login identities.
- New-account redemption is the single-email path. Existing unverified
  accounts use normal verification before sign-in and acceptance. An
  invitation alone never authenticates an existing account.
- Existing-installation adoption, ownership transfer, general invitations,
  privileged account recovery and automatic capability enablement remain
  outside this packet. The bootstrap provenance and expiry/cooldown policy
  remain in force.
- Observability and installation automation are
  [separate roadmap work](../../../../ROADMAP.md#deferred-installation-work).
  Merge, deployment, sandbox reset and other infrastructure operations require
  separate authorization.
