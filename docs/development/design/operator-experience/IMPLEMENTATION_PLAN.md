# First Operator Experience implementation plan

**Status:** Working draft, 2026-09-11. Implementation planning only. This
document does not authorize code, migrations, deployment, promotion, or a merge
of the operator architecture drafts.

## 1. Executive recommendation

Implement the first operator proof as seven ordered packets:

1. **OP-01 — Organization membership and authorization policy**
2. **OP-02 — Audit and recent-authentication primitives**
3. **OP-03 — Accepted first-Owner bootstrap**
4. **OP-04 — Product Commerce state and explicit storefront initialization**
5. **OP-05 — Operator access context and minimal shell**
6. **OP-06 — Product Commerce capability controls**
7. **OP-07 — Public storefront description and conditional Products section**

Seven packets are justified because the existing storefront needs an expand,
explicit-initialize, enforce rollout. Combining schema introduction, data
selection, public enforcement, and frontend rendering would make a single merge
capable of silently changing the live storefront. Separating the reusable
membership, authentication, audit, and bootstrap foundations also keeps each PR
small enough to review and to run independently.

OP-01 is the correct starting point. Every later protected operation needs the
same answer to identity eligibility, explicit Organization scope, active
membership, fixed role grants, and current security generation. Beginning with
a capability toggle or a shell would create client-only authority or temporary
global checks that would immediately need replacement.

Coding can begin with OP-01 after this plan is reviewed and implementation is
separately authorized. The existing-storefront state decision does not block
OP-01 through OP-03. It becomes a hard gate during OP-04 rollout and before
OP-07 can merge into an auto-deploying `develop` branch.

## 2. Current repository reality

The implementation inventory below was checked against the current checkout at
commit `8a35132` on `feature/catalog-portability-t12-atomic-import`, as well as
the approved operator drafts on their documentation branch. The implementation
branch contains T12 atomic catalog import work; it does not contain operator
models or UI. The planning document was prepared without changing that checkout.

| Area | Current behavior that controls packet boundaries |
| --- | --- |
| Identity | Django `User`, `EmailVerification`, `AccountSecurityState`, and `AccountProfile` exist in `backend/accounts/models.py`. `Customer` is not implemented in the inspected repository. |
| JWT | Login adds `session_generation` to Simple JWT tokens. Refresh compares the refresh token generation to current database state, but ordinary access-token authentication does not compare it. A stale access token can therefore remain usable for its ten-minute lifetime on existing endpoints. |
| Email eligibility | Email verification can be optional for ordinary login through `AUTH_REQUIRE_VERIFIED_EMAIL`. `accounts.services.is_verified()` can enforce the stricter operator rule independently. |
| Organization | `Organization` has a numeric primary key, name, active/inactive status, and timestamps. Its Admin is active-superuser-only. No membership, role, ownership offer, capability, or audit model exists. |
| Catalog | `Product` and `ProductImage` belong to an Organization. Catalog reads require explicit scope and catalog writes use the PostgreSQL Organization-row lock in `catalog.services.catalog_write_lock()`. T12 adds atomic import application but no new schema migration. |
| Storefront | `STOREFRONT_ORGANIZATION_ID` chooses one active Organization. `GET /api/products/` returns that Organization's active physical Products without a capability or presentation gate. |
| Frontend | `App.tsx` owns session restoration and account/auth panels. It recognizes verification and password-reset paths directly, then mounts `ProductListPage` for every ordinary path. React Router is not installed. |
| Deployment | CI validates migrations on a fresh PostgreSQL database. Merges to `develop` publish and deploy. Project documentation requires migrations before release activation, but the repository does not contain an installation-specific data-selection step. |
| Tests | Backend behavior uses pytest/pytest-django with PostgreSQL in CI. Frontend behavior uses Vitest, React Testing Library, and jsdom. Browser history, deployed rollout, and pixel layout remain human/UAT evidence. |

The repository reveals three baseline differences, none of which overturns the
selected architecture:

- The prompt context mentions Customer foundations, but no Customer model or
  migration exists in the inspected checkout. Customer is outside this proof
  slice, so no Customer placeholder or coupling should be added.
- The drafts predate the current T12 feature work. T12 changes catalog import
  services and tests, not the selected membership/capability/storefront model.
  Implementation branches must start from the then-current `develop`; OP-04 and
  later must recheck the final T12 merge state before touching catalog services.
- The selected operator policy is stricter than current JWT behavior. This is a
  planned gap: operator authorization must compare the access-token generation
  with live `AccountSecurityState` on every operator request.

## 3. Implementation principles

1. Keep `User`, `OrganizationMembership`, and future `Customer` separate.
   Membership grants operator authority; registration and commerce history do
   not.
2. Require an explicit Organization ID for Organization operations. Never use
   `STOREFRONT_ORGANIZATION_ID` as an operator context default.
3. Resolve permissions from a fixed code mapping. Do not store copied grants,
   numeric levels, wildcards, Django groups, or per-member overrides.
4. Treat the backend as authoritative. Frontend navigation and action hiding
   reflect a decision already made by the server.
5. Use one common lock order for new authenticated mutations: actor `User`,
   `AccountSecurityState`, Organization rows in ascending ID order, membership,
   capability/domain rows, then audit insert. Existing installation-only
   catalog operations that never lock an actor may continue to lock the
   Organization directly.
6. Keep successful mutation and audit insertion in the same transaction.
   Denials go to bounded security logging and do not create business audit rows.
7. Introduce capability storage before enforcing it. Existing Organization,
   Product, ProductImage, stock, portable identities, and receipts are never
   rewritten by capability migrations or transitions.
8. Keep the current single configured public storefront. Multi-domain routing,
   a generic storefront-section table, and Storefront Content remain deferred.
9. Preserve the current public header and login/register direction. Operator
   routes are a separate Organization-scoped branch inside the existing SPA.
10. Every packet gets its own branch and PR into `develop`, passes the relevant
    repository checks, and leaves the application runnable if later packets are
    delayed.

## 4. Packet sequence overview

