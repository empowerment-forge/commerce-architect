# User Administration

**Status:** Owner-directed design launchpad, 2026-12-28. Proposed packet
boundaries; not an implementation authorization or evidence of acceptance.

## 1. Purpose and boundaries

Give authorized business operators a dedicated **User Administration** area in
the existing Management workspace (`/manage/`). It is an operator
administration function, not a public customer-account feature. Administrators
must be able to review account access, manage authenticated sessions and
respond to account misuse without destroying the business's transaction or
customer history.

Authentication remains shared platform infrastructure. Customer Identity and
Access Management (CIAM) is an optional public capability under
[OP-08](../operator-experience/requirements/OP-08.md). Management entry and
authorized administration must remain available when public CIAM is disabled
and independent of Product Commerce, catalog visibility, invoicing or payments.

Keep the following separate:

- **Identity/account:** who can authenticate to an installation.
- **Organization membership and permissions:** what an operator may do for a
  particular Organization; an account may have relationships with multiple
  Organizations.
- **Authenticated session:** a particular authenticated login/token family.
- **Customer/contact:** a commercial relationship, which may exist without
  an account or a session. Do not conflate an account profile with a Customer,
  nor require CIAM for contacts, invoices or guest commerce.
- **Commercial restrictions:** business-specific eligibility to transact,
  separate from an account's ability to authenticate.

## 2. Functional design

### 2.1 Account administration

- Search and browse accounts within the operator's authorized scope, with
  pagination and filters for account status, verification and role/relationship
  where relevant.
- Show account identity (name, username/email, appropriate contact metadata),
  verification state, enabled/disabled status, relevant Organization
  memberships and roles, and last successful sign-in when reliably available.
- Distinguish account status from membership status and from session state.
  An enabled account may have no active sessions; a customer need not have
  an operator membership or an authenticated identity.
- Authorized administrators can disable an individual account's ability to
  sign in, for example in response to fraud, abuse or a security incident, and
  re-enable it when appropriate. Capture a reason and an audit record.
- Disabling an account must prevent new authentication and invalidate its
  applicable existing sessions according to the explicitly defined enforcement
  contract. Re-enabling must not resurrect revoked sessions; require a new
  sign-in. Do not delete the account, credentials, transaction records or
  customer history as a side effect.
- Do not silently expose or edit passwords, tokens, recovery secrets, or
  another user's profile as if the operator were that user. Impersonation
  and bulk destructive actions are not part of the initial scope.

### 2.2 Authenticated session administration

- Show whether an account has active authenticated sessions, count those
  sessions, and provide a drill-down into individual token families.
- Where reliable and justified, show session creation/sign-in time, last
  refresh or activity timestamp (clearly labeled), expiration and state,
  with optional coarse device/browser information. Avoid collecting
  unnecessary personal data or exposing raw tokens/cookies.
- Allow appropriately authorized administrators to revoke a single session
  (one device/browser login) or revoke all sessions for an account.
- Revocation must be enforced server-side, including rotated refresh tokens
  and concurrent requests; clearing the browser alone is insufficient.
  Define and test the guarantee for already-issued access tokens before
  promising immediate logout. Revoked sessions must not silently restore.
- Session revocation is independent of disabling the account: an enabled
  account may sign in again after a forced logout. Account-wide disabling
  must prevent that new sign-in until enabled again.
- Show **Active sessions** or **No active sessions**, not a claim that a
  person is currently looking at the site. An unexpired, non-revoked
  authenticated session is sufficient for the initial feature. Real-time
  presence, heartbeat tracking and live online/offline indicators are
  explicitly deferred.

### 2.3 Commercial restrictions (future independent packet)

- Permit an authorized business to restrict a customer's ability to
  purchase, order or book services, with a recorded reason and the ability
  to lift the restriction. Examples include documented payment abuse,
  fraud or theft.
- A commercial restriction need not disable account authentication or
  invalidate sessions. An authentication restriction need not delete
  a commercial relationship. Define policies independently.
- Preserve orders, invoices, payment records, service history, balances,
  audit history and applicable customer access to existing records.
- Determine enforcement at each relevant business operation, including
  guest commerce; a restriction keyed solely to a login is insufficient
  when CIAM is optional. Identity resolution, dispute handling, scope,
  and interactions with outstanding obligations require separate design.
- Do not introduce a cross-installation blacklist, payment processor
  dependency, or blanket exclusion mechanism as part of account/session
  administration.

## 3. Management workspace concept

A separate permission-gated **User Administration** tab alongside the existing
Organization and Capabilities areas. Use the existing Management shell,
Organization selector, Personal account, View site and Sign out controls;
the public storefront does not acquire administration navigation.

The following text wireframe is an illustrative reconstruction of the agreed
workspace mockup. Sample identities and values are fictional; controls,
columns, order and exact labels will be refined in the requirement packets.

```text
Management workspace                         View site | Sign out
Organization: Choice Cleaning                Personal account

[ Organization ] [ Capabilities ] [ User Administration ]

User Administration
[ Accounts ] [ Sessions ]

 Search name, username or email...   Status: All   Verification: All

 Name / account           Relationship     Account     Active sessions
 ---------------------------------------------------------------------
 Alex Example             Customer         Enabled     2
 Jamie Example            Customer         Enabled     0
 Casey Example            Customer         Disabled    0
 Morgan Example           Operator         Enabled     1

 Selected account: Alex Example
 Email verified | Enabled | Active sessions: 2
 Last sign-in: (timestamp, if available)

 [ View sessions ] [ Sign out all sessions ] [ Disable account ]

 Sessions for Alex Example
 Session      Signed in       Last refresh      State       Action
 Browser A    (timestamp)     (timestamp)       Active      Sign out
 Browser B    (timestamp)     (timestamp)       Active      Sign out
```

