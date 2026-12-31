# INV-01 — Invoicing MVP

## Objective and dependencies

Give authorized operators an Organization-scoped Management workspace to create, find, edit, issue, duplicate, void and email invoices, and to preview, download and print their PDFs. Commerce Architect owns the invoice and its commercial history. Invoicing is core Management functionality and runs independently of CIAM, Product Commerce, Scheduling, Stripe and other optional capabilities. Deliver Contacts first and reuse its scoped API. [Invoicing design](INVOICING.md) · [Contacts design](../contacts/CONTACTS.md) · [CT-01](../contacts/CT-01.md)

## Existing implementation baseline

| Area | Reuse |
| --- | --- |
| Persistence and authorization | Use Django and PostgreSQL, the Organization ownership boundary, code-owned permission map and live operator resolver. Keep transport validation in DRF serializers and invoice rules in a domain service. Use the existing authenticated write lock order and append-only audit service. [Architecture](../../../ARCHITECTURE.md) · [Models](../../../../backend/organizations/models.py) · [Permissions](../../../../backend/organizations/permissions.py) · [Authorization](../../../../backend/organizations/authorization.py) · [Lock order](../operator-experience/IMPLEMENTATION_PLAN.md#3-implementation-principles) · [Audit](../../../../backend/organizations/audit.py) |
| Management and API | Extend the access-context response, existing Management workspace and shared authenticated requester. Follow operator routing and private error conventions. Extend the requester for binary responses, DELETE and multipart uploads. [Operator API](../../../../backend/organizations/capability_views.py) · [Access context](../../../../backend/organizations/views.py) · [Workspace](../../../../frontend/src/pages/OperatorWorkspace.tsx) · [API client](../../../../frontend/src/api/client.ts) |
| Email | Use Django's configured default mailer and sender. First Owner invitation delivery is a precedent for committing before transport and recording submission or failure. Verify attachments with the Django test outbox and an approved development mailbox. [Mailer settings](../../../../backend/config/settings.py) · [Invitation delivery](../../../../backend/organizations/bootstrap.py) |
| Money and documents | Follow the existing Decimal persistence pattern and reuse Pillow and the catalog's bounded image-validation approach. Deliver invoice artifacts over authenticated routes. Add document processing to the existing backend image. [Catalog model](../../../../backend/catalog/models.py) · [Image validation](../../../../backend/catalog/media.py) · [Media delivery](../../../../backend/media_storage/delivery.py) · [Backend dependencies](../../../../backend/requirements.in) |

## Persistence and migrations

Add an Invoicing domain in the existing backend with additive Django migrations based on the current Organization migration graph. Apply cleanly to fresh and populated PostgreSQL databases. Existing Organizations start with an empty invoice list and default settings. Create settings on the first authorized write that needs them, without a seed or backfill.

| Record | Contract |
| --- | --- |
| Invoice settings | One row per Organization. Store letterhead defaults, optional validated graphic, configured `starting_number` and the next number to allocate. Default the start to 1. Protect the Organization reference. |
| Invoice | Immutable server-generated UUID and Organization FK with `PROTECT`. Store `status` (`draft`, `issued`, `void`), draft `revision`, optional official `number`, invoice date, reference, invoice-owned bill-to and letterhead snapshots, terms, notes and payment instructions, currency and calculated amounts. Store each adjustment's mode, decimal input value and calculated monetary amount. Store creation, update, issuance and void timestamps as applicable. Invoice billing has no foreign key to Contacts. |
| Invoice line | Owned by the Invoice, with stable order, description, decimal quantity, decimal unit price and calculated extended amount. Use an internal key and a position unique within the Invoice. Derive scope and lifecycle rules from the parent. |
| Issued PDF | One immutable official PDF per issued invoice. Store the bytes in a private one-to-one PostgreSQL record with a 5 MiB limit, omitted from list and detail queries. Retain the bytes unchanged after voiding. Draft and Void derivatives have no persisted artifact. |
| Email attempt | Associate a unique client-generated operation UUID with one Invoice, requesting actor, recipient, status and attempt timestamps. Keep delivery records independent of the invoice content and lifecycle. |

Enforce valid statuses, positive official numbers, uniqueness of `(organization, number)` for numbered invoices, and state-dependent presence of the number and lifecycle timestamps. Drafts have neither a number nor issue or void timestamps. Issued and Void records have a number and issue timestamp, and only Void has a void timestamp. Enforce valid adjustment modes, nonnegative money and positive line quantities. Index Organization-scoped list and detail access. Use the domain service to enforce immutable ownership, issued contents, retained numbers and the presence of the PDF at issuance. Draft deletion removes its lines in the same transaction.

## Organization access

Require JWT Bearer authentication and the live operator policy on every endpoint, including search, download, settings and retries. Authorize the Organization from the route before record lookup. Scope invoices, line items, artifacts and attempts to that Organization. Use existing checks for active and currently verified identity, current token generation, active Organization and membership, an active Owner linked to an active User, and exact grants. Django staff and superuser flags confer no Invoicing access. Include the `invoicing` area in operator access context when the Organization grants `invoices.view`. [OP-01](../operator-experience/requirements/OP-01.md) · [OP-05](../operator-experience/requirements/OP-05.md)

| Permission | Actions | Roles |
| --- | --- | --- |
| `invoices.view` | List, search, detail and PDF preview, download and print | Owner, Administrator, Manager, Staff |
| `invoices.edit` | Create, edit and delete drafts, and duplicate invoices | Owner, Administrator, Manager, Staff |
| `invoices.issue` | Issue a saved Draft | Owner, Administrator, Manager |
| `invoices.void` | Void an issued invoice | Owner, Administrator |
| `invoices.send` | Submit or resend issued invoice email | Owner, Administrator, Manager, Staff |
| `invoices.configure` | Read and update Invoicing settings and manage the letterhead graphic | Owner, Administrator |

All actions require `invoices.view` as well as any action-specific grant. Recheck authority within write transactions using the established lock order. Require explicit operator confirmation for issue, void, draft deletion and email. Routine INV-01 operations use the active operator session without a recent-authentication proof. Contacts applies its own grants to contact lookup and save. [OP-02 audit](../operator-experience/requirements/OP-02.md) · [CT-01 access](../contacts/CT-01.md#organization-access)

## REST API

Use `/api/operator/organizations/{organization_id}/invoices/` with positive Organization IDs, UUID invoice IDs and trailing slashes. Use JSON except for graphic upload and successful PDF retrieval. Paths below are relative to the collection.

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
| `GET {id}/pdf/draft/` | — | Draft only. Require integer `revision` matching the saved draft. HTTP 200 with the temporary DRAFT-marked PDF. |
| `GET {id}/pdf/` | — | HTTP 200 with the exact stored PDF for Issued or a temporary VOID-marked derivative for Void. |
| `GET {id}/pdf/original/` | — | Issued or Void only. HTTP 200 with the exact stored official PDF as a historical download. |
| `POST {id}/email/` | `invoices.send` | JSON with `operation_id` (UUID) and `recipient`. HTTP 201 with the recorded attempt, or 200 for a replay. |
| `GET`, `PATCH settings/` | `invoices.configure` | HTTP 200 with letterhead defaults, `has_graphic`, `starting_number` and `starting_number_locked`. PATCH accepts letterhead defaults and/or starting number. |
| `POST`, `DELETE settings/graphic/` | `invoices.configure` | POST replaces the graphic from multipart field `graphic` and returns settings with HTTP 200. DELETE clears the default graphic and returns HTTP 204. |

- Scope before filtering or paging. Return `{results, page, has_more}` with up to 50 entries using the CT-01 page rules. Sort by creation time descending, then UUID, so editing or emailing does not move an invoice between pages. Filter by one lifecycle status when provided. Trim search strings up to 255 characters and match literal case-insensitive substrings of official number as displayed, reference, saved billing name or company. A blank query returns the filtered list. [CT-01 routes](../contacts/CT-01.md#routes-and-representations)
- Summaries include `id`, `number`, `status`, `invoice_date`, `due_date`, `reference_number`, `bill_to_display_name`, `currency` and `total_due`. Detail adds `revision`, composition fields, ordered lines with extended amounts, `subtotal`, `discounted_subtotal`, the `discount` and `tax` objects including each calculated `amount`, lifecycle timestamps, `has_graphic` and the last email attempt when present. An attempt summary contains `operation_id`, `status`, `requested_at` and `resolved_at`. Use ISO 8601 for dates and timestamps, decimal strings for money, quantities and percentage inputs, and null for unassigned numbers, dates and attempt resolution timestamps.
- Reject malformed payloads, unknown fields, invalid parameters and client writes to server-owned values such as ownership, state, number, timestamps, computed adjustment amounts and totals. Use HTTP 400 `invalid_request` with applicable field errors, JWT HTTP 401, and HTTP 403 `operator_not_authorized`. For an authorized Organization, return the same HTTP 404 `invoice_not_found` for missing and foreign invoice IDs. Use HTTP 409 for invalid state (`invoice_state_conflict`), stale Draft revision (`invoice_revision_conflict`), locked or exhausted numbering (`invoice_numbering_locked` or `invoice_numbering_exhausted`), pending submission (`invoice_email_in_progress`), and conflicting attempt UUID use (`operation_id_conflict`). PDF routes use these same JSON errors. Return HTTP 422 `invoice_pdf_too_large` when a generated document exceeds the limit and a generic HTTP 500 `invoice_pdf_failed` when rendering or derivation fails unexpectedly. Return a generic error for unexpected persistence failure.
- Apply `Cache-Control: private, no-store` to matched routes, including errors and downloads. Keep customer and letterhead values, document bytes, recipients and search terms out of diagnostic logs, URLs and browser persistence. Render document input as text.

## Composition and validation

Allow incomplete Drafts. A new Draft starts at revision 1 with blank billing and optional text, no date or lines, zero adjustments and due-on-receipt terms unless supplied. Apply the letterhead defaults described below. Validate input types and bounds on save and enforce completeness on issue. Omitted PATCH fields retain their values. A supplied `bill_to`, `letterhead`, `terms`, `lines`, `discount` or `tax` replaces that value as a unit. Empty strings clear optional text, an empty array clears lines and null clears an optional Draft date. Validate and recalculate the merged record in one transaction. Increment `revision` on a changed save. Check the expected revision under lock before editing, deleting or issuing to prevent actions on stale drafts.

| Input | MVP contract |
| --- | --- |
| Business and bill-to snapshots | Copy current letterhead defaults into a new Draft, using the Organization name when business name is unset. Draft letterhead text is editable. `letterhead` has required `business_name` and `address` at issuance, plus optional `phone`, `email` and company graphic. `bill_to` requires at least one of `name` and `company_name` at issuance. Its `address`, `phone` and `email` are optional. Sending requires a valid recipient independently of the saved bill-to email. |
| Name and address format | Use `line1`, `line2`, `locality`, `region`, `postal_code`, `country`. At issuance, the business address requires line 1, locality and country. An optional bill-to address can be omitted entirely. If supplied with any content, require line 1, consistent with CT-01. Support complete addresses for both parties, with other fields optional where applicable. Trim text, allow Unicode and apply existing email format validation when email is supplied. Limit names and street lines to 255 characters, locality, region and country to 100, postal code to 32, phone to 50 and email to 254. |
| Dates and terms | Require `invoice_date` on issue. For `terms.kind`, use `due_on_receipt` for a due date equal to the invoice date, `net_days` to add whole calendar `days` (1–3,650) to it, or `fixed_date` for a supplied `terms.date` on or after the invoice date. Require the applicable terms input on issue. Reject inapplicable parameters and invalid resulting dates. Display the terms and calculated `due_date` once its inputs are complete. |
| Lines | Allow up to 100 lines in a Draft and require at least one on issue. Each has a nonblank `description` of up to 500 characters, positive `quantity` up to `999999.999` with at most three fractional digits, and nonnegative `unit_price` with at most two fractional digits. Preserve array order. Entry is manual and works with an empty catalog. |
| Adjustments and currency | Store and display USD. Each optional `discount` or `tax` input contains `mode` (`fixed` or `percentage`) and `value` (an unsigned decimal string). The operator explicitly selects a mode when entering an adjustment. Omission on create defaults to `fixed` with value `0.00`. Use that value to clear an adjustment on edit. The server derives and returns `amount`. |
| Other content | Optional `reference_number` up to 100 characters. Optional plain-text `notes` and `payment_instructions` up to 2,000 characters each, preserving line breaks. |

### Monetary calculations

1. Use backend Decimal arithmetic throughout. Reject numeric JSON inputs, signs, exponents, excess precision and overflow. Fixed values accept up to two fractional digits. Percentage values accept up to four fractional digits, from 0 through 100 inclusive. A value of `7.25` in percentage mode means 7.25 percent.
2. Round each line's `quantity × unit_price` half up to two decimals and sum those rounded amounts for `subtotal`. A fixed discount uses the entered amount. A percentage discount is `subtotal × value ÷ 100`, rounded half up to two decimals. Require `discount.amount <= subtotal`.
3. Compute `discounted_subtotal = subtotal - discount.amount`. A fixed tax uses the entered amount, including where the operator uses a different taxable base. A percentage tax is `discounted_subtotal × value ÷ 100`, rounded half up to two decimals. Tax is based on operator input. Compute `total_due = discounted_subtotal + tax.amount`.
4. Bound every monetary input and result by `999999999999.99`. Persist money at two decimals and preserve the mode, decimal input and applied amount for both adjustments. The API, workspace and PDF use the authoritative values. For example, a `10.10` subtotal with a `12.5` percent discount gives a `1.26` discount and `8.84` discounted subtotal. A `7.25` percent tax rounds to `0.64`, yielding `9.48` due.

Validate the optional company graphic by decoding a single PNG or JPEG within byte and pixel bounds, stripping metadata and storing a normalized raster privately. Limit input and normalized output to 2 MiB each and dimensions to 2,000 pixels per side. Settings changes affect defaults for new Drafts. A Draft copies the default graphic at creation and can set `graphic_action` to `use_current` or `remove` on save. Preserve the saved graphic when PATCH omits the action. Return a field error if `use_current` is requested when no graphic is configured. Issuance freezes the letterhead with the graphic.

### Contacts integration

Use the CT-01 list, search and detail contracts for the selected Organization. Copy the contact's individual and company names. Let the operator choose one postal address, phone and email from available entries, preselecting a sole entry. The resulting bill-to values remain editable. The operator initiates invoice email independently of the contact preference. Save invoice-owned billing snapshots. Later Contact edits or deletion leave the invoice, its billing snapshot and its PDF intact.

Manual entry is available to every invoice editor. Offer an explicit **Save to Contacts** action for manual entries when Contacts create is authorized. Reuse the Contacts form, validation and create endpoint. Prefill shared values, mapping `company_name` and the postal fields directly and asking the operator to confirm the individual name fields and entry labels. Omit empty optional entries. Save independently of the invoice, preserving the draft on a Contacts failure. Selecting or editing billing information leaves existing Contacts intact. [CT-01 validation](../contacts/CT-01.md#validation-and-writes)

## Lifecycle, numbering and audit

| State | Permitted actions with the applicable grant |
| --- | --- |
| Draft | Retrieve, edit, delete, duplicate, preview/download/print the marked Draft PDF, and issue when complete. |
| Issued | Retrieve, preview/download/print the official PDF, email or resend it, duplicate, and void. Content is immutable. |
| Void | Retrieve, preview/download/print the marked Void PDF, explicitly download the original, and duplicate to prepare a replacement. Retain the original number, snapshots, totals and PDF. |

- Start each Organization's sequence at its configured positive number from 1 through 999,999,999, default 1. Allow changes until the first successful issuance. Then advance by one per successful issuance. Serialize settings changes and number allocation with the established Organization lock, followed by the settings row and Invoice when both are needed. Enforce unique numbers in PostgreSQL. Different Organizations have independent sequences. Void keeps its number permanently. Report exhaustion without changing the Draft.
- Issue in one transaction. Recheck permission, lock the scoped Draft and numbering state, compare revision, validate completeness, render locally from frozen data and the allocated number, and persist the Issued state, immutable PDF, incremented counter and audit event. A validation, rendering, persistence or audit failure rolls back the entire operation including the number allocation. A repeat with the same revision on an Issued invoice returns its detail without another allocation. A stale revision or Void state yields a conflict. Issuance performs no mail handoff.
- Void changes lifecycle metadata and appends an audit event. A repeat void returns the same Void detail. Correct an issued invoice by voiding it, duplicating it and issuing the edited replacement with a fresh number. Duplicate copies snapshots, terms, lines and both adjustment modes and values into a new editable Draft. Recalculate from the copied inputs so the amounts match before editing. Clear invoice date, fixed due date and reference for operator review, and start with no number, issuance or void timestamps, PDF or email attempts. Record the source UUID in the duplicate audit.
- Record actual settings, draft and lifecycle changes with `append_audit_event()` and stable allowlisted actions. Record actor, Organization and Invoice UUID or settings target, with safe metadata such as previous/new state, assigned number and duplicate source ID as applicable. Keep invoice body fields, contact details, recipients, graphics and PDFs out of audit state. Append a success event in the same transaction as its domain write, including draft deletion.

## PDF and email delivery

### Renderer and document limits

Use **ReportLab** for document generation and **pypdf** for the Void overlay in the existing Python 3.12 slim backend. Pin supported versions during implementation. Keep the official PDF in PostgreSQL and generate temporary PDFs in the backend process. [Backend image](../../../../backend/Dockerfile)

| Option | Assessment |
| --- | --- |
| ReportLab | The base wheel fits Python 3.12 and avoids a Pango system stack. Platypus provides wrapping, split tables and repeated header rows for the invoice's fixed layout. The application controls pagination and embeds licensed local fonts with the needed Unicode glyphs. Verify complex-script shaping and bidirectional text in the target image and include the documented extras if needed. With an application-owned template, escaped text and decoded raster images, rendering needs no HTML/CSS or URL fetcher. [Installation](https://docs.reportlab.com/install/open_source_installation/) · [Wheel and extras](https://pypi.org/project/reportlab/) · [Fonts](https://docs.reportlab.com/reportlab/userguide/ch3_fonts/) · [Tables](https://docs.reportlab.com/reportlab/userguide/ch7_tables/) |
| WeasyPrint | Its HTML/CSS paged-media support allows page rules and repeating page content. Pango and Fontconfig provide font matching and fallback, with embedded fonts. It would add native libraries and a broader Python dependency stack to the current image. An implementation would need trusted HTML/CSS, bounded layout and restrictive asset fetching to prevent access to remote or local resources. Those tradeoffs favor ReportLab for this fixed template. [Installation and security](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) · [Fonts and paged media](https://doc.courtbouillon.org/weasyprint/stable/api_reference.html) |
| pypdf | The Python library supports copying and overlaying existing pages and requires no external PDF tool for this operation. Use it only on PDFs produced and stored by Invoicing. Apply a visible ReportLab-generated VOID stamp to each page of a fresh copy, respecting page geometry and rotation. Serialize the derivative separately and leave the stored bytes intact. [Installation](https://pypdf.readthedocs.io/en/stable/user/installation.html) · [Page overlays](https://pypdf.readthedocs.io/en/stable/user/add-watermark.html) |

Use an application-owned, conventional invoice layout with local fonts, escaped text and validated raster bytes. Render letterhead, invoice identification, bill-to, terms and due date, line items, adjustments, totals and footer from saved data. Omit blank optional sections. Show the adjustment mode and rate or fixed value alongside its applied amount. Prevent remote asset requests and evaluation of user-provided markup. Bound render time and output to 5 MiB (5,242,880 bytes). Verify maximum-length invoices, representative Unicode names and addresses, and enough size headroom for a VOID overlay. Verify the configured mail transport accepts the official PDF after MIME encoding.

### Draft, official and Void documents

| Document | Source and behavior |
| --- | --- |
| Draft | Read a consistent snapshot of the saved Draft header, lines and graphic for the requested revision. If the revision differs, return `invoice_revision_conflict`. Render on demand, marking every page **DRAFT**. Allow incomplete fields to appear blank. Draft rendering performs no numbering, persistence or mail handoff. |
| Official | At successful issuance, render and store the immutable official PDF with the allocated number and frozen snapshots. Use those exact bytes for Issued preview, download, print and email, and for the historical original download after void. Contact deletion, letterhead edits and template, font or library changes leave the retained bytes intact. |
| Void | On demand, overlay **VOID** visibly on every page of the stored official PDF. Keep the document readable and preserve page count and geometry. The default preview, download and print use this temporary derivative. A separate **Download original historical PDF** action retrieves the unchanged official bytes. If derivation fails, return the PDF error and keep the separately labeled historical download available. |

All PDF routes require the same scoped live `invoices.view` check as invoice detail. Wrong lifecycle states return `invoice_state_conflict`. On success send `Content-Type: application/pdf`, `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`. Use `Content-Disposition: inline` for Draft and current-state preview, or `attachment` when `download=1` is supplied. Use `attachment` for the historical original endpoint. Use filenames `invoice-draft-{id}.pdf`, `invoice-{number}.pdf`, `invoice-{number}-void.pdf` and `invoice-{number}-original.pdf` respectively. Draft success also returns `X-Invoice-Revision` for the rendered revision.

Fetch PDF bytes with the authenticated requester and use a temporary in-memory browser object URL for preview, download and printing. Handle JSON errors before creating a preview. On a Draft revision conflict, refresh the saved detail and let the operator request that revision. Discard stale results and revoke the preview URL when it is replaced, closed or invalidated by a relevant revision, lifecycle, Organization or session change. Clear scope-bound preview data on access loss.

### Submission, failures and resend

Email is an explicit action for an Issued invoice. Default the recipient field to the billing snapshot's email when present and require the operator to confirm one validated address. When the snapshot has no email, prompt for a recipient. An entered address leaves the invoice intact. Use Django `EmailMessage` and the configured sender with a plain subject and body. Attach the exact official stored bytes as `invoice-{number}.pdf` with `application/pdf`. Use a bounded synchronous handoff through the existing mail backend. Reject new email submissions for Draft and Void.

Require an attachment-capable mail backend for invoice submissions. The default local console backend prints recipient data and cannot deliver the attachment. With a console or other non-delivery backend, return HTTP 503 `invoice_email_unavailable` for a new submission before reserving an attempt. Use the in-memory backend in automated tests and a delivery-capable backend for independent mailbox verification. [Console mail backend](../../../../backend/accounts/mail.py)

Reserve one attempt and record its request audit event in a short transaction before contacting the mail backend. Recheck current permissions and Issued state under the Invoice lock for a new attempt. An exact replay by the same actor for the same Invoice and recipient returns the attempt status after current scope and permission checks, including after a later void. A reused UUID with different inputs receives a generic conflict. Only the request that reserved the attempt submits it. Submit outside the transaction and store the outcome and its audit event together. Use a separate audit operation ID for the outcome, with the attempt UUID in safe metadata. Successful submission means the mail backend accepted the message for transport.

| Attempt status | Behavior |
| --- | --- |
| `pending` | Reservation made and outcome pending. Block another new send or void while the reservation is active. |
| `submitted` | Backend accepted the message. Confirm submission and allow an intentional resend with a new operation UUID. |
| `failed` | Handoff definitively failed. Preserve the Issued invoice and offer an explicit retry with a new operation UUID. |
| `unknown` | Transport or outcome persistence was interrupted and handoff is uncertain. Treat expired pending attempts as unknown using a bounded window aligned with mail and request timeouts. A new submission requires confirmation that it may duplicate an email. |

After an uncertain HTTP result, refresh detail first. If the operator still wants to submit the original request, resend it with the same operation UUID. This returns the existing attempt if it was reserved, or starts it if the request never reached reservation. A deliberate retry after definitive failure, a repeat after an unknown handoff, and a resend after submission each use a new UUID. Keep the invoice available for download and distinguish submission from definite failure or uncertain outcome. Email handling never changes the invoice state or number. Keep recipients and raw transport diagnostics out of audit payloads, errors and logs.

## Management workspace

- CT-01 presents **Contacts**, **Capabilities**, **Organization** in that order. Introduce **Invoicing** only with INV-01 functionality, between Contacts and Capabilities, and keep Contacts as the initial default for authorized operators. Show destinations according to access and reuse Organization selection, permission-driven navigation, session recovery and the existing Management route.
- Provide a paged list with search, lifecycle filter and clear Draft, Issued and Void labels. Show Draft in place of an unassigned number. Open detail on selection and preserve search/filter/page on return within the same Organization. Provide distinct loading, empty, no-results and retry states.
- Use a shared new/edit Draft form for billing source, letterhead, ordered lines, terms and totals. Give discount and tax separate mode and value controls and show their applied amounts. Show PDF actions for every state under the view grant, identify the saved revision for a Draft preview, and keep the Void original download distinctly labeled. Prompt the operator to save unsaved edits before previewing them. Show Issue, Void, Email and draft actions according to state and exact grants. Confirm the recipient and show the last attempt status. Provide authorized controls for letterhead, graphic and starting number. Explain revision conflicts and let the operator review the latest saved version before applying changes again.
- Prevent repeated submissions while pending. Reload the list after an uncertain create or duplicate before offering another. Clear invoice data and drafts on Organization switch, access loss or sign-out, and ignore late results from prior searches, scopes or sessions. Keep fields, line controls, confirmations and feedback usable by keyboard and at narrow widths.

## Automated testing and validation

| Layer | Required coverage |
| --- | --- |
| Persistence, money and lifecycle | PostgreSQL migration tests for fresh and populated databases. Cover fixed and percentage modes and mixed combinations, rounding ties, rate precision and limits, discount cap, tax against the discounted subtotal, fixed tax, overflow, and mode/value/amount preservation through issue and duplication. Test terms, date rollover, line order, snapshot immutability and stale revisions. Prove independent numbering, concurrent issue and edit/delete contention, rollback on render, size or audit failure, Void history and duplication with no reused number. |
| Authorization and REST | Exercise real JWT requests and all grants, including Staff draft create/edit/delete, duplicate, all PDF retrieval and sending, and denial for Staff issue, void and configuration. Verify Manager can issue with no void or configuration grant. Test revoked membership, stale generation, Organization isolation and private redacted responses. Cover contact selection and manual save, draft preservation on save failure, and unchanged invoices and PDFs after contact deletion. Issue with a bill-to name and no customer address or email and with business phone, email and graphic omitted. |
| PDF and email | Verify a multi-page Draft references the saved revision, has DRAFT on every page, allocates no number and leaves no stored PDF. Verify stale revision and invalid state errors, inline/attachment headers, size limits, safe text, Unicode, long line wrapping, graphic validation and printer-ready pages. Verify Issued byte equality after source/template changes and void. Verify the Void derivative carries VOID on every page without altering the original and the historical route returns the exact official bytes. Use the Django outbox and injected failures to verify recipient entry, exact official attachment, zero sends on issue, denied Draft and Void submissions, failure/retry/resend, uncertain outcome, concurrent attempts, UUID replay and audit persistence. |
| Frontend | Use Vitest and React Testing Library for tab rollout and default, grants, list/filter/search, draft and contact workflows, mode and amount controls, confirmation and conflicts, each PDF state and original Void download, email recovery and stale response and preview cleanup. Verify Staff sees the approved edit, duplicate, PDF and email actions. |

Run backend pytest, Django system and migration checks, frontend tests, ESLint and the production frontend build for implementation. Verify the renderer in the backend image. [Testing strategy](../../../TESTING_STRATEGY.md) · [Validation standards](../../../VALIDATION_STANDARDS.md) · [Operator API tests](../../../../backend/tests/test_operator_capabilities_api.py) · [Mail tests](../../../../backend/tests/test_installation_bootstrap.py)

## Independent acceptance

1. In development with optional capabilities disabled, confirm Contacts opens first and Invoicing appears second. As an Administrator, configure letterhead and a nondefault starting number. As Staff, create, edit, duplicate and delete Drafts, verify the Issue, Void and configuration actions are unavailable, and use **Save to Contacts** for a manual billing entry.
2. Preview, download and print a multi-page Draft as Staff. Confirm every page says DRAFT, the preview reflects the saved revision, and no number appears. As a Manager, issue an invoice with a bill-to name and no customer postal address or email. Verify numbering, due date, discounts and tax in both modes and the official PDF's layout.
3. As Staff, send the official PDF to an entered test recipient and verify the attachment against the download. Exercise a failed handoff and explicit retry. Change the source letterhead defaults and delete a Contact used by an issued invoice. Verify that issued billing and the official bytes still match the originals.
4. As an Administrator, void an invoice. Print the default VOID-marked copy and verify every page is marked. Download the separately labeled historical original and compare it byte-for-byte with the issued download. Verify new email submissions are unavailable. Duplicate and correct the Draft, then issue it with a fresh number.
5. Use a second Organization to verify isolation, including direct requests for each foreign PDF route. Complete the main flow by keyboard at a narrow viewport. Record build, environment, outcomes and redacted evidence.

## Implementation verification

- Verify the pinned PDF libraries in the production-equivalent backend image. Check licensed font coverage for representative invoice text, multi-page layout, VOID overlays within the 5 MiB limit and successful handoff of the MIME-encoded attachment through the configured mail transport.
- Exercise a 2 MiB company graphic upload through the deployed request path. The existing NGINX template uses the default 1 MiB request-body limit. Allow the bounded multipart request, including overhead, on the authorized graphic route and retain the application-level file limit. [Repository NGINX template](../../../../frontend/nginx/default.conf.template) · [NGINX request-body limit](https://nginx.org/en/docs/http/ngx_http_core_module.html#client_max_body_size)

## Explicit exclusions

Quoting, payment recording, receipts, partial payments, installments, Stripe and other payment integrations, automated tax determination, advanced financial reporting, customer-facing invoice access, public document links and secure payment links require separate requirements.