| Packet | Primary result | Migration | Depends on |
| --- | --- | --- | --- |
| OP-01 | Membership schema, fixed permissions, operator eligibility, last-owner invariant helper | `organizations` next migration (`0002` on the inspected baseline) | Current `develop` |
| OP-02 | Immutable audit events and five-minute, session-bound password reauthentication | `organizations` next migration (`0003` if sequential) | OP-01 |
| OP-03 | Superuser-issued first-Owner offer and explicit verified-user acceptance | `organizations` next migration (`0004` if sequential) | OP-01, OP-02 |
| OP-04 | Product Commerce enabled/shown persistence, transition service, and explicit existing-storefront initializer | `catalog` next migration (`0006` on the inspected baseline) | OP-01, OP-02; reconcile current catalog head |
| OP-05 | Access-context API and Organization/Capabilities operator shell | None | OP-01, OP-03, OP-04 |
| OP-06 | Authorized recent-auth capability API and usable enable/disable/show/hide UI | None | OP-02, OP-04, OP-05 |
| OP-07 | Backend storefront description, direct product enforcement, and conditional Products rendering | None | OP-04, OP-06, completed environment initialization gate |

Migration numbers are descriptive for the inspected baseline. An implementing
agent must use the next migration in the actual branch and must not rename or
replace intervening migrations merely to retain these numbers.

## 5. Detailed packet contracts

### OP-01 — Organization membership and authorization policy

**Objective.** Add the smallest persistent Organization operator relationship
and one reusable backend policy that evaluates current identity, explicit scope,
active membership, active-owner health, and exact named permission. No HTTP or
frontend surface is added.

**Why this boundary is safe.** A new empty table and unused policy do not alter
public catalog, login, Admin, or storefront behavior. Later packets can depend
on one reviewed authority model instead of embedding role checks in views.

**Dependencies.** Start from the current `develop` migration graph. Reconcile
any membership work that appears before implementation; do not create a second
membership concept.

**Model and file contract.** Likely files:

- `backend/organizations/models.py`
- `backend/organizations/migrations/0002_organizationmembership.py`
- new `backend/organizations/permissions.py`
- new `backend/organizations/authorization.py`
- new `backend/organizations/services.py`
- `backend/tests/test_organization_membership.py`
- `backend/tests/test_operator_authorization.py`

Add `OrganizationMembership` with:

| Field | Contract |
| --- | --- |
| `id` | UUID primary key, generated with UUIDv4, non-editable |
| `organization` | `ForeignKey(Organization, PROTECT, related_name="memberships")` |
| `user` | `ForeignKey(User, PROTECT, related_name="organization_memberships")` |
| `role` | Required `CharField`; exact stored values `owner`, `administrator`, `manager`, `staff` |
| `status` | Required `CharField`; exact stored values `active`, `suspended`, `revoked` |
| `created_at` | `auto_now_add` |
| `updated_at` | `auto_now` |

Add a unique constraint on `(organization, user)` and database checks limiting
role and status to the values above. Do not seed rows. Organization and User
ownership cannot be changed after insertion. Do not register membership for raw
Admin editing.

Define the following exact initial permission identifiers and grants in code:

| Permission | Owner | Administrator | Manager | Staff |
| --- | --- | --- | --- | --- |
| `organization.view` | yes | yes | yes | yes |
| `organization.settings.view` | yes | yes | no | no |
| `organization.settings.edit` | yes | yes | no | no |
| `organization.members.view` | yes | yes | no | no |
| `organization.members.invite` | yes | yes | no | no |
| `organization.members.manage` | yes | yes | no | no |
| `organization.members.leave` | yes | yes | yes | yes |
| `organization.administrators.manage` | yes | no | no | no |
| `organization.ownership.manage` | yes | no | no | no |
| `organization.capabilities.view` | yes | yes | no | no |
| `organization.capabilities.manage` | yes | yes | no | no |
| `product_commerce.products.view` | yes | yes | yes | yes |
| `product_commerce.products.edit` | yes | yes | yes | no |
| `product_commerce.images.manage` | yes | yes | yes | no |
| `product_commerce.presentation.manage` | yes | yes | no | no |

Unknown identifiers fail closed. Do not add future Customer, Order, Payment,
Inventory, Scheduling, or portability grants.

`resolve_operator_authorization()` should require an authenticated active User,
verified current email via `accounts.services.is_verified`, a live access-token
`session_generation` equal to current `AccountSecurityState` (missing state is
created/read as generation zero), an explicit active Organization, an active
membership, at least one active Owner membership linked to an active User, and
the requested exact permission. It must not allow a superuser bypass. It should
return a typed context containing the Organization, membership, role, and
resolved immutable permission set; it should not return other Organizations.

Add a transaction-only membership transition validator/helper that locks the
Organization first and rejects a role/status transition that would leave no
active Owner linked to an active User. Zero-owner Organizations remain possible
only for the later bootstrap state. Invitations and offers never count as
owners. No Team endpoint is added.

**Backend/API changes.** Backend policy only; no URL or serializer.

**Frontend changes.** None.

**Tests required.** Use PostgreSQL for lock/concurrency assertions. Cover all
four role mappings, unknown permission denial, active/suspended/revoked state,
inactive User, inactive Organization, missing membership, superuser without
membership, Organization A/B isolation, unverified current email, stale access
generation, generation-zero current compatibility, multiple equal Owners, and
the last-active-owner guard. Include two concurrent attempts to remove/demote
the final two Owners and prove that at least one remains.

**Acceptance criteria.** The new migration applies to empty and populated
databases without creating memberships. Policy results are Organization-scoped
and match the table exactly. A current verified Staff member can resolve
`organization.view` for Organization A and cannot resolve Organization B or a
Manager-only mutation. A stale-generation token is denied immediately. The
owner guard survives concurrent transitions.

**Non-goals.** Invitations, first-owner offers, Admin membership editing, Team
UI/API, role changes exposed to humans, Customer, custom roles, per-user grants,
capability storage, and account-recovery policy.

**Stop conditions.** Stop if the actual base contains a membership/role model,
if another migration changes Organization/User ownership semantics, or if the
PostgreSQL concurrency test cannot prove serialization. Do not work around a
conflict with a second table or a process-local lock.

**Likely PR title.** `feat: add organization membership authorization foundation`

**After merge.** Backend code can safely authenticate an Organization operator
and ask for exact permissions; no user-facing operator journey exists yet.

### OP-02 — Audit and recent-authentication primitives

**Objective.** Add a small immutable Organization audit record and a narrowly
scoped five-minute password-reauthentication proof for capability/governance
changes. Bind the proof to the User, JWT token family, security generation,
Organization, and purpose.

**Why this boundary is safe.** The new endpoint establishes authentication
strength but performs no business mutation. Audit storage is introduced before
bootstrap and capability services need transactional audit writes.

**Dependencies.** OP-01 authorization and permission identifiers.

**Model and file contract.** Likely files:

- `backend/organizations/models.py`
- `backend/organizations/migrations/0003_organizationauditevent.py`
- new `backend/organizations/audit.py`
- `backend/organizations/admin.py`
- `backend/accounts/serializers.py`
- `backend/accounts/services.py`
- `backend/accounts/views.py`
- `backend/accounts/urls.py`
- `backend/config/settings.py`
- `backend/tests/test_operator_audit.py`
- `backend/tests/test_operator_reauthentication.py`

Add `OrganizationAuditEvent` with UUID primary key; protected Organization and
actor User foreign keys; unique UUID `operation_id`; required bounded `action`,
`target_type`, and `target_identifier`; fixed `outcome="succeeded"` for this
initial store; JSON `before_state` and `after_state` defaulting to empty objects;
optional bounded `reason`; and `created_at`. Do not add `updated_at`. Reject
instance update/delete in the same style as `CatalogOperationReceipt`, register
it as active-superuser-only read-only Admin, and provide one allowlisting append
service. The service must reject credential/token/payment-like keys and require
the caller's surrounding transaction for audited mutations.

Add a random `session_id` claim to newly issued refresh token families; Simple
JWT access tokens derived from a refresh retain the same claim. Existing token
families without the claim may continue routine non-sensitive behavior but must
reauthenticate by signing in again before receiving a recent-auth proof.

Add `POST /api/auth/reauthenticate/` with body:

```json
{
  "organization_id": 123,
  "purpose": "product_commerce.configuration",
  "password": "current password"
}
```

Only that purpose is supported in this proof slice. The endpoint uses normal
Bearer authentication, OP-01 current operator eligibility, and Owner/Admin
capability permissions, checks the current password, rate-limits failures, and
returns a Django-signed opaque proof plus `expires_in: 300`. Proof claims are
User ID, session ID, security generation, Organization ID, purpose, issued time,
and random nonce. Proof verification compares all claims to the current request
and live database state. Frontends must keep it in memory and must never put it
in a URL, cookie, local storage, audit event, or log.

Use a setting such as `OPERATOR_RECENT_AUTHENTICATION_SECONDS=300`; do not make
the five-minute value configurable through the operator UI.

**Backend/API changes.** Token family claim, reauthentication endpoint,
verification service, throttle, and audit append service.

**Frontend changes.** None in this packet.

**Tests required.** Correct/wrong password, throttle, unsupported purpose,
unverified User, inactive/suspended membership, Manager/Staff denial, stale
generation, missing/changed session ID, wrong Organization, expiry at five
minutes, tamper rejection, password-change invalidation, and proof conferring no
permission by itself. Test audit create, immutable save/delete behavior,
operation-ID uniqueness, bounded/sanitized state, and read-only Admin.

**Acceptance criteria.** A verified Owner/Admin can obtain and verify a proof
only for the authorized Organization and current token family. Refresh is not
treated as reauthentication. No audit row is editable through supported paths.

**Non-goals.** MFA, WebAuthn/TOTP, recovery factors, ownership recovery, global
session management, Team UI, capability mutations, denied-attempt database
events, and a general event-sourcing framework.

**Stop conditions.** Stop if current Simple JWT rotation does not preserve a
stable custom claim across the token family, or if implementing this requires
putting the password/proof in persistent browser storage. Resolve the token
contract rather than weakening session binding.

**Likely PR title.** `feat: add operator audit and recent authentication`

**After merge.** Later services can require recent credentials and atomically
record successful Organization changes.

### OP-03 — Accepted first-Owner bootstrap

**Objective.** Let an active superuser create an Organization in Django Admin,
issue one expiring first-Owner offer to a normalized email, and let the intended
verified User explicitly accept it to create the first active Owner membership.

**Why this boundary is safe.** It establishes ownership without enabling any
business capability or granting platform privilege. A separate persistent offer
means an email address alone never grants access.

**Dependencies.** OP-01 membership/policy and OP-02 audit. It uses existing
account verification and mail configuration.

**Model and file contract.** Likely files:

- `backend/organizations/models.py`
- `backend/organizations/migrations/0004_firstowneroffer.py`
- `backend/organizations/services.py`
- new `backend/organizations/forms.py`
- new `backend/organizations/mail.py`
- new `backend/organizations/serializers.py`
- new `backend/organizations/views.py`
- new `backend/organizations/urls.py`
- `backend/organizations/admin.py`
- `backend/config/urls.py`
- `backend/config/settings.py`
- `backend/templates/admin/organizations/organization/change_form.html`
- `backend/tests/test_first_owner_bootstrap.py`
- `frontend/src/App.tsx`
- new `frontend/src/api/operator.ts`
- new `frontend/src/pages/FirstOwnerAcceptancePage.tsx`
- corresponding frontend tests

Add `FirstOwnerOffer` with UUID primary key; protected Organization and
`created_by` User; normalized intended email; SHA-256 token digest; `created_at`,
`updated_at`, `expires_at`, and nullable `last_sent_at`, `consumed_at`, and
`cancelled_at`. Add a check preventing both consumed and cancelled terminal
states and a conditional unique constraint allowing at most one unresolved
offer per Organization. Expired unresolved offers are explicitly cancelled by
the reissue service; they are not silently overwritten. Default expiry is seven
days through a backend setting.

Extend active-superuser-only Organization Admin with a custom, non-model form on
an Organization detail page. It accepts intended email and a reason, requires
an active Organization with no membership rows and no active owner, issues a
random single-use token, stores only its digest, sends the normal frontend link,
and audits `organization.first_owner_offer.created`. Organization creation
itself audits `organization.created` once the audit foundation exists. A failed
mail send leaves an unusable/undelivered offer visible to the superuser and
supports an explicit cancel-and-reissue path; never redisplay the original
token.

Add authenticated acceptance at
`POST /api/operator/first-owner-offers/accept/` with offer UUID and raw token.
Acceptance locks in the common order, then rechecks active Organization, unused
and unexpired offer, active verified matching User, creator still being an
active superuser, no existing Organization membership, and absence of an active
owner. It creates the unique active Owner membership, clears/consumes the offer,
and writes `organization.first_owner_offer.accepted` in one transaction.

Add `/accept-organization-ownership` to the SPA. Read the token from the link,
remove it from the visible URL immediately, retain it in memory for the current
page only, use the existing login/verification direction when necessary, and
require an explicit Accept action. A successful response may navigate to the
new Organization route even though the full shell arrives in OP-05.