Actions depend on the viewer's actual permissions and target eligibility,
not displayed roles alone. Sensitive actions require clear confirmation,
a reason where applicable, and recent authentication. Account/session
details disappear when context or authorization changes. Empty, loading,
failure, denied and disabled states must be accessible and unambiguous.
Do not rely on UI concealment as an authorization boundary.

## 4. Architecture and security foundations

Reuse the existing platform where possible:

- [Authentication architecture](../../../USERAUTH_ARCHITECTURE.md): shared
  Django User, profile and verification data, JWT access and rotating
  HttpOnly refresh cookie, Simple JWT blacklist, account security
  generation and password-change/recovery revocation.
- [OP-01](../operator-experience/requirements/OP-01.md): live Organization
  membership and permission policy.
- [OP-02](../operator-experience/requirements/OP-02.md): stable session-family
  identifier for new token families, recent-password proof and allowlisted
  transactional Organization audit infrastructure.
- [OP-05](../operator-experience/requirements/OP-05.md): existing
  Management workspace, operator access context and shared authentication.
- [OP-08](../operator-experience/requirements/OP-08.md): optional public CIAM.

The documented baseline includes Django's account identity and security
generation and refresh-token blacklisting. It does not establish a
complete per-session inventory or immediate access-token revocation
guarantee. In particular, the authentication architecture describes
ordinary access JWTs as stateless until expiry (currently ten minutes).
Before implementation, verify the live code, token-family rotation and
legacy-session behavior, and design server-enforced revocation with known
latency. Reuse `User.is_active` or other existing primitives only when
their actual enforcement and scope satisfy the approved contract.

### Authorization and safeguards

- Separate account-wide installation authority from Organization-scoped
  business administration. Membership in one Organization does not grant
  unrestricted control over a shared account or its other Organizations.
  Approve exact scope, permissions and target rules before designing
  mutations; installation-wide operations require explicit authority.
- Enforce live authorization on each read and mutation, including searches,
  counts, session details and target lookups. Prevent cross-Organization
  disclosure or mutation, privilege escalation and identifier guessing.
- Protect the last eligible Owner, prevent accidental administrative
  self-lockout and unauthorized changes to peer or higher-privilege
  operators. Preserve existing bootstrap/recovery and Django technical
  administration boundaries. Define allowed self-service behavior separately.
- Require recent authentication for sensitive administrative mutations,
  bound to the actor/session/scope/action as appropriate. Reapply permission
  and target checks at commit time. Use atomic audited domain services
  with sanitized actor, scope, target, action, timestamp, reason and
  before/after state; never record raw credentials, tokens or payment data.
  Define an appropriate audit scope for installation-wide actions rather
  than inventing an Organization association.
- Keep failures safe and recoverable; account state and session revocation
  must remain correct under concurrent login, refresh or administrative
  actions. Use existing security controls and no weaker cookie, token,
  authentication or deployment configuration.

## 5. Proposed requirement packets

Create individually reviewed contracts under
`docs/development/design/user-administration/requirements/` when each
packet is authorized. No placeholder packet is an approval to implement it.

| Proposed ID | Scope | Dependency / sequencing |
| --- | --- | --- |
| UA-01 | User Administration permission model, scoped account directory and read-only Management tab | Verify shared authentication, OP-01, OP-05, and OP-08 boundaries first |
| UA-02 | Authenticated session inventory and revocation (single/all sessions) | UA-01; validate token-family lifecycle and access-token enforcement |
| UA-03 | Individual account disable/re-enable, login enforcement, revocation, safeguards and audit | UA-01 and UA-02; approved installation/Organization authority model |
| UA-04 | Organization-scoped commercial restrictions | Customer/contact and relevant commerce models; separate business-policy design |

Real-time online presence, additional credential-security features, mass
administration and impersonation are not initial packets.

Each packet must define explicit requirements, non-goals, predecessor
dependencies, security model, migration/compatibility strategy, API and UI
contracts, automated regressions and independent manual acceptance.
Implement in small PRs targeting `develop` through the existing protected
workflow; record verification and owner acceptance separately. Preserve
installation portability and avoid per-client forks.

## 6. Initial acceptance themes

- Unauthorized users cannot enumerate accounts, sessions or protected
  information; authorized operators see only their allowed scope.
- Active session counts reflect server-enforceable session state, not
  historical token rows or an inferred real-time presence signal.
- Single-session revocation leaves other valid sessions intact; revoke-all
  invalidates all targeted sessions, including racing refreshes, with
  explicit handling of outstanding access tokens.
- A disabled account cannot establish or restore a session. Re-enabling
  permits a fresh eligible login but does not revive revoked sessions.
- Cross-scope, last-Owner, self-lockout and privilege-boundary checks
  prevent unauthorized or destructive administration.
- Sensitive actions are correctly authorized, recently authenticated,
  confirmed and recorded without exposing secrets.
- CIAM, public catalog controls, valid operator entry and existing
  verification/password recovery behavior retain their independent roles.
- Customer/contact and commercial records survive account or session
  administration; commercial policy is separately designed.

## 7. Immediate OP-08 acceptance defect (separate work)

Independent acceptance found that with CIAM disabled, an existing ordinary
account could sign in via `/manage/`, be redirected to the storefront
after operator authorization failed, and then have no visible sign-out
control. The owner recovered by enabling CIAM in a separate private
session, signing out the affected account and disabling CIAM again.

The owner requires a Management login to reject a non-eligible account
before establishing an authenticated session and to allow retry at
`/manage/`. Existing non-operator sessions also need an explicit safe
sign-out/account-switch recovery route. The correction belongs to OP-08
and the existing operator authentication contract, not to the future
User Administration packets. No User Administration functionality is
required for v0.3.10.
