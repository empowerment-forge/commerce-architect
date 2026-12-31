# INV-01 — Invoicing MVP

## Objective and dependencies

Give authorized operators an Organization-scoped Management workspace to create, find, edit, issue, duplicate, void, download and email invoices. Commerce Architect owns the invoice and its history. Invoicing is core Management functionality and runs independently of CIAM, Product Commerce, Scheduling, Stripe and other optional capabilities. Deliver Contacts first and use its approved interface. Confirm the proposed product choices before implementation. [Invoicing design](INVOICING.md) · [Contacts design](../contacts/CONTACTS.md) · [CT-01](../contacts/CT-01.md) · [Design decisions for review](#design-decisions-for-review)

## Existing implementation baseline

| Area | Reuse |
| --- | --- |
| Persistence and authorization | Use Django and PostgreSQL, the Organization ownership boundary, code-owned permission map and live operator resolver. Keep transport validation in DRF serializers and invoice rules in a domain service. Use the existing authenticated write lock order and append-only audit service. [Architecture](../../../ARCHITECTURE.md) · [Models](../../../../backend/organizations/models.py) · [Permissions](../../../../backend/organizations/permissions.py) · [Authorization](../../../../backend/organizations/authorization.py) · [Lock order](../operator-experience/IMPLEMENTATION_PLAN.md#3-implementation-principles) · [Audit](../../../../backend/organizations/audit.py) |
| Management and API | Extend the access-context response, existing Management workspace and shared authenticated requester. Follow operator routing and private error conventions. Extend the requester for binary responses, DELETE and multipart uploads. [Operator API](../../../../backend/organizations/capability_views.py) · [Access context](../../../../backend/organizations/views.py) · [Workspace](../../../../frontend/src/pages/OperatorWorkspace.tsx) · [API client](../../../../frontend/src/api/client.ts) |
| Email | Use Django's configured default mailer and sender. First Owner invitation delivery is a precedent for committing before transport and recording submission or failure. The local readable console backend prints message text. Verify attachments with the Django test outbox and an approved development mailbox. [Mailer settings](../../../../backend/config/settings.py) · [Invitation delivery](../../../../backend/organizations/bootstrap.py) · [Console mail backend](../../../../backend/accounts/mail.py) |
| Money and documents | Follow the existing Decimal persistence pattern and reuse Pillow and the catalog's bounded image-validation approach. Deliver invoice artifacts over authenticated routes because the current catalog helper creates public media URLs. Select a renderer for the existing backend image. [Catalog model](../../../../backend/catalog/models.py) · [Image validation](../../../../backend/catalog/media.py) · [Media delivery](../../../../backend/media_storage/delivery.py) · [Backend dependencies](../../../../backend/requirements.in) |

## Persistence and migrations

Add an Invoicing domain in the existing backend with additive Django migrations based on the current Organization migration graph. Apply cleanly to fresh and populated PostgreSQL databases. Existing Organizations start with an empty invoice list and default settings. Create settings on the first authorized write that needs them, without a seed or backfill.

| Record | Contract |
| --- | --- |
| Invoice settings | One row per Organization. Store letterhead defaults, optional validated graphic, configured `starting_number` and the next number to allocate. Default the start to 1. Protect the Organization reference. |
| Invoice | Immutable server-generated UUID and Organization FK with `PROTECT`. Store `status` (`draft`, `issued`, `void`), draft `revision`, optional official `number`, invoice date, reference, bill-to and letterhead snapshots, terms, notes and payment instructions, currency and calculated amounts. Store creation, update, issuance and void timestamps as applicable. |
| Invoice line | Owned by the Invoice, with stable order, description, decimal quantity, decimal unit price and calculated extended amount. Use an internal key and a position unique within the Invoice. Derive scope and lifecycle rules from the parent. |
| Issued PDF | One immutable artifact per issued invoice. For the proposed MVP, keep bounded PDF bytes in a private one-to-one PostgreSQL record so list and detail queries can omit the bytes. Retain it after voiding. |
| Email attempt | Associate a unique client-generated operation UUID with one Invoice, requesting actor, recipient, status and attempt timestamps. Keep delivery records independent of the invoice content and lifecycle. |

Enforce valid statuses, positive official numbers, uniqueness of `(organization, number)` for numbered invoices, and state-dependent presence of the number and lifecycle timestamps. Drafts have neither a number nor issue or void timestamps. Issued and Void records have a number and issue timestamp, and only Void has a void timestamp. Enforce nonnegative money and positive line quantities. Index Organization-scoped list and detail access. Use the domain service to enforce immutable ownership, issued contents, retained numbers and the presence of the PDF at issuance. Draft deletion removes its lines in the same transaction.

## Organization access

Require JWT Bearer authentication and the live operator policy on every endpoint, including search, download, settings and retries. Authorize the Organization from the route before record lookup. Scope invoices, line items, artifacts and attempts to that Organization. Use existing checks for active and currently verified identity, current token generation, active Organization and membership, an active Owner linked to an active User, and exact grants. Django staff and superuser flags confer no Invoicing access. Include the `invoicing` area in operator access context when the Organization grants `invoices.view`. [OP-01](../operator-experience/requirements/OP-01.md) · [OP-05](../operator-experience/requirements/OP-05.md)

| Proposed permission | Actions | Proposed roles |
| --- | --- | --- |
| `invoices.view` | List, search, detail and permitted PDF downloads | Owner, Administrator, Manager, Staff |
| `invoices.edit` | Create, patch and delete drafts, and duplicate invoices | Owner, Administrator, Manager |
| `invoices.issue` | Issue a saved Draft | Owner, Administrator, Manager |
| `invoices.void` | Void an issued invoice | Owner, Administrator |
| `invoices.send` | Submit or resend invoice email | Owner, Administrator, Manager |
| `invoices.configure` | Read and update Invoicing settings and manage the letterhead graphic | Owner, Administrator |

All actions require `invoices.view` as well as any action-specific grant. Recheck authority within write transactions using the established lock order. Require explicit operator confirmation for issue, void, draft deletion and email. Confirm the grant matrix and whether any action requires OP-02 recent authentication. Contacts applies its own grants to contact lookup and save. [OP-02](../operator-experience/requirements/OP-02.md) · [CT-01 access](../contacts/CT-01.md#organization-access)

## REST API

Use `/api/operator/organizations/{organization_id}/invoices/` with positive Organization IDs, UUID invoice IDs and trailing slashes. Use JSON except for graphic upload and successful PDF download. Paths below are relative to the collection.

| Method and path | Grant beyond view | Request and result |
| --- | --- | --- |
| `GET` collection | — | Optional `page` and `status`. HTTP 200 with a page of summaries. |
| `POST search/` | — | JSON with string `query` and optional `page` and `status`. HTTP 200 with the same filtered page shape. Search terms stay in the body. |
| `POST` collection | `invoices.edit` | Writable invoice fields. HTTP 201 with the new Draft detail. |
| `GET {id}/` | — | HTTP 200 with full detail. |
| `PATCH {id}/` | `invoices.edit` | Current `revision` and at least one writable field. HTTP 200 with saved Draft detail. |
| `DELETE {id}/` | `invoices.edit` | Current `revision` as a query parameter. HTTP 204 for deletion of a Draft. |
| `POST {id}/issue/` | `invoices.issue` | JSON with current `revision`. HTTP 200 with Issued detail. |
| `POST {id}/void/` | `invoices.void` | Empty JSON object. HTTP 200 with Void detail. |
| `POST {id}/duplicate/` | `invoices.edit` | Empty JSON object. HTTP 201 with the new Draft detail. |
| `GET {id}/pdf/` | — | HTTP 200 with the frozen PDF for Issued or Void. |
| `POST {id}/email/` | `invoices.send` | JSON with `operation_id` (UUID) and `recipient`. HTTP 201 with the recorded attempt, or 200 for a replay. |
| `GET`, `PATCH settings/` | `invoices.configure` | HTTP 200 with letterhead defaults, `has_graphic`, `starting_number` and `starting_number_locked`. PATCH accepts letterhead defaults and/or starting number. |
| `POST`, `DELETE settings/graphic/` | `invoices.configure` | POST replaces the graphic from multipart field `graphic` and returns settings with HTTP 200. DELETE clears the default graphic and returns HTTP 204. |

- Scope before filtering or paging. Return `{results, page, has_more}` with up to 50 entries using the CT-01 page rules. Sort by creation time descending, then UUID, so editing or emailing does not move an invoice between pages. Filter by one lifecycle status when provided. Trim search strings up to 255 characters and match literal case-insensitive substrings of official number as displayed, reference, saved billing name or company. A blank query returns the filtered list. [CT-01 routes](../contacts/CT-01.md#routes-and-representations)
- Summaries include `id`, `number`, `status`, `invoice_date`, `due_date`, `reference_number`, `bill_to_display_name`, `currency` and `total_due`. Detail adds `revision`, composition fields, ordered lines with extended amounts, subtotal and adjustments, lifecycle timestamps, `has_graphic` and the last email attempt when present. An attempt summary contains `operation_id`, `status`, `requested_at` and `resolved_at`. Use ISO 8601 for dates and timestamps, decimal strings for money and quantities, and null for unassigned numbers, dates and attempt resolution timestamps.
- Reject malformed payloads, unknown fields, invalid parameters and client writes to server-owned values such as ownership, state, number, timestamps and totals. Use HTTP 400 `invalid_request` with applicable field errors, JWT HTTP 401, and HTTP 403 `operator_not_authorized`. For an authorized Organization, return the same HTTP 404 `invoice_not_found` for missing and foreign invoice IDs. Use HTTP 409 for invalid state (`invoice_state_conflict`), stale Draft revision (`invoice_revision_conflict`), locked or exhausted numbering (`invoice_numbering_locked` or `invoice_numbering_exhausted`), pending submission (`invoice_email_in_progress`), and conflicting attempt UUID use (`operation_id_conflict`). Return generic errors for unexpected persistence or PDF failure.
- Apply `Cache-Control: private, no-store` to matched routes, including errors and downloads. Keep customer and letterhead values, document bytes, recipients and search terms out of diagnostic logs, URLs and browser persistence. Render document input as text.

## Composition and validation

Allow incomplete Drafts. A new Draft starts at revision 1 with blank billing and optional text, no date or lines, zero adjustments and due-on-receipt terms unless supplied. Apply the letterhead defaults described below. Validate input types and bounds on save and enforce completeness on issue. Omitted PATCH fields retain their values. A supplied `bill_to`, `letterhead`, `terms` or `lines` replaces that value as a unit. Empty strings clear optional text, an empty array clears lines and null clears an optional Draft date. Validate and recalculate the merged record in one transaction. Increment `revision` on a changed save. Check the expected revision under lock before editing, deleting or issuing to prevent actions on stale drafts.

| Input | Proposed MVP contract |
| --- | --- |
| Business and bill-to snapshots | Copy current letterhead defaults into a new Draft, using the Organization name when business name is unset. Draft letterhead text is editable. `letterhead` has `business_name`, `address`, `phone` and `email`, all required on issue. `bill_to` has `name`, `company_name`, `address`, `phone` and `email`. On issue require an individual or business name and an address. Billing phone and email are optional. |
| Name and address format | Use `line1`, `line2`, `locality`, `region`, `postal_code`, `country`. Require line 1, locality and country on issue, with other components optional. Trim text, allow Unicode and apply existing email format validation when email is supplied. Limit names and street lines to 255 characters, locality, region and country to 100, postal code to 32, phone to 50 and email to 254. |
| Dates and terms | Require `invoice_date` on issue. For `terms.kind`, use `due_on_receipt` for a due date equal to the invoice date, `net_days` to add whole calendar `days` (1–3,650) to it, or `fixed_date` for a supplied `terms.date` on or after the invoice date. Require the applicable terms input on issue. Reject inapplicable parameters and invalid resulting dates. Display the terms and calculated `due_date` once its inputs are complete. |
| Lines | Allow up to 100 lines in a Draft and require at least one on issue. Each has a nonblank `description` of up to 500 characters, positive `quantity` up to `999999.999` with at most three fractional digits, and nonnegative `unit_price` with at most two fractional digits. Preserve array order. Entry is manual and works with an empty catalog. |
| Adjustments and currency | Propose USD as the single MVP currency. Store it on each invoice and display it consistently. Accept optional invoice-level `discount_amount` and `tax_amount` as nonnegative monetary inputs defaulting to `0.00`. Discount cannot exceed subtotal. The operator enters the tax amount. |
| Other content | Optional `reference_number` up to 100 characters. Optional plain-text `notes` and `payment_instructions` up to 2,000 characters each, preserving line breaks. |

Use decimal arithmetic in the backend. Accept unsigned plain decimal strings and reject JSON numbers, exponents, excess precision and overflow. Round each extended line amount (`quantity × unit_price`) half up to two decimals, sum the rounded amounts for subtotal, and calculate `total_due = subtotal - discount_amount + tax_amount`. Persist line amounts and all totals and adjustments at two decimals, with monetary inputs and results bounded by `999999999999.99`. Use those values consistently in API, browser and PDF. For example, two lines of `0.125 × 0.04` round to `0.01` each. With a `0.01` discount and `0.02` tax, the total due is `0.03`.

Validate the optional company graphic by decoding a single PNG or JPEG within byte and pixel bounds, stripping metadata and storing a normalized raster privately. Proposed bounds are 2 MiB of input, 2,000 pixels per side and 2 MiB after normalization. Settings changes affect defaults for new Drafts. A Draft copies the default graphic at creation and can set `graphic_action` to `use_current` or `remove` on save. Preserve the saved graphic when PATCH omits the action. Return a field error if `use_current` is requested when no graphic is configured. Issuance freezes the letterhead with the graphic.

### Contacts integration

Use the approved CT-01 list, search and detail contracts for the selected Organization. Copy the contact's individual and company names. Let the operator choose one postal address, phone and email from available entries, preselecting a sole entry. The resulting bill-to values remain editable. Treat contact preference as contact information, with invoice email initiated independently by the operator. Save invoice-owned billing snapshots so later Contact changes have no effect.

Manual entry is available to every invoice editor. Offer an explicit **Save to Contacts** action for manual entries when Contacts create is authorized. Reuse the approved Contacts form, validation and create endpoint. Prefill shared values and let the operator complete or correct names and labels. Save independently of the invoice, preserving the draft on a Contacts failure. Selecting or editing billing information leaves existing Contacts intact. Confirm CT-01's final grants, address mapping and labels before implementing the integration. [CT-01 validation](../contacts/CT-01.md#validation-and-writes) · [CT-01 review decisions](../contacts/CT-01.md#design-decisions-for-review)

## Lifecycle, numbering and audit

| State | Permitted actions with the applicable grant |
| --- | --- |
| Draft | Retrieve, edit, delete, duplicate and issue when complete. |
| Issued | Retrieve, download, email or resend, duplicate, and void. Content is immutable. |
| Void | Retrieve, download the original PDF for history, and duplicate to prepare a replacement. Retain the original number, snapshots, totals and PDF. |

- Start each Organization's sequence at its configured positive number, default 1. Propose 1–999,999,999, with changes allowed until the first successful issuance. Then advance by one per successful issuance. Serialize settings changes and number allocation with the established Organization lock, followed by the settings row and Invoice when both are needed. Enforce unique numbers in PostgreSQL. Different Organizations have independent sequences. Void keeps its number permanently. Report exhaustion without changing the Draft.
- Issue in one transaction. Recheck permission, lock the scoped Draft and numbering state, compare revision, validate completeness, render locally from frozen data and the allocated number, and persist the Issued state, immutable PDF, incremented counter and audit event. A validation, rendering, persistence or audit failure rolls back the entire operation including the number allocation. A repeat with the same revision on an Issued invoice returns its detail without another allocation. A stale revision or Void state yields a conflict. Issuance performs no mail handoff.
- Void changes lifecycle metadata and appends an audit event. A repeat void returns the same Void detail. Correct an issued invoice by voiding it, duplicating it and issuing the edited replacement with a fresh number. Duplicate copies snapshots, terms, lines and adjustments into a new editable Draft. Clear invoice date, fixed due date and reference for operator review, and start with no number, issuance or void timestamps, PDF or email attempts. Record the source UUID in the duplicate audit.
- Record actual settings, draft and lifecycle changes with `append_audit_event()` and stable allowlisted actions. Record actor, Organization and Invoice UUID or settings target, with safe metadata such as previous/new state, assigned number and duplicate source ID as applicable. Keep invoice and contact values, recipients, graphics and PDFs out of audit state. Append a success event in the same transaction as its domain write, including draft deletion.

## PDF and email delivery

### Printable document

Use one backend template and a pinned renderer in the existing backend image. Render from local fonts and validated image bytes without external asset requests. Include frozen letterhead, invoice number/date, optional reference, bill-to, terms and due date, ordered line descriptions, quantities, unit prices, extended amounts, totals and optional footer. Verify Unicode, readable wrapping, repeated line headings and usable page breaks. Bound render time and propose a 5 MiB PDF limit. Verify that the supported invoice bounds fit and that the configured transport accepts the attachment after MIME encoding.

Return the stored bytes as `application/pdf` with an attachment filename derived from the official number. Download through the authenticated client. The stored PDF remains byte-identical after source contact, letterhead, template or invoice-state changes. Management labels a Void invoice when offering its original PDF.

### Submission, failures and resend

Email is an explicit action for an Issued invoice. Default the recipient field to the billing snapshot's email when present and require the operator to confirm one validated address. An explicitly entered alternate address leaves the invoice intact. Use Django `EmailMessage` and the configured sender with a plain subject and body. Attach the stored PDF bytes using the download filename and `application/pdf`. Propose a bounded synchronous handoff through the existing mail backend.

Reserve one attempt and record its request audit event in a short transaction before contacting the mail backend. Recheck current permissions and Issued state under the Invoice lock for a new attempt. An exact replay by the same actor for the same Invoice and recipient returns the attempt status after current scope and permission checks, including after a later void. A reused UUID with different inputs receives a generic conflict. Only the request that reserved the attempt submits it. Submit outside the transaction and store the outcome and its audit event together. Use a separate audit operation ID for the outcome, with the attempt UUID in safe metadata. Successful submission means the mail backend accepted the message for transport.

| Attempt status | Behavior |
| --- | --- |
| `pending` | Reservation made and outcome pending. Block another new send or void while the reservation is active. |
| `submitted` | Backend accepted the message. Confirm submission and allow an intentional resend with a new operation UUID. |
| `failed` | Handoff definitively failed. Preserve the Issued invoice and offer an explicit retry with a new operation UUID. |
| `unknown` | Transport or outcome persistence was interrupted and handoff is uncertain. Treat expired pending attempts as unknown using a bounded window aligned with mail and request timeouts. A new submission requires confirmation that it may duplicate an email. |

After an uncertain HTTP result, refresh detail first. If the operator still wants to submit the original request, resend it with the same operation UUID. This returns the existing attempt if it was reserved, or starts it if the request never reached reservation. A deliberate retry after definitive failure, a repeat after an unknown handoff, and a resend after submission each use a new UUID. Keep the invoice available for download and distinguish submission from definite failure or uncertain outcome. Email handling never changes the invoice state or number. Keep recipients and raw transport diagnostics out of audit payloads, errors and logs.

## Management workspace

- Introduce **Invoicing** when INV-01 functionality is available. Order permitted destinations **Contacts**, **Invoicing**, **Capabilities**, **Organization**, with Contacts remaining the default in eligible scopes. Reuse Organization selection, permission-driven navigation, session recovery and the existing Management route.
- Provide a paged list with search, lifecycle filter and clear Draft, Issued and Void labels. Show Draft in place of an unassigned number. Open detail on selection and preserve search/filter/page on return within the same Organization. Provide distinct loading, empty, no-results and retry states.
- Use a shared new/edit Draft form for billing source, letterhead, ordered lines, terms and totals. Show allowed lifecycle, PDF and email actions on detail. Confirm the recipient and show the last attempt status. Provide authorized controls for letterhead, graphic and starting number. Explain revision conflicts and let the operator review the latest saved version before applying changes again.
- Prevent repeated submissions while pending. Reload the list after an uncertain create or duplicate before offering another. Clear invoice data and drafts on Organization switch, access loss or sign-out, and ignore late results from prior searches, scopes or sessions. Keep fields, line controls, confirmations and feedback usable by keyboard and at narrow widths.

## Automated testing and validation

| Layer | Required coverage |
| --- | --- |
| Persistence, money and lifecycle | PostgreSQL migration tests for fresh and populated databases. Test rounding ties, scale and bounds, discount cap, terms and date rollover, line order, snapshot immutability and stale revisions. Prove separate Organization sequences, atomic issuance for concurrent drafts, one number when two requests issue the same Draft, issue/edit/delete contention, rollback on render or audit failure, retained Void history and duplication with no reused number. |
| Authorization and REST | Exercise real JWT requests, including revoked membership, stale generation and role grants. Verify Organization isolation and redacted private responses for list, search, details, writes, PDFs, email attempts and settings. Cover Contacts selection, explicit save, separate permission enforcement and draft preservation when a Contact save fails. |
| PDF and email | Verify PDF byte equality after source changes and void, private download headers, invalid graphic rejection and representative multi-page rendering. Use the Django test outbox and injected failures to verify recipient and MIME attachment, byte equality to download, zero sends on issuance, submission failure and unknown outcome, concurrent attempts, exact replay and UUID conflicts, and audit persistence with stable invoice state. |
| Frontend | Use Vitest and React Testing Library to cover tab appearance, default and grants, list/search/filter, recall/edit, contact selection and manual opt-in save, confirmation and conflict handling, void and duplication, authenticated download, email outcomes and stale responses. |

Run backend pytest, Django system and migration checks, frontend tests, ESLint and the production frontend build for implementation. Verify the renderer in the backend image. [Testing strategy](../../../TESTING_STRATEGY.md) · [Validation standards](../../../VALIDATION_STANDARDS.md) · [Operator API tests](../../../../backend/tests/test_operator_capabilities_api.py) · [Mail tests](../../../../backend/tests/test_installation_bootstrap.py)

## Independent acceptance

1. In development with optional capabilities disabled, confirm Contacts opens first and Invoicing is the second destination. Configure letterhead and a nondefault starting number. Save and recall a contact-populated Draft and a manual Draft. Use **Save to Contacts** on one manual entry.
2. Issue the first invoice and verify its number, amounts, due date and printable layout. Change the source contact and letterhead defaults, then verify the issued detail and PDF still match the original. Download and print a multi-page invoice to check its page breaks.
3. Send to a controlled mailbox and verify the attachment against the download. Exercise a failed handoff and explicit retry with the same invoice number. Void the invoice, locate its history, duplicate it, correct the new Draft and issue it with a fresh number.
4. Use a second Organization and a read-only role to verify isolation and action restrictions, including direct requests for a foreign invoice and PDF. Complete the main flow by keyboard at a narrow viewport. Record build, environment, outcomes and redacted evidence.

## Design decisions for review

| Decision | Proposed disposition |
| --- | --- |
| Permissions and authentication | Confirm the role grants for invoice access, issue, void, email and settings, and whether selected actions need recent authentication. |
| Contacts dependency | The tab rollout and optional Contact save are settled. Confirm CT-01's final read/create grants, validation and field mapping. An invoice remains independently editable and savable. |
| Money and dates | Confirm USD, two-decimal money, three-decimal quantities, line-level half-up rounding, fixed amount discounts and manual tax amounts. Confirm terms modes, date bounds and completeness rules. |
| Numbering | Confirm default and range, one numeric series per Organization and locking the starting number after first issuance. |
| Letterhead and PDF | Confirm Organization-level defaults, required sender and bill-to fields, graphic limits and private PostgreSQL retention for the immutable PDF. Select the renderer and attachment size limit against the supported invoice and transport bounds before implementation. |
| History and delivery | Confirm original PDF download for Void records, alternate recipient entry, configured sender and the synchronous submission and resend workflow for uncertain outcomes. |

## Explicit exclusions

Quoting, payment recording, receipts, partial payments, installments, Stripe and other payment integrations, automated tax determination, advanced reporting and customer-facing invoice access require separate requirements.