**Expected migration.** Schema only; no Organizations, offers, Users, or
memberships are fabricated.

**Backend/API changes.** Superuser bootstrap form, mail, offer lifecycle,
acceptance endpoint, and audit.

**Frontend changes.** Narrow acceptance route integrated with current session
restoration and login panel.

**Tests required.** Successful accepted Owner, wrong User/email, unverified
User, inactive User/Organization, expired/tampered/replayed token, creator no
longer active superuser, duplicate pending offer, mail failure and reissue,
preexisting membership, concurrent double acceptance, rollback when audit or
membership creation fails, and confirmation that the superuser gains no
membership. Frontend tests cover logged-out login continuation, explicit
acceptance, token removal from URL, errors, replay, and resulting route.

**Acceptance criteria.** A new Organization still has zero capabilities and no
operator access until acceptance. Exactly one active Owner membership and one
successful audit event result from acceptance. Neither registration nor
superuser status implies Organization ownership.

**Non-goals.** General Team invitations, Administrator/Manager/Staff offers,
co-owner grants, transfers, recovery adjudication, ownership removal, and MFA.

**Stop conditions.** Stop if a proposed flow creates/auto-verifies a User,
stores a raw token, treats mail delivery as an atomic database operation, allows
an existing suspended/revoked membership to bypass its lifecycle, or requires
the superuser to become a merchant member.

**Likely PR title.** `feat: add accepted first owner bootstrap`

**After merge.** A legitimate first Owner can exist through a supported flow;
there is still no operator shell or enabled business capability.

### OP-04 — Product Commerce state and explicit storefront initialization

**Objective.** Persist independent Product Commerce activation and public
presentation, implement the state machine and audited transitions, and deliver
the explicit human initialization path needed before public enforcement.

**Why this boundary is safe.** This is the expand phase. The migration and
services do not yet alter `GET /api/products/` or the React storefront. The
existing public catalog therefore stays as it is while each deployed database
receives an explicit state selected by a human.

**Dependencies.** OP-01 and OP-02. Rebase on the current catalog migration and
T12 service state before implementation.

**Model and file contract.** Likely files:

- `backend/catalog/models.py`
- `backend/catalog/migrations/0006_productcommerceconfiguration.py`
- new `backend/catalog/capabilities.py`
- `backend/catalog/services.py`
- `backend/catalog/admin.py`
- new `backend/catalog/forms.py`
- existing Organization Admin change-form template from OP-03
- `backend/tests/test_product_commerce_capability.py`
- `backend/tests/test_product_commerce_initialization.py`

Add `ProductCommerceConfiguration` with normal Django primary key; protected
one-to-one Organization relation named `product_commerce_configuration`;
booleans `is_enabled` and `is_publicly_shown`, both default false; and
`created_at`/`updated_at`. Add a database check equivalent to
`is_publicly_shown = false OR is_enabled = true`. Absence is interpreted as
disabled/hidden for new Organizations and operator queries. Do not create rows
in the migration.

Add a small code-defined capability descriptor with stable key
`product_commerce`, human name, installed availability, supported transitions,
and permission names. Do not create a generic capability table, JSON settings,
plugin discovery system, or storefront section table.

Implement explicit transitions:

- `enable`: disabled/hidden to enabled/hidden;
- `show`: enabled/hidden to enabled/shown; reject while disabled;
- `hide`: enabled/shown to enabled/hidden;
- `disable`: either enabled state to disabled/hidden atomically.

No transition changes Product, ProductImage, stock, portable IDs, or receipts.
The service locks and rechecks actor generation, Organization, membership,
permissions, recent-auth proof, deployment availability, transition validity,
and readiness, then writes configuration and audit together. Enable/disable
requires `organization.capabilities.manage`; show/hide also requires
`product_commerce.presentation.manage`. Initially both grants belong only to
Owner and Administrator. Repeated requests use a caller-supplied operation UUID;
an exact successful replay returns the recorded result, while reuse for a
different action/target is rejected.

Provide a superuser-only Django Admin initialization form for the one
`STOREFRONT_ORGANIZATION_ID`. It appears only when that Organization lacks a
configuration row. The form requires current superuser password, a reason, a
typed Organization-ID confirmation, and one explicit state:

- `enabled-shown`
- `enabled-hidden`
- `disabled-hidden`

It refuses an invalid/missing configured Organization, a different Organization,
an existing row, and `disabled-shown`. It creates the row and audit event in one
transaction. This is a one-time installation transition, not the ordinary
business-control UI. Do not offer a raw editable model form.

**Expected migration.** Schema-only. A migration test must prove that existing
Organizations and catalog rows are untouched and no capability row is seeded.

**Backend/API changes.** Domain registry/service and technical initialization
Admin form. No operator capability URL yet. Public product behavior is unchanged.

**Frontend changes.** None.

**Tests required.** Absent-state semantics, all valid transitions, enable stays
hidden, disable clears shown, show rejected while disabled, Organization A/B
isolation, Owner/Admin success, Manager/Staff denial, unverified/stale/revoked
actor denial, proof scope/expiry, inactive Organization, unknown capability,
operation replay/mismatch, audit rollback, and concurrent show/disable. Test
initializer password and superuser boundary, explicit-state requirement,
configured-ID match, no overwrite, audit, and migration preservation.

**Acceptance criteria.** New Organizations read disabled/hidden without a row.
Existing storefront behavior remains unchanged after this PR. The selected
configured storefront can be initialized exactly once with a real audited
superuser actor and explicit state.

**Non-goals.** Public enforcement, operator API/UI, Product CRUD gating,
storefront composition models, deployment feature flags, generic capabilities,
and automatic backfill.

**Stop conditions.** Stop if the actual environment's configured Organization
or intended initial state cannot be identified; leave the row absent and record
the gate. Stop if rollout cannot deploy this schema independently before public
enforcement. Never infer `enabled-shown` from the existence of Products.

**Likely PR title.** `feat: add product commerce capability state`

**After merge.** Environments can receive the schema and a human can record the
existing storefront's intended state without changing public behavior.

### OP-05 — Operator access context and minimal shell

**Objective.** Give the React application a backend-owned list of accessible
Organizations and render the first real Organization-scoped operator route with
Organization and Capabilities areas.

**Why this boundary is safe.** It is read-only. It proves routing, current
authorization, and Organization isolation before mutation controls appear.

**Dependencies.** OP-01, OP-03, and OP-04.

