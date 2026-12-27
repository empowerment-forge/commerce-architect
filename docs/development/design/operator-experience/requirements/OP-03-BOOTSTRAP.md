# OP-03 — Permanent installation bootstrap

**Status:** Approved requirements and technical design. Independent sandbox
acceptance is pending. Production baseline is
`v0.3.8` at `b849ae7779aa67335b630b3706f77a81d1641336`. Reviewed
`develop` at `c22dfb1c18153a44496c062c8d1cf46886c23a63`, which has the same
file tree. The [installation configuration foundation](OP-03.md), hosted
conversion and legacy cleanup are complete.

## Required outcome

An authorized installation supervisor can initialize a migrated installation
interactively or from an unattended script. Source and container distributions
expose the same application command, inputs, outcomes and recovery behavior.
The workflow requires neither Django Admin nor an interactive Django shell.

The supervisor supplies the initial Organization name and the intended first
Owner's email. Bootstrap creates a dedicated technical superuser and an active
Organization, persists the Organization as the installation's primary
association, and issues a first-Owner invitation. Ownership requires explicit
acceptance by the intended authenticated, active, email-verified account.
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
  report mail submission separately, and the intended Owner can use the
  normal registration path.
- The command interface uses an interactive default and Django-style
  `--no-input` for scripts. Collect Organization name, technical username and
  intended Owner email. Prompt twice without echo for a new technical password.
  In unattended mode supply it through a dedicated protected stdin stream.
  Validate with Django's password validators against the proposed technical
  identity and hash through Django's superuser creation path. Use no default or
  shared password. Keep secrets out of arguments, persistent service variables,
  images and output. Read a password only when creating the account.
- Include a read-only status operation and an explicit same-recipient reissue
  operation in the command. Include a separate pre-acceptance recipient
  correction operation. Status and retry diagnostics identify the next
  action without exposing configuration, email addresses, credentials or links.
  Define stable script outcomes for completed or no-op execution, pending
  delivery requiring action, input or target conflict, and operational failure.
  Distinguish mail submission from acceptance and inbox delivery.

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

### Owner acceptance

Provide an SPA landing route and an authenticated, non-cacheable POST under the
existing operator API. Opening the link performs no mutation. Put the
credential in a URL fragment, strip it promptly and retain it only in memory.
Use explicit confirmation and the existing login, registration and
verification flows. If verification opens a separate tab or the user reloads,
the Owner can sign in and reopen the original invitation. Keep secrets out of
request URLs, referrers, browser storage, telemetry, proxy or request-body logs
and error reports. Return bounded errors that avoid disclosing recipient or
Organization details to unauthorized callers. Apply bounded acceptance limiting consistent with existing account security
conventions.

Use the live identity and access-token generation checks from
[operator authorization](../../../../../backend/organizations/authorization.py)
without requiring an existing membership for this endpoint. Reuse
`normalize_email()` and `is_verified()` for the current email. In one
transaction follow the existing lock order for the accepting User and
`AccountSecurityState`, then the Organization, membership and invitation.
Coordinate rechecks of current email verification and issuer
eligibility with their existing writers, including email change, to avoid
stale authorization or lock inversions. Under lock, recheck that the
Organization is active and remains the associated primary, the account is
eligible and has neither staff nor superuser authority, the token and recipient
match, and the offer is current, unused and unexpired. Reject any existing
membership for that Organization, including inactive or revoked membership.
Serialize acceptance, correction and reissue on the Organization row.
Require the issuing technical User to still be active, staff and superuser.

Insert the single active Owner membership, consume the invitation and clear
its digest, and append the successful membership audit event in the same
transaction. The existing `organization.membership.created` action records
the accepting User as actor and the new membership as target. Use the
[OP-02 audit service](../../../../../backend/organizations/audit.py) and its
allowlists for successful Organization mutations. Record creation, issuance, reissue and correction with the dedicated
technical superuser as actor and an explicit bootstrap origin. Attribute
acceptance and membership creation to the accepting Owner. Keep tokens, email
addresses and credential material out of audit state. Denials and delivery
failures use bounded security or operational diagnostics.

After acceptance, open `/manage` through the existing OP-05 access-context
flow. Expect Organization and Capabilities with Product Commerce **Not
configured**. OP-06 keeps its existing permissions and recent-authentication
requirements for later capability mutations. OP-07 public eligibility stays
unchanged. See [OP-01](OP-01.md), [OP-02](OP-02.md), [OP-05](OP-05.md),
[OP-06](OP-06.md) and [OP-07](OP-07.md).

## Failure and retry contract

| Observation | Required behavior |
| --- | --- |
| Missing schema, invalid inputs or failed database write before commit | Return a bounded failure. No partial bootstrap rows survive. Correct the prerequisite and retry against the same target. |
| Concurrent initializations | Only one transaction can establish the association. Equivalent requests converge on that installation. Conflicting inputs fail without side effects. |
| Process interrupted after commit or mail submission fails | Status reports the committed installation and recorded delivery outcome, or uncertainty. Use the original link if received and still valid, or reissue explicitly after correcting delivery. |
| Identical rerun after submission or acceptance | Report persisted state without sending mail, changing credentials or issuing membership again. A retry remains safe after ordinary changes to the business or its users. |
| Acceptance write or audit fails | Roll back membership and consumption together. The still-current, unexpired invitation remains usable. |
| Acceptance response lost, link replayed or concurrent acceptance | At most one successful membership mutation and audit event. A consumed link grants nothing further. The successful Owner can sign in normally and enter Management. |
| Existing installation, changed bootstrap inputs or conflicting membership | Preserve credentials, association, memberships and business data. Surface a conflict or existing-installation status for authorized review. |

