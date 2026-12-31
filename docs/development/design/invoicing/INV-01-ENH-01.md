# INV-01-ENH-01 — Invoicing presentation and usability

## Purpose and scope

Polish the Invoicing MVP based on development acceptance, without changing the CT-01 or INV-01 API contracts. Use [INV-01](INV-01.md) as the implementation baseline; this companion specifies only the presentation changes below. Resolve [INV-01-BUG-01 (#202)](https://github.com/empowerment-forge/commerce-architect/issues/202) in the same coding assignment.

## 1. Consistent system feedback

Establish one reusable frontend feedback component/style standard and apply it throughout the existing application wherever success, error or warning messages are presented.

- **Success:** green, clearly distinguishable confirmation.
- **Error:** red, prominent and readable, with meaningful field labels and actionable validation text where available.
- **Warning:** amber, clearly distinguishable caution, including uncertain email outcomes and revision conflicts.
- Use accessible contrast, text or icons in addition to color, appropriate live-region announcements and keyboard-accessible controls. Preserve the context and existing confirmation, retry and dismissal behavior. Do not represent email submission as confirmed delivery.
- Keep feedback visibly separate from ordinary content. Use the same treatment in Contacts, Invoicing and the other existing areas; do not redesign those areas or change their workflows.

## 2. Invoice identification and documents

- Display official invoice numbers with at least six digits, zero-padded on the left (1 → 000001, 123 → 000123, 1234567 → 1234567). Apply consistently in the Management interface, newly generated official PDFs, email subject and attachment name, and operator-facing download filenames. Drafts remain unnumbered. Do not change numeric storage, sequence allocation, API number values or server-side search. Allow searching a complete padded number in the UI using the existing search request.
- Apply the revised INV-01 PDF requirements: large, translucent diagonal DRAFT or VOID on every applicable page, readable when printed; money/rate/quantity formatting as specified there. Newly issued official PDFs have no watermark. Never regenerate or alter an already stored official PDF, including its original number presentation.
- Use descriptive PDF titles and operator download names. Example: `invoice-000001.pdf`, `invoice-000002-void.pdf`, `invoice-000002-original.pdf`. Use a concise unnumbered draft filename (e.g. `invoice-draft-a1b2c3d4.pdf`, with a short identifier to distinguish drafts). No customer information in filenames. Choose names in the browser download action; preserve existing API Content-Disposition and other headers. Keep the historical original action distinct.
- Keep the existing email send workflow. Use a clear subject (e.g. `Invoice 000001 — Business Name`), a short plain-text message thanking the customer and a signature using the frozen business name, and the appropriately named PDF attachment. Attach the exact stored official bytes. Do not add request fields or change attempt, replay or transport semantics.

## 3. Draft editor usability

- Implement the percentage-to-fixed half-up conversion in the UI as revised in INV-01. Preserve backend calculations, validation and precision limits.
- For manual individual billing entry, provide separate first and last name fields plus the existing company name. Map to the present `bill_to.name` and `company_name` contract. Prefill Save to Contacts from those fields or a selected Contact's structured name. When reopening a saved combined name, allow the operator to review the split; do not silently change the saved name, lose name components, or require a last name. Preserve the existing Contacts write contract and independent save behavior.
- Clarify the draft graphic choices: retain the draft's saved graphic, use the current Invoicing settings graphic, or remove the graphic. Explain where to upload or replace the default graphic; provide a route to settings only when authorized, preserving unsaved draft work. Do not introduce a new upload endpoint or change graphic snapshot behavior.

## 4. Boundaries and acceptance

- Allowed implementation changes: frontend presentation and interaction, isolated backend PDF rendering and email subject/body/attachment presentation, and associated regression tests. No REST routes, request/response schemas, types, status codes, headers, serializers, permissions, database models/migrations, domain calculations, lifecycle, number allocation, audit or email delivery/retry logic changes. Preserve existing official PDFs byte-for-byte. Stop and report if an item cannot be implemented within these boundaries.
- Verify the issue #202 settings navigation regression and all affected feedback states; invoice formatting including numbers longer than six digits; multi-page watermarks; PDF formatting and existing official byte equality; download/attachment names; email content and exact attachment bytes; half-up conversion; individual/organization billing and Contacts prefill; and graphic selection/permissions. Run the existing backend and frontend suites, Django checks, lint and production build. Confirm the existing API contract tests remain valid without weakening them.
- Defer Organization-level branding and styling, additional graphic upload/override functionality, configurable email templates and per-send message customization, invoice numbering configuration beyond the existing starting number, and broader layout redesign. These require separate decisions/requirements; no implementation in this assignment.