**Likely files.** `backend/organizations/serializers.py`,
`backend/organizations/views.py`, `backend/organizations/urls.py`,
`backend/config/urls.py`, `backend/tests/test_operator_access_context_api.py`,
`frontend/src/App.tsx`, new `frontend/src/api/operator.ts`, new
`frontend/src/types/operator.ts`, new `frontend/src/pages/OperatorEntryPage.tsx`,
new `frontend/src/pages/OperatorOrganizationPage.tsx`, shared header extraction
if useful, and corresponding tests.

Add `GET /api/operator/access-context/`. Return only active Organizations for
which the current eligible User has an active membership and the Organization
has an active owner. For each return numeric ID, name, status, role, explicit
sorted permissions, currently implemented areas, and Product Commerce
descriptor/state/action availability. Capability data is visible only with
`organization.capabilities.view`; Product counts and other retained catalog data
are absent. `/api/auth/me/` remains identity-focused.

The first implemented `areas` are `organization` and `capabilities`; the latter
appears only with its view permission. Do not return dead Team navigation or a
fake Products management page. The stable information architecture still
reserves Products and Team; Products becomes a real operator area with its later
read/edit workflow, and Team with its invitation packet.

Use route families `/operator/` and
`/operator/organizations/:organizationId/` with a Capabilities child route.
Because no router library exists, use a small explicit route parser and the
existing NGINX SPA fallback; do not add a routing dependency solely for this
slice. `/operator/` opens the sole accessible Organization or shows an explicit
chooser for several. An inaccessible route shows a generic unavailable result
without naming another Organization.

An intentional operator route survives normal login/session restoration. An
intentional storefront login remains on the storefront. A superuser is not sent
to Admin or into an Organization automatically. Operator context is carried in
the route and request, never a mutable global server session. The operator shell
names the Organization and keeps personal account controls separate.

**Expected migration.** None.

**Backend/API changes.** Read-only access-context endpoint.

**Frontend changes.** Route split, Organization chooser/shell, permission-based
navigation, and preserved auth/account header behavior. Operator routes must no
longer mount the public `ProductListPage`.

**Tests required.** Backend: A/B isolation, only active memberships and active
Organizations, no superuser bypass, unverified/stale denial, sorted stable
permissions, permission-filtered capability details, and no unrelated member or
catalog leakage. Frontend: unauthenticated intended operator login, session
restoration, sole-context routing, multi-context chooser, inaccessible ID,
Organization name, permission-filtered Organization/Capabilities navigation,
absence of Team/Products placeholders, context switch cache reset, and current
public header/auth tests remaining green.

**Acceptance criteria.** An accepted Owner can reach the correct Organization
shell and see Product Commerce disabled/hidden. A customer-like authenticated
User with no membership remains in the account/storefront experience. Changing
the route ID cannot reveal another Organization.

**Non-goals.** Capability mutations, Team, Product operator reads/CRUD,
ProductImage, persistent last-context preference, analytics dashboard, and a
second frontend service.

**Stop conditions.** Stop if the API requires embedding all accessible data in
`/api/auth/me/`, if frontend-only role checks are proposed, or if switching
Organization can reuse a response from the previous Organization.

**Likely PR title.** `feat: add organization operator context and shell`

**After merge.** Owners have a useful read-only operator destination and the UI
has a safe seam for capability actions.

### OP-06 — Product Commerce capability controls

**Objective.** Expose read and transition APIs plus the Capabilities UI for
enable, disable, show, and hide, using OP-02 recent authentication and OP-04
domain services.

**Why this boundary is safe.** Public storefront behavior still does not consume
the new state. Owners can exercise and audit the state machine before it controls
the live public section.

**Dependencies.** OP-02, OP-04, and OP-05. The target environment should already
have run OP-04 initialization when it has an existing configured storefront.

**Likely files.** `backend/catalog/serializers.py`, `backend/catalog/views.py`,
`backend/catalog/urls.py`, `backend/catalog/admin.py`,
`backend/tests/test_operator_capability_api.py`,
`frontend/src/api/client.ts`, new `frontend/src/api/capabilities.ts`,
`frontend/src/types/operator.ts`, new
`frontend/src/pages/OperatorCapabilitiesPage.tsx`, a recent-auth dialog
component, and corresponding tests.

Add:

- `GET /api/operator/organizations/<organization_id>/capabilities/`
- `POST /api/operator/organizations/<organization_id>/capabilities/product_commerce/transitions/`

The transition request contains `transition` and UUID `operation_id`; send the
opaque recent-auth proof in a dedicated `X-Recent-Authentication` header. The
response includes current state, available actions, stable blocker codes,
human-safe consequences, whether Products exist only when the actor also has
`product_commerce.products.view`, and whether this Organization is the configured
public storefront. Show is blocked with `storefront_not_configured` when the
Organization has no current public route; do not claim a public effect that
cannot occur.

The UI presents state-shaped controls rather than two independent toggles.
Enable explains that public Products remain hidden. Show explains that eligible
active Products become public. Hide explains that the whole public section will
be removed. Disable requires explicit confirmation and explains that catalog
data is retained while ordinary Product Commerce mutations stop. Prompt for the
current password when no valid in-memory proof exists; retry only after the
backend returns a new proof. Refresh context after a mutation.

As part of making the state operational, update supported Django Product and
ProductImage mutation paths to refuse writes while Product Commerce is disabled.
Reads may remain available. Keep ProductImage creation/upload blocked as it is
today. This closes the existing technical Admin bypass without creating the
future operator Product workflow. Platform installation-only portability
authority remains separate; do not expose T12 through this API.

**Expected migration.** None.

**Backend/API changes.** Capability query/transition endpoints and Admin write
gate; domain authorization remains in the service, not the serializer/view.

**Frontend changes.** Capabilities page, consequence/confirmation states,
reauthentication dialog, in-memory proof, and backend-driven action visibility.

**Tests required.** Backend tests for read and each transition; A/B route and
body tampering; Owner/Admin success; Manager/Staff denial including forged
payloads; missing/expired/wrong-session proof; stale generation; state conflict;
show while disabled; disable-clears-presentation; audit/replay; backend blocker
authority; and Admin write denial while disabled. Frontend tests cover each
state, available/blocked actions, password reauthentication, enable/disable/
show/hide requests, explicit disable confirmation, server conflict refresh,
Manager/Staff control absence, safe explanations, and proof held only in memory.

**Acceptance criteria.** The accepted Owner can produce the exact sequence
disabled/hidden -> enabled/hidden -> enabled/shown -> enabled/hidden ->
disabled/hidden. Every successful change has one audit event. Manager/Staff and
cross-Organization attempts fail on the backend. Public output has not changed
yet.

