# First Operator Experience implementation plan

**Status:** Working implementation plan, originally drafted 2026-09-11. OP-04,
OP-05, OP-06 and OP-07 have dedicated implementation contracts. The
repository inventory in §2 and retained packet provenance describe the original
planning baseline. Implementation and deployment require separate authorization.

## 1. Executive recommendation

OP-01 (Organization membership and authorization policy) and OP-02 (audit and
recent-authentication primitives) provide the existing foundations. OP-05
(operator authentication, access context and management interface) and OP-04
(Product Commerce state and domain services) are implemented. Execute the
remaining packets in this order:

1. **OP-06 — Product Commerce capability controls**
2. **OP-07 — Public storefront description and conditional Products section**
3. **OP-03 — Accepted first-Owner bootstrap**, followed by clean-installation sandbox validation.

Seven packets are justified because the existing storefront needs an expand,
explicitly configure, enforce rollout. Combining schema introduction, data
selection, public enforcement, and frontend rendering would make a single merge
capable of silently changing the live storefront. Separating the reusable
membership, authentication, audit, and bootstrap foundations also keeps each PR
small enough to review and to run independently.

OP-06 exposes native capability management independently of automated first-Owner
bootstrap. The development storefront must have its chosen state recorded
through OP-06 before OP-07 can merge into an auto-deploying `develop` branch.
Verify the chosen state in each target environment before promoting OP-07 there.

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
9. Preserve the current public header and login/register direction. The
   Organization-scoped management workspace runs at `/manage` inside the existing SPA.
10. Every packet gets its own branch and PR into `develop`, passes the relevant
    repository checks, and leaves the application runnable if later packets are
    delayed.

## 4. Packet sequence overview

| Packet | Primary result | Migration | Depends on |
| --- | --- | --- | --- |
| OP-01 | Membership schema, fixed permissions, operator eligibility, last-owner invariant helper | `organizations` next migration (`0002` on the inspected baseline) | Current `develop` |
| OP-02 | Immutable audit events and five-minute, session-bound password reauthentication | `organizations` next migration (`0003` if sequential) | OP-01 |
| OP-05 | [Operator sign-in, access context and read-only workspace at `/manage`](requirements/OP-05.md) | None | OP-01, OP-02 |
| OP-04 | [Product Commerce state, transition service and explicit storefront initialization](requirements/OP-04.md) | `catalog` next migration (`0006` on the inspected baseline) | OP-01, OP-02; reconcile current catalog head |
| [OP-06](requirements/OP-06.md) | Authorized native initial configuration and enable/disable/show/hide controls | None | OP-02, OP-04, OP-05 |
| OP-07 | Backend storefront description, direct product enforcement, and conditional Products rendering | None | OP-04, OP-06, verified explicit configuration in each target environment |
| OP-03 | Superuser-issued first-Owner offer and explicit verified-user acceptance | `organizations` next migration (`0004` if sequential) | OP-01, OP-02; integrate with the OP-05 workspace |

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
require an explicit Accept action. After successful acceptance, the frontend may open `/manage`,
where OP-05 retrieves current access context and establishes the workspace.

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
the User can then enter the existing management workspace. Acceptance does not
enable a business capability.

### OP-04 — Product Commerce state and explicit storefront initialization

[OP-04.md](requirements/OP-04.md) is the authoritative implementation contract.
It defines the schema-only configuration migration, authorized and audited
first and subsequent transitions with operation UUID replay through one
operator-authorized domain service.
OP-01 and OP-02 supply the authorization and audit foundations. OP-03 remains
deferred. OP-05 and the public storefront retain their current behavior. Record
the selected existing-storefront state before applying the OP-07 rollout gate.

### OP-05 — Operator authentication, access context and management interface

[OP-05.md](requirements/OP-05.md) is the authoritative implementation contract.
It defines operator sign-in at `/manage`, the read-only access-context endpoint,
Organization selection and the Organization and Capabilities areas through
internal application navigation at `/manage`. The packet
uses OP-01 and OP-02 and has no dependency on OP-03 bootstrap or OP-04 capability
configuration. It introduces no migrations.

### OP-06 — Product Commerce capability controls

