# Invoicing — Capability Design

**Status:** Draft — Design in progress  
**Initiated:** December 29, 2026

## 1. Purpose and objectives

Add a capability to Commerce Architect that enables authorized operators to create invoices. There are no prerequisite capabilities required.

## 2. Established design agreements

### 2.1. Transaction ownership

Commerce Architect is designed to be the authoritative system of record for invoices and associated commercial transactions. External providers facilitate payment processing without owning the platform's invoices, customers or commercial history.

### 2.2. Customer and contact management

The customer contact list is an internal, always-available part of Commerce Architect, accessible only through the Management workspace by authorized operators. Customers may be individuals or businesses and need not possess authenticated user accounts. The Contacts tab provides a searchable list of individual and business contacts, including their preferred method of contact (email, text, voice, etc.). Contact management is included in the initial invoicing MVP and may be implemented first.

### 2.3. Invoice creation and retrieval

Invoicing is an always-available part of Commerce Architect, not a capability that can be toggled on or off. Contacts and Invoicing are separate tabs in the main Management workspace, alongside Organization and Capabilities.

The initial implementation goal is the invoicing MVP, including the Contacts tab. When creating an invoice, an authorized operator can enter new contact information directly in the invoice form or select an existing contact to populate the invoice contact information.

Authorized operators can create invoices directly, enter custom descriptions of goods and services, specify quantities, rates and charges, establish payment terms, issue and deliver invoices, retrieve historical invoices and review outstanding balances. No existing product, service, order, quote or booking is required.

### 2.4. Payment terms

Support flexible business-defined terms: due upon receipt, Net 15/30/60 or other intervals, specific due dates and agreed installment arrangements. An invoice may be satisfied through one or multiple payments. Detailed representation of payment schedules and installment obligations remains open.

### 2.5. Payments and receipts

Payment processing and invoicing are distinct capabilities. Record offline or externally received payments, including cash and checks. Preserve the original invoiced amount, payments received, remaining balance, payment history and associated receipts. Multiple payments against an invoice may generate multiple receipts.

### 2.6. Electronic payment integration

Stripe is the initial planned electronic payment provider.

- Commerce Architect creates and owns the invoice and provides a secure payment link.
- Dynamically create Stripe-hosted Checkout sessions.
- Customers need not establish platform user accounts to pay.
- Businesses need not establish corresponding products or invoices in Stripe.
- Verified, idempotent payment notifications update platform-owned payment records.
- Reconciliation remains a platform responsibility.
- Optional gratuity is selectively enabled or disabled through business configuration.
- Initially use separate Stripe credentials for independent business installations.

Electronic payment integration follows establishment of independent invoicing.

### 2.7. Quoting

Quoting is closely related but distinct. Businesses can prepare and issue quotes; accepted quotes should support conversion into invoices. An invoice does not require a preceding quote. Detailed quote lifecycle and conversion rules remain open.

## 3. Representative business use cases

| Business | Use case |
|---|---|
| Independent IT contractor | Invoice $1,200 for four hours of development at $300/hour. |
| Cleaning company | Invoice residential or commercial customers for cleaning services. |
| Independent musician | Invoice a venue for an agreed performance fee. |
| Hair stylist | Invoice for services rendered and optionally accept gratuity. |
| Product retailer | Generate an invoice associated with a purchase or order. |
| Project-based contractor | Issue an invoice with agreed installment payments. |

These illustrate a common capability rather than industry-specific invoicing implementations.

## 4. Design topics requiring further discussion

The following outline identifies areas to elaborate. These are not finalized implementation requirements.

### 4.1. Domain model

- Definition of an invoice, organization ownership, customer and contact relationships.
- Invoice line items and relationships to quotes, orders, bookings and payments.
- Reconciliation with existing Commerce Architect domain entities.

### 4.2. Invoice identification

- Numbering, sequences, uniqueness and business-configurable conventions.
- Internal versus customer-facing identifiers.

### 4.3. Invoice composition

- Required and optional information, custom and catalog-derived line items.
- Quantities, unit prices, discounts, taxes, additional charges, currency and monetary precision.
- Notes, terms and payment instructions.

### 4.4. Invoice lifecycle

- Draft creation and modification, issuance and historical snapshots.
- Corrections, revisions, cancellation, voiding, credit notes, archival and retention.

### 4.5. Invoice status

Evaluate separate document lifecycle, payment, delivery and due-date/overdue status. Exact states and permitted transitions remain undecided.

### 4.6. Payment terms and settlement

- Flexible due dates, partial payments and installment arrangements.
- Payment allocation, outstanding balance calculations, overpayments, refunds and adjustments.
- Receipt generation.

### 4.7. Invoice presentation and delivery

- Branding, customer-facing presentation, printable and downloadable invoices.
- Email delivery, secure access, delivery history, payment links and reminders.

### 4.8. Operator experience

- Customer/contact selection, invoice builder, retrieval and search.
- Outstanding invoice dashboard, payment history, duplication, desktop and mobile workflows.

### 4.9. Security

- Operator permissions, organization isolation and audit history.
- Guest invoice access and security.

### 4.10. Reporting

- Outstanding receivables, overdue invoices, customer transaction history and payment history.
- Date-based reporting and data export.

### 4.11. Technical design

Following business and domain design, establish existing codebase assessment, data model and migrations, domain services, API contracts, operator and customer interfaces, integration boundaries, security controls, automated testing, upgrade and deployment considerations.

