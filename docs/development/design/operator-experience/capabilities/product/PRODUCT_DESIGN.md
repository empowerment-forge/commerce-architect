# Product Commerce Design

## Current foundation

The organization-owned catalog already supports Product records with name, description, physical/service type, decimal price, active status, SKU, stock quantity, immutable portable UUID and timestamps. SKU and portable identity are unique within an organization. ProductImage supports storage keys, alternative text, ordering and a primary image.

ProductCommerceConfiguration tracks capability enablement and public visibility. An absent configuration is disabled, and visibility requires enablement. Management exposes audited enable, show, hide and disable transitions through the Capabilities area. Enable starts with public visibility hidden. Show requires the organization's configured storefront route. Disable clears public visibility and retains catalog data.

The public `GET /api/products/` lists active physical products from the installation's configured active organization when Product Commerce is installed, enabled and publicly shown. The list includes ordered image metadata and public URLs. Existing catalog write locking, portability schema and immutable operation receipts support the [catalog portability commands](../../../../../CATALOG_PORTABILITY.md).

## Direction

- [PRD-01](PRD-01.md) adds operator product entry and maintenance using the existing catalog.
- Future: catalog import/export workflows, including existing native portability formats and CSV/spreadsheets; validation, preview, mapping and conflict handling.
- Future: product media management, inventory workflows and product purchasing.

Keep public visibility independent of internal catalog maintenance. Preserve organization ownership, portable identities and existing capability controls. Payment integration is a separate concern.