**Non-goals.** Product CRUD UI, ProductImage upload, Team, general feature flags,
public section ordering, Customer, orders, inventory, and portability browser
operations.

**Stop conditions.** Stop if a view can update configuration without the domain
service, if UI visibility is the only authorization barrier, if a transition
requires a generic `PATCH` accepting arbitrary state pairs, or if the existing
storefront row is still absent in an environment intended for OP-07.

**Likely PR title.** `feat: add product commerce capability controls`

**After merge.** Authorized Owners/Admins can manage real Product Commerce state
and presentation, with public enforcement ready for a separate contraction PR.

### OP-07 — Public storefront description and conditional Products section

**Objective.** Make the backend describe public storefront sections, enforce
Product Commerce exposure on direct product requests, and render/fetch Products
only when its section is eligible.

**Why this boundary is safe.** It is the contract/enforcement phase after state
has been explicitly initialized. Backend and frontend change together, while a
missing legacy decision fails visibly rather than choosing hidden or shown.

**Dependencies.** OP-04 and OP-06. Before merge to an auto-deploying branch,
every target database with `STOREFRONT_ORGANIZATION_ID` must already run the
OP-04 explicit initializer and record its selected state. Development must pass
first; production requires a prior OP-04-only release and initialization before
the OP-07 production release.

**Likely files.** New `backend/storefront/` module or a narrowly named
storefront composition service within the modular monolith, `backend/config/urls.py`,
`backend/catalog/views.py`, `backend/catalog/services.py`,
`backend/tests/test_storefront_description_api.py`,
`backend/tests/test_product_api.py`, new `frontend/src/api/storefront.ts`, new
`frontend/src/types/storefront.ts`, new `frontend/src/pages/StorefrontPage.tsx`,
`frontend/src/pages/ProductListPage.tsx`, `frontend/src/App.tsx`, and tests.

Add `GET /api/storefront/description/` with a small public representation:

```json
{
  "sections": [
    {"type": "product_commerce", "data_url": "/api/products/"}
  ]
}
```

The list is empty unless the configured Organization exists and is active,
Product Commerce is installed, and its explicit row is enabled/shown. Return no
operator permissions, disabled capability facts, readiness details, or retained
data counts. One fixed Product Commerce position is sufficient; add no persisted
ordering model.

If a configured existing storefront has no explicit configuration row, return
503 with stable code `storefront_capability_state_uninitialized` and emit an
operational error that points to the OP-04 initialization procedure. Do not map
absence to shown or hidden at this boundary. An invalid/missing configured
Organization retains fail-closed unavailable behavior. An explicitly inactive
Organization returns an empty section list so the shared frontend shell can
remain present.

Update `GET /api/products/` to apply the same backend public eligibility. An
explicit disabled/hidden state returns a generic unavailable/not-found response
without product serialization; uninitialized legacy state returns the 503 gate.
Enabled/shown retains the existing active physical Product serializer and
loading/error/empty/card behavior.

The public React route first requests the description. It mounts
`ProductListPage` only for a returned Product Commerce descriptor. Disabled or
hidden means no `/api/products/` request and no Products heading, loading box,
error, empty copy, or grid. The current header and login/register/account panels
remain. No eligible sections produces a clean shell with no invented business
copy.

**Expected migration.** None. This packet must not contain a data migration.

**Backend/API changes.** Public description and direct public Product gate.

**Frontend changes.** Storefront composition boundary and conditional Products
section.

**Tests required.** Backend: configured Organization A cannot leak B; missing or
invalid configured ID; uninitialized explicit 503; inactive Organization;
disabled/hidden and enabled/hidden return no section and no product
representation; enabled/shown returns the descriptor and current eligible
products; inactive/service Products remain excluded. Frontend: description
request, no Product request while disabled/hidden, complete section omission,
header/auth preservation with zero sections, enabled/shown loading/error/empty/
card behavior, and no operator metadata displayed. Add deployed UAT that walks
the complete state sequence and observes network requests.

**Acceptance criteria.** Hiding immediately removes the whole Products section
and prevents its data request. Direct `/api/products/` access cannot bypass the
backend gate. Showing restores current product behavior. Disabling preserves all
catalog rows and returns to hidden. The complete ten-step proof slice succeeds.

**Non-goals.** Generic StorefrontSection persistence, custom domains,
Organization discovery, welcome copy, CMS/page builder, ordering UI, product
detail redesign, and a second public capability.

**Stop conditions.** Do not merge to `develop` while any auto-deployed existing
storefront database lacks an explicit OP-04 row. Do not promote to production
until production received the OP-04 schema-only release, a human selected and
initialized its state, and a read-only verification confirms it. Stop if the
frontend condition is not backed by the direct product API gate.

**Likely PR title.** `feat: enforce product commerce storefront presentation`

**After merge.** The complete first operator proof is implemented. Product
preparation/ProductImage and Team remain separately bounded next slices.

## 6. Schema and migration strategy

The schema expands in four additive migrations. OP-01 adds an empty membership
table; OP-02 adds an empty audit table; OP-03 adds an empty offer table; OP-04
adds an empty Product Commerce configuration table. None alters or seeds User,
Organization, Product, ProductImage, stock, portable identity, catalog receipts,
or import history.

Final constraints are safe at table creation, so no nullable transitional role,
status, capability, or presentation columns are needed. The only nullable fields
represent real offer lifecycle timestamps. The last-owner invariant and the
Product Commerce transition invariant both need transactional services;
`disabled + shown` also gets a database check because it is row-local.

Use `PROTECT` for Organization/User relations whose deletion would destroy
membership, offer provenance, or audit identity. Do not add a global `user_type`,
`is_employee`, `is_customer`, `owner_id` on Organization, or permission JSON on
membership.

Each schema packet must include migration-executor coverage for a populated
pre-migration database and `makemigrations --check`. Locking and concurrent
last-owner/capability tests run on PostgreSQL, not SQLite.

## 7. Existing-storefront backfill strategy

Use an expand/initialize/enforce rollout:

1. Merge and deploy OP-04 without changing the public endpoint or frontend.
2. A human with active superuser credentials inspects the actual configured
   storefront and chooses exactly one state: `enabled-shown`, `enabled-hidden`,
   or `disabled-hidden`.
3. That human uses the OP-04 Admin initializer, supplies current password,
   reason, and exact Organization-ID confirmation, then verifies the persisted
   state and audit event read-only.
