# Invoicing

## 1. Purpose and objectives

Add a capability to Commerce Architect that enables authorized operators to create invoices. There are no prerequisite capabilities required.

## 2. Established design agreements

### 2.1. Transaction ownership

Commerce Architect is designed to be the authoritative system of record for invoices and associated commercial transactions. External providers facilitate payment processing without owning the platform's invoices, customers or commercial history.

### 2.2. Management workspace

Invoicing and Contacts are always-available, separate Management tabs, not toggleable capabilities. Tab order is Contacts, Invoicing, Capabilities, Organization. Contacts is the initial default tab.

Implement Contacts first, as described in [CONTACTS.md](../contacts/CONTACTS.md).

### 2.3. Invoice creation and retrieval

Authorized operators can create, search and retrieve invoices, save and recall drafts, issue invoices, duplicate invoices, download printable PDFs and email issued invoices as PDF attachments.

Operators may select an existing contact to populate the invoice's billing information or enter new contact information directly. Offer the option to save newly entered contact information to Contacts.

Preserve the invoice's own copy of billing information, independent of subsequent changes to the contact record. Issued invoice content, including business letterhead information, must remain consistent with the original issued document.

## 3. Invoice composition

Use a conventional business invoice layout:

- Letterhead: business name, full postal address, phone, email and optional company graphic.
- Identification: invoice number, invoice date and optional reference number.
- Bill to: individual or business name, full postal address and contact information.
- Payment terms: flexible due date and terms, including due upon receipt and business-defined intervals.
- Line items: description, quantity, unit price and calculated extended amount.
- Totals: calculated subtotal, optional discounts, optional taxes and total due.
- Footer: optional notes and payment instructions.

Calculate monetary totals automatically. Automated tax determination is not required for the MVP.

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

Issuance and email delivery are separate actions. An issued invoice may be printed, downloaded or emailed more than once without changing its lifecycle state.

## 6. Subsequent functionality

Quoting and quote conversion, payment recording, partial payments and installments, receipts and electronic payment integration are subsequent work, not prerequisites for the invoicing MVP.

Stripe is the initial planned electronic payment provider. Commerce Architect retains ownership of invoices and payment records, supports guest payments through secure platform payment links and dynamically created Stripe Checkout sessions, and supports configurable optional gratuity. Detailed payment integration requirements will be established separately.
