# Invoicing

## 1. Purpose and objectives

Give authorized operators a way to prepare, issue and manage invoices in Commerce Architect. Invoicing is core Management functionality and works independently of optional capabilities.

## 2. Established design agreements

### 2.1. Transaction ownership

Commerce Architect is designed to be the authoritative system of record for invoices and associated commercial transactions. External providers facilitate payment processing without owning the platform's invoices, customers or commercial history.

### 2.2. Management workspace

Implement Contacts first. The Management tab order after Contacts is **Contacts**, **Capabilities**, **Organization**. Introduce **Invoicing** in second position when its functionality is available, yielding **Contacts**, **Invoicing**, **Capabilities**, **Organization**. Both are core Management destinations. Contacts remains the default for authorized operators. [Contacts design](../contacts/CONTACTS.md)

### 2.3. Invoice creation and retrieval

Owner, Administrator, Manager and Staff can view invoices, create, edit and delete drafts, duplicate invoices, preview, download and print PDFs, and email issued invoices. Owner, Administrator and Manager can issue invoices. Owner and Administrator can void invoices and configure Invoicing.

Operators may select an existing contact to populate the invoice's billing information or enter new contact information directly. Offer the option to save newly entered contact information to Contacts.

Preserve the invoice's own copy of billing information through contact edits and deletion. The issued invoice also preserves the business letterhead and other content as it appeared at issuance.

## 3. Invoice composition

Use a conventional business invoice layout:

- Letterhead: required business name and postal address, with optional phone, email and company graphic.
- Identification: invoice number, invoice date and optional reference number.
- Bill to: required individual or business name, with optional postal address, phone and email.
- Payment terms: flexible due date and terms, including due upon receipt and business-defined intervals.
- Line items: description, quantity, unit price and calculated extended amount.
- Totals: calculated subtotal, optional discounts, optional taxes and total due.
- Footer: optional notes and payment instructions.

Calculate USD totals from the line items and operator-entered adjustments. A discount can be a fixed amount or a percentage of the subtotal. Tax can be a fixed amount or a percentage of the discounted subtotal. Operators select each mode and enter its value. Preserve the mode, input and calculated amount.

### 3.1. Catalog line selection

Draft editors can add a line manually or search the active catalog for the
selected organization. Choosing a Physical, Digital or Service item copies its
name and USD price into a line with quantity one. The line uses the existing
default taxable designation. Operators can edit its description, price,
quantity, taxable designation and discount.

`POST /api/operator/organizations/{organization_id}/invoices/catalog/search/`
requires the existing invoice view and edit grants and returns private,
non-cacheable JSON. Send `{"query": "item or SKU", "page": 1}`. The query is
required, accepts up to 255 characters and is trimmed. An empty query lists
active items. Page defaults to 1. The response contains `results`, `page` and
`has_more`, with up to 50 items ordered by case-insensitive name and portable
ID. Each result contains only `name`, `sku`, `product_type` and a two-decimal
`price`. Lookup is available while Product Commerce is disabled or hidden.

The draft saves the copied values through the existing invoice line contract.
Catalog changes do not alter saved invoices or their issued PDF bytes.
Selection leaves inventory and fulfillment unchanged.
[Catalog selection requirements](../operator-experience/capabilities/product/PRD-01-ENH-01.md)

## 4. Invoice numbering

- Maintain an immutable internal identifier separate from the customer-facing invoice number.
- Automatically increment invoice numbers, unique within the organization.
- Allow a configurable starting number.
- Assign the official invoice number upon issuance.
- Never reuse an issued invoice number, including voided invoices.

## 5. Invoice lifecycle

- **Draft:** Editable, retrievable and deletable before issuance.
- **Issued:** Official invoice with an assigned invoice number. Issued content cannot be edited.
- **Void:** An issued invoice may be voided but must remain retrievable as part of the organization's history.

Correct an issued invoice by voiding it and issuing a replacement with a new invoice number. Provide a duplicate action to simplify creating the replacement.

### 5.1. Printable documents and email

- **Draft.** Preview, download and print a PDF generated from the saved draft revision, marked **DRAFT** on every page. Draft PDFs are temporary and carry no official number.
- **Issued.** Store the official PDF privately in PostgreSQL at issuance, with a 5 MiB document limit. Preserve its original bytes for preview, download, print and email attachment.
- **Void.** Preview, download and print a temporary copy marked **VOID** on every page, derived from the original. Offer a separate download of the unmodified historical PDF.

PDF retrieval requires operator authentication and Organization access. Email is a separate action available for Issued invoices, with the exact official PDF as an attachment. Require a valid recipient when sending. Retry and resend leave issuance and invoice history intact. [Invoicing implementation requirements](INV-01.md)

## 6. Subsequent functionality

Quoting and quote conversion, payment recording, partial payments and installments, receipts, automated tax determination, customer-facing invoice access, advanced reporting and electronic payment integration are subsequent work.

Stripe is the initial planned electronic payment provider. Commerce Architect retains ownership of invoices and payment records, supports guest payments through secure platform payment links and dynamically created Stripe Checkout sessions, and supports configurable optional gratuity. Detailed payment integration requirements will be established separately.