4. Repeat for development and production. Production may require a dedicated
   OP-04-only promotion before OP-07 is eligible for production.
5. Only after the target environment is initialized may OP-07 merge/deploy and
   make that row authoritative for public output.

The plan deliberately does not choose the current storefront's state. Choosing
`enabled-shown` preserves today's product display; choosing either hidden state
intentionally changes it. Product existence, `Product.is_active`, Organization
status, environment name, and the old endpoint behavior are evidence to inspect,
not permission to fabricate the answer.

If OP-07 encounters a configured Organization without a row, it returns a
specific 503 and stops public data representation. This is an explicit rollout
failure, not a silent hide or expose default. New Organizations are different:
absence is their normal disabled/hidden semantic until an authorized Owner
enables Product Commerce.

The required human input is therefore: **for each existing deployed configured
storefront Organization, select its initial Product Commerce state and authorize
the OP-04 initializer.** That decision must be recorded before OP-07 merge for
development and before OP-07 promotion for production.

## 8. Authentication and authorization sequencing

OP-01 makes operator requests stricter than ordinary account requests without
changing public/customer login. Every operator request reads live User,
verification, security generation, Organization, membership, owner-health, and
permission state. Ten-minute access-token expiry is not a revocation delay for
operator endpoints.

OP-02 adds the missing recent credential event. A five-minute signed proof is a
second gate for configuration changes; it is not a role or permission. Binding
it to the JWT token-family session ID closes the current gap where account-wide
generation alone cannot distinguish concurrent browser sessions. MFA remains
deferred and is not simulated with a password prompt.

First-owner acceptance requires normal authenticated, active, verified identity
and token possession, but not the capability-change recent-auth purpose.
Capability state mutations require the recent proof. Public reads require no
membership and see only public state.

## 9. Backend and API sequencing

Keep API ownership aligned with domains:

- `accounts` owns identity, JWT family, and reauthentication proof issuance.
- `organizations` owns membership, operator authorization context, first-owner
  bootstrap, and Organization audit storage.
- `catalog` owns Product Commerce configuration, transitions, Products, and
  ProductImage domain rules.
- the public storefront description composes safe descriptors from capability
  providers; it does not update Product Commerce or inspect operator grants.

Views parse and serialize. Domain services lock, authorize, validate, mutate,
and audit. Route IDs select requested scope but never establish authority. Public
description and direct Product endpoints call the same Product Commerce public
eligibility function so their answers cannot diverge.

## 10. Frontend sequencing

OP-03 introduces only the acceptance route needed to establish an Owner. OP-05
then splits public and operator routes and adds a read-only shell. OP-06 adds the
first operator mutation UI. OP-07 finally turns the public body into a composed
set of backend-described sections.

Keep the access token and recent-auth proof in memory. The existing HttpOnly
refresh cookie remains unchanged. Preserve public login intent: opening Login
from the storefront does not redirect an operator away from shopping, while an
explicit `/operator/...` intent resumes after authentication. Do not place all
auth, routing, operator shell, and storefront composition logic permanently in
one growing `App.tsx`; extract page/API/type boundaries as each packet requires.

Products and Team remain names in the approved information architecture, but
the first proof shell renders only Organization and Capabilities because those
are the implemented destinations. A dead Products link would confuse the public
catalog with an authorized operator catalog; a dead Team link would imply a
workflow that does not exist.

## 11. Test strategy

Each packet runs focused tests plus the full relevant suite. Required final
backend evidence includes:

- Organization A/B membership, query, mutation, and public isolation;
- the exact four-role permission matrix and unknown-permission denial;
- last-active-owner protection, including concurrent transitions;
- accepted first-Owner bootstrap and rollback/replay behavior;
- unverified operator and stale security-generation denial;
- recent proof expiry, Organization/session binding, and no elevation;
- every capability transition, invalid disabled/shown state, atomic disable
  clearing presentation, concurrent transitions, replay, and audit coupling;
- explicit initializer refusal/default preservation;
- public description plus direct product enforcement for absent, disabled,
  hidden, shown, inactive, and wrong-Organization cases.

Required final frontend evidence includes:

- acceptance, intended operator route, Organization chooser/context, and
  permission-filtered navigation;
- all capability state/control interactions and recent-auth recovery;
- no Product request and no Product section while disabled/hidden;
- shared header/auth behavior with zero sections;
- current Product loading, error, empty, and card behavior when shown.

Run transactional and lock tests against PostgreSQL. For each implementation PR
run backend pytest and Django checks/migration checks when backend changes;
Vitest, ESLint, and production build when frontend changes; `git diff --check`;
and the normal CI image validation. jsdom does not prove browser history or
network behavior, so OP-07 also needs real-browser UAT and deployed state/network
verification before claiming the slice accepted.

## 12. Human decision gates

Only one unresolved human decision blocks this proof slice: the initial state of
each existing configured storefront. It is required between OP-04 deployment and
OP-07 merge/promotion as described above.

The following remain deferred and do not block OP-01 through OP-07:

- Organization-level copy when no public sections exist;
- future public domain/Organization routing topology;
- the first non-product storefront section and who orders sections;
- ownership-dispute evidence and exceptional recovery policy;
- MFA factor enrollment and recovery;
- technical-support merchant-data policy and audit retention/readership;
- real staff job-fit refinements;
- future accepted-order obligations while disabling capabilities.

The safe proof defaults remain a clean shared shell with no invented empty copy,
the current shown-empty Products message when an operator deliberately exposes
an empty catalog, no exceptional ownership recovery UI, no MFA-dependent
delegated actions, and no future-domain permissions.

## 13. Risks and stop conditions

The main risks are unauthorized cross-Organization access, stale JWT authority,
ownerless Organizations, non-atomic audit, an Admin or direct endpoint bypass,
and accidental storefront publication state. The packet stop conditions above
are release controls, not optional cleanup.

Additional sequence-wide stops:

- Do not create a global User type or Customer/employee flag to simplify route
  selection.
- Do not make superuser a silent operator bypass.
- Do not copy permission arrays into JWTs or membership rows as authority.
- Do not expose Team, Product writes, ProductImage upload, portability, or future
  domains to make the first shell appear complete.
- Do not introduce a generic capability or StorefrontSection schema for one
  Product Commerce contribution.
- Do not accept a capability UI whose direct API can be bypassed or whose direct
  public Product endpoint ignores presentation.
