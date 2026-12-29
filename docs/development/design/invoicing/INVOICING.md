# Invoicing — Capability Design

**Status:** Draft — Design in progress  
**Initiated:** December 29, 2026

## 1. Purpose and objectives

Establish invoicing as a foundational, independently configurable business capability within Commerce Architect. Businesses must be able to create, issue, deliver, retrieve and manage invoices for goods and services regardless of how the commercial transaction originated or how payment is collected.

Support independent contractors, sole proprietors, product commerce, service commerce and recurring service businesses. An online storefront, product catalog, scheduling system or electronic payment processor must not be prerequisites. Invoicing may itself be the primary reason a business adopts the platform.

## 2. Established design agreements

### 2.1. Capability independence

- Invoicing is independently configurable through capability management.
- Product commerce, scheduling, CIAM and electronic payment processing are not prerequisites.
- Disabling associated capabilities must not invalidate existing commercial records.
- Capability enablement and operator authorization are separate concerns.

### 2.2. Transaction ownership

Commerce Architect is the authoritative system of record for invoices and associated commercial transactions. External providers facilitate payment processing without owning the platform's invoices, customers or commercial history. See MPR_02 — Transaction Ownership and Payment Independence.

### 2.3. Customer and contact management

Authorized operators can maintain and recall customers and associated contacts. Customers may be individuals or businesses and need not possess authenticated user accounts. This provides a foundation for broader CRM without requiring a comprehensive CRM implementation.

### 2.4. Invoice creation and retrieval

Authorized operators can create invoices directly, select or establish customers, enter custom descriptions of goods and services, specify quantities, rates and charges, establish payment terms, issue and deliver invoices, retrieve historical invoices and review outstanding balances. No existing product, service, order, quote or booking is required.

### 2.5. Payment terms

Support flexible business-defined terms: due upon receipt, Net 15/30/60 or other intervals, specific due dates and agreed installment arrangements. An invoice may be satisfied through one or multiple payments. Detailed representation of payment schedules and installment obligations remains open.

### 2.6. Payments and receipts

Payment processing and invoicing are distinct capabilities. Record offline or externally received payments, including cash and checks. Preserve the original invoiced amount, payments received, remaining balance, payment history and associated receipts. Multiple payments against an invoice may generate multiple receipts.

### 2.7. Electronic payment integration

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

### 2.8. Quoting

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

## 4. Feedstock consolidation

The following sources provide architectural direction, business requirements and exploratory material. Exploratory material is not automatically an approved implementation requirement.

### 4.1. Mandatory platform requirements

#### MPR_02 — Transaction Ownership and Payment Independence