[OP-06.md](requirements/OP-06.md) is the authoritative implementation contract.
It specifies the operator APIs, permission-driven controls, recent
authentication, testing and independent acceptance. Reuse OP-01, OP-02, OP-04
and OP-05. An eligible operator can record the first explicit state and
subsequent transitions through the same audited domain service in Management.
Public behavior remains under existing rules until OP-07.

Commerce Architect Management is the authoritative surface for ordinary
business operations. Existing Django Admin functionality and security remain
in place for privileged technical administration and recovery. Trusted
installation-level portability retains its separate authority.

**Expected migration.** None. Refer a demonstrated dependency to human review.

**Likely PR title.** `feat: add product commerce capability controls`

### OP-07 — Public storefront description and conditional Products section

[OP-07.md](requirements/OP-07.md) defines the authoritative implementation contract
for public eligibility, API responses, browser refresh and rollout evidence.
The [implementation record](requirements/OP-07.md#implementation-record) tracks
the implementation PR's validation. Independent OP-07 acceptance is **NOT RUN**.
Merge remains on hold pending the documented development rollout gates.

**Objective.** Make the backend describe public storefront sections, enforce
Product Commerce exposure on direct product requests, and render/fetch Products
only when its section is eligible.

**Why this boundary is safe.** Backend enforcement and frontend composition
change together. Existing storefronts require an explicit decision recorded in
Management before rollout. A valid active storefront with no configuration
serves the disabled/hidden public default.

**Dependencies.** OP-04 and OP-06 must be deployed first in each target
environment. Before merge to an auto-deploying branch, verify the configured
storefront has the intended explicit row recorded through OP-06 Management.
Development must pass first. Promote a release containing OP-04 and OP-06 to
production and verify its recorded configuration before promoting OP-07.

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

An active configured Organization exposes Product Commerce only when it is
installed and its explicit row is enabled/shown. An absent row defaults to
disabled/hidden and produces HTTP 200 with `{"sections":[]}`. Public reads
create no configuration or audit records and emit no operational error solely
for absence. Public descriptors carry no operator permissions, disabled
capability facts, readiness details or retained data counts. Section placement
is fixed in code.

Update `GET /api/products/` to apply the same backend public eligibility.
An absent configuration or a hidden capability returns HTTP 404
`storefront_section_unavailable` without Product serialization. Enabled/shown
retains the existing active physical Product serializer and
loading/error/empty/card behavior. Missing or invalid storefront Organization
scope retains the existing unavailable behavior. An inactive Organization
returns an empty description and keeps the existing Product 503. Genuine read
failures follow normal server error handling.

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

**Tests required.** Cover configured Organization isolation, missing or invalid
configured IDs and inactive Organizations. Verify that absent configuration,
disabled/hidden and enabled/hidden return an empty description and direct
Product 404. Enabled/shown returns the descriptor and current eligible products,
excluding inactive and service Products. In the browser, verify the
description-first request, complete Products omission while unconfigured or
hidden, the existing header and account controls, and current shown Product
states. Verify the valid hidden response pair in deployment smoke checks.
Exercise the full state sequence and observe network requests in deployed UAT.

**Acceptance criteria.** After Hide commits, the next public entry or refresh
omits the whole Products section and its data request. Direct
`/api/products/` access enforces the same eligibility decision. Showing
restores current Product behavior. Disabling preserves all catalog rows and
returns to hidden. A fresh storefront with no capability configuration serves
a clean shell. The complete ten-step proof slice succeeds.

**Non-goals.** Generic StorefrontSection persistence, custom domains,
Organization discovery, welcome copy, CMS/page builder, ordering UI, product
detail redesign, and a second public capability.

**Stop conditions.** Do not merge to `develop` while any auto-deployed existing
storefront database lacks the intended explicit row. Before production
promotion, verify that OP-04 and OP-06 are deployed there and that an
authorized operator has recorded the agreed state through Management. Stop if the
frontend condition is not backed by the direct product API gate.

**Likely PR title.** `feat: enforce product commerce storefront presentation`

**After merge.** The public storefront proof can be validated with a prepared
development Owner. Automated first-Owner bootstrap and clean-installation
sandbox validation follow. Product preparation/ProductImage and Team remain
separately bounded slices.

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

## 7. Existing-storefront configuration and rollout

1. Deploy OP-04 for schema and domain services, then OP-06 for native
   capability management. Both leave public Product behavior unchanged.
2. Confirm the active Organization associated with the installation and obtain
   the platform owner's intended state in that environment. For OP-03 conversion
   of existing deployments, follow the [verified legacy association procedure](requirements/OP-03.md#railway-rollout). An
   authorized operator opens that Organization's Capabilities area in
   `/manage` and completes the usual recent-authentication check.
3. Use **Keep disabled** to record disabled/hidden or **Enable** to record
   enabled/hidden when no row exists. For enabled/shown, enable first and then
   show. If a row already exists, use the same controls to reach the intended
   state. Verify the final explicit row, flags and corresponding audit
   events for the configured Organization. A row created by Enable alone
   does not satisfy an intended enabled/shown choice.
4. Verify development before merging OP-07 to an auto-deploying branch. Deploy
   a release containing OP-04 and OP-06 to production and verify its state
   before promoting OP-07 there. Apply the same gate to each other target
   environment before enabling enforcement.

Once OP-07 enforces the public policy, enabled/shown preserves the current
display of eligible Products. An absent row and either hidden state omit the
Products section and return the same direct Product 404. In operator reads,
an absent row continues to report disabled/hidden with the configured marker
unset.

An unconfirmed target or intended state blocks rollout to an existing
storefront. Verify owner intent, the explicit row and its associated audit
evidence independently of successful deployment smoke checks. Product
existence, `Product.is_active`, Organization status and the old endpoint
behavior provide context for the decision.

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
and audit. Organization IDs supplied to APIs select requested scope but never establish authority. Public
description and direct Product endpoints call the same Product Commerce public
eligibility function so their answers cannot diverge.

## 10. Frontend sequencing

OP-05 introduces dedicated management sign-in and a read-only workspace.
OP-04 establishes capability state before OP-06 adds the first operator
mutation UI, including the first explicit configuration. OP-07 composes the
public body from backend-described sections.
OP-03 then adds the first-Owner acceptance route for the clean-installation proof.

Keep the access token and recent-auth proof in memory. The existing HttpOnly
refresh cookie remains unchanged. Preserve public login intent: opening Login
from the storefront does not redirect an operator away from shopping, while an
explicit `/manage` route intent resumes after authentication. Do not place all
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
- authorized first enable and disable, explicit-row detection, and migration default preservation;
- public description plus direct product enforcement for absent, disabled,
  hidden, shown, inactive, and wrong-Organization cases.

Required final frontend evidence includes:

- acceptance, intended operator route, Organization chooser/context, and
  permission-filtered navigation;
- all capability state/control interactions and recent-auth recovery;
- no Product request and no Product section while unconfigured or hidden;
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
each existing configured storefront. It must be recorded by an authorized
operator after OP-06 deployment and verified before OP-07 merge/promotion.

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
ownerless Organizations, non-atomic audit, bypass of native operator authorization,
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
  existing-storefront configuration through Management.
- Reconcile migration numbers and catalog locks again if T12 or another catalog
  packet lands before OP-04.

## 14. Definition of complete proof slice

After OP-03, clean-installation sandbox validation covers the complete proof
below with backend tests, frontend tests and UAT. Earlier packets use a
prepared development membership and have their own acceptance gates.

1. An active superuser creates an active Organization and a first-Owner offer;
   no capability or membership is inferred.
2. The intended active verified User explicitly accepts, producing exactly one
   active Owner membership and transactional audit.
3. Normal login and live operator checks resolve only that User's Organization,
   role, and exact permissions.
4. The User opens `/manage`, establishes the new Organization as the context,
   and sees Organization and Capabilities without receiving Django Admin/platform authority.
5. The valid active storefront Organization has zero configured or enabled
   capabilities. Management reports **Not configured**. The browser serves the
   clean shell without a Product request. The description returns HTTP 200 with
   `{"sections":[]}` and a direct Product request returns HTTP 404
   `storefront_section_unavailable`. Public reads leave configuration and audit
   records untouched.
6. Recent authenticated Enable records the first explicit enabled/hidden state
   without publishing.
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