## Implementation and automated verification

1. Add schema and domain services first. Test
   fresh and populated PostgreSQL migrations, with no data seeding, and prove
   database constraints, rollback, same-input and conflicting concurrency,
   retry after loss of the commit response, and preexisting-installation
   preservation.
2. Add the command, status and reissue and correction flows. Test both input modes,
   password validation and hashing, configured target and mail prerequisites,
   stable outcomes, log/output redaction, failure before commit, failure and
   interruption before mail or after submission, explicit reissue races, and
   preservation of existing passwords, memberships and capability state. Run
   the command from source and from an exact backend image on separate clean
   PostgreSQL targets.
3. Add acceptance API and SPA integration. Test invalid, expired, superseded
   and replayed tokens, wrong account/email, unverified or inactive identity,
   stale session generation, inactive Organization, changed email, preexisting
   membership, concurrent acceptance/reissue and audit rollback. Test landing,
   URL cleanup, login and verification continuation, explicit confirmation,
   and transition to Management. Run existing OP-01–OP-07, account and
   exact-image storefront regressions, including technical-account denial.
4. Document the supported command and recovery procedures for both
   distributions. Run independent sandbox acceptance before requesting merge
   of the implementation into the auto-deploying `develop` branch.

## Independent Railway acceptance

**Status:** NOT RUN. Provisioning and execution belong to a separately
authorized implementation acceptance. The platform owner
uses the candidate's recorded source SHA and coordinated backend/frontend
image digests, following the written procedure.

1. Verify the target project, environment, services, database binding and
   frontend origin before executing commands. Use a new isolated Railway
   sandbox and empty compatible PostgreSQL database. Provision sandbox-only
   credentials and mail delivery to controlled test inboxes.
   Keep shared development and production data, credentials, domains and
   deployment hooks out of the sandbox. Apply migrations and check technical
   health. Verify with read-only database evidence that no bootstrap User,
   Organization, association, invitation, membership or capability rows
   exist. Confirm uninitialized storefront responses independently of health.
2. Run interactive bootstrap from the candidate backend image. Verify one
   technical superuser, one active Organization, its singleton association,
   and one issued invitation with zero memberships or configured capabilities.
   Confirm receipt in the intended inbox. Run an identical retry and a
   conflicting-input retry. Compare row identities, audit counts and mail
   counts. Use an isolated browser to exercise wrong-account and unverified
   denial, then use normal registration, verification and sign-in as the
   intended Owner. Confirm that opening the link grants nothing, explicit
   acceptance creates exactly one membership with audit, and a replay creates
   nothing. Verify the Owner reaches `/manage`, reports **Not configured**,
   and has no technical privileges. Verify the technical account has no
   operator context. Check the public description returns `200` with
   `{"sections":[]}` and direct Products returns `404`
   `storefront_section_unavailable`.
3. Repeat from an empty database for interruption cases. Use a documented
   test-controlled process or mail transport boundary to interrupt before
   commit, after commit before mail submission, and after submission before
   recording it. Verify rollback or the committed state through read-only
   checks, use status and retries, exercise reissue and correction, and confirm
   superseded links fail. Run simultaneous requests for one fresh target and
   verify a single installation. Repeat bootstrap and acceptance after a
   successful run and verify credentials, ownership, audit counts and business
   state are preserved.
4. Record the sandbox's disposable resources and verify their identity before
   each reset. Stop candidate processes, replace the sandbox database with an
   empty one, reset disposable media if configured and clear test inbox state, and use fresh
   sandbox-only secrets for a clean rebuild. Reapply migrations, start the
   same candidate digests, and repeat the onboarding proof in unattended mode
   with no TTY. Exercise the same unattended contract from pinned source in a
   separate disposable PostgreSQL target. Confirm reproducible initial state
   and final results. Reset is an infrastructure operation outside the
   bootstrap command.
5. Record operator, candidate SHA/digests, target identifiers, check results,
   sanitized status and row counts, and the reset/rebuild result. Keep
   passwords, tokens, raw mail links and connection values out of artifacts.
   Record each acceptance step as pass, fail or not run. Independent
   acceptance requires passing evidence for all cases and no unresolved
   security or state-preservation failures.

## Platform owner decisions

- Trusted backend runtime access authorizes the installation supervisor.
  Initialization is restricted to fresh, migrated application databases.
  Existing-installation adoption is outside bootstrap.
- The installation supervisor holds the technical credential. Use hidden
  interactive entry or protected stdin. A technical recovery email is optional.
- Invitations expire after seven days. Explicit reissue has a 60-second
  cooldown and acceptance has bounded rate limiting. The supervisor can
  explicitly correct an incorrect recipient before acceptance. Correction
  invalidates the previous invitation and is audited. Pending invitations
  require active issuing technical authority.
- Acceptance requires the active, authenticated account with verified matching
  email, a valid invitation token and an explicit confirmation. No additional
  password challenge or MFA is required.
- Bootstrap mutations record the dedicated technical superuser as actor and
  record the bootstrap origin. Owner acceptance and membership creation record
  the accepting Owner as actor.
- The platform owner performs independent acceptance. Destructive reset
  authority covers only explicitly identified sandbox resources. Retain
  sanitized acceptance evidence without credentials or tokens.