[Source document](https://docs.google.com/document/d/1ZgdO94xb4BB0fIRaDARnjUbeAqjvmzBRXiTI5bjv3ow/edit)

- Platform ownership of commercial entities and transactions.
- Independence from external payment providers.
- Preservation of commercial history.
- Payment provider replacement and disablement.
- Business ownership of payment accounts and funds.

#### MPR_01 — Installation Portability and Seamless Upgrades

[Source document](https://docs.google.com/document/d/1gnBrAXJrGMc1JqykPyGYG2b9mViyaSaOGKfdshi66hc/edit)

- Preservation of invoices and transaction history across upgrades.
- Separation of application code, business data, installation configuration and secrets.
- Compatible migrations, installation portability and recovery.

### 4.2. Business Operations Capabilities

[Source document](https://docs.google.com/document/d/1OwtJhr41503KwOyOeV16uCCFW_EhBLHjg3fRGvmVPrQ/edit)

- Operator-driven and customer-driven commercial processes.
- Independent lifecycles for quotes, orders, invoices, payments, credit notes and fulfillment.
- Optional relationships between commercial entities.
- Historical snapshots of issued documents, including descriptions, prices, taxes, discounts and customer information.
- Customer and contact relationships, including multiple contacts and customers without user accounts.
- Capability enablement distinct from operator authorization.
- Historical access following capability disablement; settlement policy remains to be defined.
- Acceptance scenarios with storefront, checkout, Stripe and scheduling disabled.
- Comprehensive accounting and general ledger functionality are outside initial scope.

### 4.3. Independent Contractor MVP

[Source document](https://docs.google.com/document/d/1KR_C7cfB5_gm_lgJ9nKLk6ckHTmW5CaYQpQAWyIWDGo/edit)

- Independent contractor business operations and customer/contact management.
- Branded quotes and invoices, creation, delivery, recall and quote conversion.
- Offline payments, outstanding balances, payment history, receipts and basic receivables reporting.
- Mobile-friendly operator experience that improves on handwritten records.
- Operations without storefront, scheduling or payment processor.
- Independent Contractor MVP is a composition of capabilities, not a separate industry-specific capability.

### 4.4. Capability Use Case Matrix

[Source document](https://docs.google.com/document/d/14RhC1Cx2D2XfO54S9Nbn6SnxR6Z2y3mOygHYBNCRjN4/edit)

- Cross-industry applicability: retail, salon, cleaning, IT contractor and musician.
- Hourly, fixed-price, per-item and per-service billing.
- Individual and business customers.
- Quotes, estimates and proposals.
- Online and offline payments and different capability combinations.

### 4.5. Revised Roadmap

[Source document](https://docs.google.com/document/d/1HNGCxEM3NAZk42wYDjt52OareMwok8XI_CX1MPZzSis/edit)

Proposed development sequence:

1. Organizational membership and authorization.
2. Capability management.
3. Independent invoicing.
4. Quoting and quote conversion.
5. Online and offline payments and receipts.
6. Independent Contractor MVP capability composition.
7. Expanded product and service commerce.

This provides direction but does not establish final release boundaries.

## 5. Design topics requiring further discussion

The following outline identifies areas to elaborate. These are not finalized implementation requirements.

### 5.1. Domain model

- Definition of an invoice, organization ownership, customer and contact relationships.
- Invoice line items and relationships to quotes, orders, bookings and payments.
- Reconciliation with existing Commerce Architect domain entities.

### 5.2. Invoice identification

- Numbering, sequences, uniqueness and business-configurable conventions.
- Internal versus customer-facing identifiers.

### 5.3. Invoice composition

- Required and optional information, custom and catalog-derived line items.
- Quantities, unit prices, discounts, taxes, additional charges, currency and monetary precision.
- Notes, terms and payment instructions.

### 5.4. Invoice lifecycle

- Draft creation and modification, issuance and historical snapshots.
- Corrections, revisions, cancellation, voiding, credit notes, archival and retention.

### 5.5. Invoice status

Evaluate separate document lifecycle, payment, delivery and due-date/overdue status. Exact states and permitted transitions remain undecided.

### 5.6. Payment terms and settlement

- Flexible due dates, partial payments and installment arrangements.
- Payment allocation, outstanding balance calculations, overpayments, refunds and adjustments.
- Receipt generation.

### 5.7. Invoice presentation and delivery

- Branding, customer-facing presentation, printable and downloadable invoices.
- Email delivery, secure access, delivery history, payment links and reminders.

### 5.8. Operator experience

- Customer/contact selection, invoice builder, retrieval and search.
- Outstanding invoice dashboard, payment history, duplication, desktop and mobile workflows.

### 5.9. Capability management and security

- Capability registration, configuration, dependencies and combinations.
- Operator permissions, organization isolation and audit history.
- Behavior when invoicing or payment capabilities are disabled.
- Guest invoice access and security.

### 5.10. Reporting

- Outstanding receivables, overdue invoices, customer transaction history and payment history.
- Date-based reporting and data export.

### 5.11. Technical design

Following business and domain design, establish existing codebase assessment, data model and migrations, domain services, API contracts, operator and customer interfaces, integration boundaries, security controls, automated testing, upgrade and deployment considerations.

## 6. Scope boundaries

Initial invoicing does not assume comprehensive accounting or general ledger functionality, automated bank reconciliation, full CRM, contract management, time tracking, workforce or crew scheduling, or subscription billing. These may be separate capabilities or future extensions.

## 7. Design completion and implementation readiness

Maintain this document as a working design artifact until the capability is sufficiently defined.

Before implementation:

- Resolve outstanding business and domain design decisions.
- Establish initial implementation scope.
- Reconcile the design with the existing codebase.
- Identify reusable platform services and domain entities.
- Have Codex produce detailed functional and technical requirements.
- Establish acceptance criteria and test coverage expectations.

Implementation requirements shall be derived from approved design rather than inferred from unresolved exploratory material.
