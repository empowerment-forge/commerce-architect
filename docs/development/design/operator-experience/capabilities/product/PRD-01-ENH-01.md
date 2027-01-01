# PRD-01-ENH-01 — Product and Service Catalog Classification

## Status
Initial requirements; technical design pending.

## Purpose
Extend [operator product entry](PRD-01.md) to support sellable services as well as products. PRD-01 intentionally restricts writes to physical products and makes existing service records read-only.

## Direction
- Allow authorized operators to create and maintain service catalog entries, such as "4 Hours Cleaning Kitchen & Bathrooms" or hourly software development.
- Distinguish physical products, services and prospective digital products. Determine whether digital product support belongs in this enhancement or a later requirement.
- Define type-specific validation, stock applicability, pricing units, activation, public eligibility and portability compatibility. Preserve existing identities and data.
- Enable catalog selection when creating invoice lines, populating description, unit price and applicable tax defaults while retaining manual entry. Invoice lines retain independent snapshots; later catalog changes must not alter issued invoices.
- Selling or invoicing a service does not require scheduling or automatically create a booking.

## Open design decisions
Determine whether and how invoicing can access the shared catalog when Product Commerce is disabled (preferred direction: independent capabilities). Resolve permissions, type transitions, public service visibility, tax defaults, and API/model changes before implementation. Coordinate with invoicing requirements.

## Scope boundary
No scheduling, digital fulfillment, checkout or payment implementation in this enhancement.
