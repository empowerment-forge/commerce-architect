# PRD-01 — Operator Product Entry

## Purpose

Provide a simple Management workspace for maintaining products, comparable to Contacts. Reuse the existing catalog model and capability controls described in [PRODUCT_DESIGN.md](PRODUCT_DESIGN.md).

## Requirements

- Provide a Products tab when Product Commerce is enabled for the operator's organization, including when public catalog visibility is disabled.
- List and search organization-owned products by name or SKU, including inactive products. Provide create, view and edit workflows.
- Support existing physical-product fields: name, description, SKU, price, stock quantity and active status. Preserve existing service records and their type; service catalog management is outside this iteration.
- Apply existing SKU format and uniqueness, price and stock constraints, server-generated portable identity and immutable organization ownership. Use two-decimal currency display and existing shared validation, focus and feedback patterns.
- Allow activation/deactivation rather than destructive deletion. Public listing remains governed by existing eligibility, visibility, active status and product type.
- Reuse existing operator authorization and organization scoping, catalog write locking and audit conventions. Provide organization-scoped REST operations as needed, reusing existing endpoints where applicable. Enforce permissions and capability eligibility server-side, not only in the UI.
- Disabling the capability must not delete catalog data. Re-enabling restores access.

## Acceptance

Verify creation, search, editing, duplicate SKU rejection, invalid price/stock feedback, activation/deactivation, organization isolation, unauthorized access, hidden versus enabled public catalog behavior and persistence across capability toggles. Verify existing catalog portability and public API behavior remain intact. Run established backend/frontend checks and regression tests.

## Out of scope

Bulk import/export UI, spreadsheets, CSV, media uploads, stock movement accounting, checkout, payment integration and service catalog redesign.
