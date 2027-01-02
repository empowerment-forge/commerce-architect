# PRD-01-ENH-01 — Catalog Types and Invoice Line Selection

## Status
Approved functional requirements for implementation.

## Purpose
Extend [PRD-01](PRD-01.md) to maintain physical products, digital products and services using the existing catalog classification. All three represent sellable items; classification determines operational behavior, not invoice tax or discount treatment. This document supersedes PRD-01's physical-only write and public eligibility restrictions. All other PRD-01 requirements remain applicable unless explicitly changed here.

## Catalog management
- Inspect the existing catalog model, constraints, API and portability implementation before changing them. Extend the existing product_type field rather than introduce a parallel classification.
- Expose Product type in the shared create/edit form with Physical, Digital and Service options. Default new entries to Physical. Authorized operators may create and edit all three types, including existing service records.
- Name, description, SKU, USD price and active status retain their existing validation and behavior across all types. SKU uniqueness remains organization-wide across types.
- Stock quantity applies only to Physical. Require a valid existing-range integer for physical creation and transitions to Physical. Hide the stock input for Digital and Service; display stock as not applicable in list/detail. Nonphysical items must not carry actionable physical inventory. Preserve compatibility with existing stored records and portability; do not silently discard existing nonzero stock on a type transition. Reject such a transition until stock is explicitly cleared. Reject nonzero stock on nonphysical writes.
- Support type changes using the existing PATCH workflow, preserving portable identity, ownership, media and other unchanged fields. Validate the effective resulting type and stock together on the server. Preserve existing physical defaults for clients omitting type on creation and preserve current type when omitted on PATCH.
- Update form guidance, detail and list representations, validation feedback and API contracts consistently. Maintain existing permissions, organization isolation, transactional locking and audit guarantees. No new capability or role is required.

## Public catalog
All active types are eligible for the configured organization's public catalog when Product Commerce is enabled and public presentation is shown. Inactive entries remain excluded. Preserve existing visibility, organization scope and response conventions. Do not introduce scheduling, delivery, checkout or stock-based public filtering in this enhancement.

## Invoice line selection
- In the existing draft invoice line workflow, offer an organization-scoped searchable catalog selector alongside manual entry. Search by name or SKU; include active entries of all three types. Selecting an item populates the line description from its name and unit price from its catalog price, with quantity initially one. The operator can edit description, price, quantity, taxable designation and discounts using the existing invoice controls.
- Do not infer taxable status from product type or introduce catalog tax defaults. Preserve existing invoice tax defaults and explicit line-level taxable selection. Existing invoice calculations, discount allocation and PDF presentation remain unchanged.
- Catalog selection copies values into the draft line; it does not establish a live dependency on catalog data. Subsequent catalog changes, deactivation or removal must not change saved invoice lines or historical issued PDF bytes. Selecting an item does not decrement stock, reserve inventory or create a booking.
- Invoicing remains available without Product Commerce. Catalog selection is independent of public presentation and Product Commerce enablement; authorized invoice editors may select retained active catalog entries for their own organization even when Product Commerce is disabled. Use a narrowly scoped invoice catalog lookup authorized by existing invoice-edit permissions, not a bypass of the Products management API. An empty catalog must not prevent manual invoicing. Products management remains gated by PRD-01.
- Enforce authorization and organization isolation on the server, including search and any item lookup. Do not expose foreign catalog entries or unnecessary catalog data. Preserve existing draft revision, issuance, audit and recent-authentication rules.

## Compatibility
Preserve existing records, portable IDs, SKU uniqueness, images and invoice snapshots. If schema changes are necessary, provide safe migrations for fresh and populated installations. Maintain existing portability contracts where possible; explicitly address digital type representation and compatibility rather than silently exporting invalid packages or losing data. Update affected API and design documentation to reflect actual contracts.

## Acceptance criteria
- Create, search, view, edit, deactivate and reactivate each type with authorized roles; existing service records become editable. Verify type and stock validation on create and PATCH, including invalid types, transitions and omitted fields.
- Verify staff/read-only restrictions, cross-organization isolation, disabled capability behavior, existing audit and transaction guarantees, and migration/portability regression coverage.
- Verify active items of all types appear only when public presentation permits; inactive entries do not appear. Preserve existing physical catalog behavior.
- Create an invoice with physical, digital, service and manual lines. Verify copied values, editable overrides, explicit taxable selection, existing discount/tax calculations and unchanged PDF behavior. Verify catalog lookup while public presentation is hidden and Product Commerce disabled, empty catalog behavior, unauthorized access and cross-organization rejection.
- Change or deactivate catalog items after saving a draft and issuing an invoice; verify saved line values and historical issued PDF bytes remain unchanged. Verify no stock movement or booking occurs.
- Run the existing backend PostgreSQL and frontend test suites, migration and Django checks, frontend lint and production build. Add focused API, UI and regression tests for the above requirements.

## Out of scope
Scheduling, service fulfillment, shipping, digital delivery, inventory automation, media management, shopping carts, checkout, payment integration and new tax logic.