- Do not merge OP-07 into an environment-triggering branch before explicit
  existing-storefront initialization.
- Reconcile migration numbers and catalog locks again if T12 or another catalog
  packet lands before OP-04.

## 14. Definition of complete proof slice

The slice is complete only when one reviewed environment demonstrates all of
the following with backend tests, frontend tests, and the stated UAT:

1. An active superuser creates an active Organization and a first-Owner offer;
   no capability or membership is inferred.
2. The intended active verified User explicitly accepts, producing exactly one
   active Owner membership and transactional audit.
3. Normal login and live operator checks resolve only that User's Organization,
   role, and exact permissions.
4. The User reaches `/operator/organizations/<id>/` and sees Organization and
   Capabilities without receiving Django Admin/platform authority.
5. Product Commerce is disabled/hidden for the new Organization.
6. Recent authenticated enable produces enabled/hidden and does not publish.
7. Recent authenticated show produces enabled/shown and audits the change.
8. The public description includes Product Commerce and the current eligible
   Products behavior renders.
9. Hide removes the entire Products section and the browser makes no Product
   collection request; direct API access also fails closed.
10. Disable returns to disabled/hidden atomically without changing any Product,
    ProductImage, stock, identity, or history row.

Completion does not imply Team, Product management, ProductImage upload,
Customer, Orders, Payments, Inventory UI, Scheduling, multi-domain routing,
Catalog Portability browser UI, Storefront Content, or generic composition.

## 15. Recommended first Luna implementation prompt

Use the following prompt exactly for the first implementation packet:

```text
Implement OP-01 only: Organization membership and authorization policy for Commerce Architect.

Repository: /home/forge/dev/repos/commerce-architect

Create an isolated worktree and focused feature branch from the latest origin/develop. Do not alter the user's current checkout. Open no PR and perform no merge unless separately asked.

Authoritative packet contract for this task:
- /home/forge/dev/repos/commerce-architect-operator-plan/docs/drafts/operator-experience/IMPLEMENTATION_PLAN.md, section "OP-01 — Organization membership and authorization policy"
- /home/forge/dev/repos/commerce-architect-operator-plan/docs/drafts/operator-experience/OPERATOR_EXPERIENCE_AUTHORIZATION.md for the selected fixed-role and ownership invariants
- /home/forge/dev/repos/commerce-architect-operator-plan/docs/drafts/operator-experience/DECISIONS.md, D01–D03 and D06, only where OP-01 references them

Those files are draft-only planning material in the separate operator-planning worktree. Read them there; do not merge, copy, or promote the drafts into develop as part of OP-01.

Use the current repository implementation as runtime truth if an old baseline statement in a draft is stale. Do not broaden repository discovery or re-decide settled architecture.

Scope:

1. Add OrganizationMembership in backend/organizations with:
   - UUIDv4 primary key, non-editable
   - organization ForeignKey to Organization with PROTECT and related_name="memberships"
   - user ForeignKey to Django User with PROTECT and related_name="organization_memberships"
   - required role with exact values: owner, administrator, manager, staff
   - required status with exact values: active, suspended, revoked
   - created_at and updated_at
   - unique constraint on organization + user
   - database check constraints for role and status
   - Organization and User immutable after insertion
   - no seeded rows and no raw Django Admin registration

2. Add a code-defined fixed permission vocabulary and exact role mapping:
   - all roles: organization.view, organization.members.leave, product_commerce.products.view
   - Owner and Administrator: organization.settings.view, organization.settings.edit, organization.members.view, organization.members.invite, organization.members.manage, organization.capabilities.view, organization.capabilities.manage, product_commerce.products.edit, product_commerce.images.manage, product_commerce.presentation.manage
   - Owner only: organization.administrators.manage, organization.ownership.manage
   - Manager additionally: product_commerce.products.edit, product_commerce.images.manage
   - Staff receives no additional grants
   Use explicit permission strings, no numeric hierarchy, wildcard, Django group, copied database grants, custom roles, or per-user overrides. Unknown permission names fail closed.

3. Add one reusable Organization operator authorization resolver. Given the authenticated User, validated access token, explicit Organization ID, and requested permission, it must require:
   - authenticated active User
   - current verified email using the existing accounts verification service
   - access-token session_generation equal to the live AccountSecurityState generation, including valid current generation zero
   - explicit active Organization
   - active OrganizationMembership for that User and Organization
   - at least one active Owner membership linked to an active User
   - the requested exact fixed permission
   It must return a typed context with Organization, membership, role, and immutable resolved permission set. It must not use STOREFRONT_ORGANIZATION_ID, leak inaccessible Organizations, or allow a superuser bypass.

4. Add a transaction-only membership transition validator/helper that locks the Organization and rejects any role/status transition that would leave no active Owner membership linked to an active User. Invitations/offers do not exist in this packet and do not count. Zero-owner Organizations must remain representable for later trusted bootstrap. Establish and document the new lock order: actor User, AccountSecurityState, Organization rows in ascending ID order, membership rows, domain rows, audit insert. Do not change unrelated catalog/import behavior in this packet.

5. Create the next organizations migration on the actual branch. Do not assume its number if the graph changed. It must preserve every existing Organization/User/catalog row and create no membership.

Tests:

- Use the repository's pytest/pytest-django conventions and PostgreSQL for transaction/locking behavior.
- Cover the exact four-role matrix and unknown permission denial.
- Cover active/suspended/revoked membership, inactive User, inactive Organization, missing membership, superuser without membership, Organization A/B isolation, unverified current email, stale security generation, and valid current generation zero.
- Cover multiple equal Owners and last-active-owner rejection.
- Add a real concurrent test in which two transitions against the final two active Owners cannot leave the Organization ownerless.
- Add migration preservation/no-seed coverage.

Non-goals:

- no bootstrap or invitation model/API/UI
- no first-owner acceptance
- no recent-authentication endpoint or MFA
- no audit model
- no capability persistence
- no operator route/frontend work
- no Team or Customer work
- no changes to public storefront or Product behavior
- no Catalog Portability work, including T13 or changes to T12

Stop and report only for a concrete architecture contradiction: the latest base already contains a conflicting membership/role model, Organization/User ownership semantics conflict with this contract, or PostgreSQL serialization cannot prove the last-owner invariant. Do not stop for routine implementation choices, create a second concept, or use a process-local lock.

Run focused tests, the full backend suite, Django checks, migration checks, and git diff --check. Report changed files, migration behavior, test/check results, and any material limitation. Do not implement OP-02 or later packets.
```
