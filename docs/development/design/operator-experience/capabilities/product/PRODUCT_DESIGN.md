# Product Commerce Design

## Current foundation

The organization-owned catalog already supports Product records with name, description, Physical, Digital or Service type, decimal price, active status, SKU, stock quantity, immutable portable UUID and timestamps. SKU and portable identity are unique within an organization. ProductImage supports storage keys, alternative text, ordering and a primary image.

ProductCommerceConfiguration tracks capability enablement and public visibility. An absent configuration is disabled, and visibility requires enablement. Management exposes audited enable, show, hide and disable transitions through the Capabilities area. Enable starts with public visibility hidden. Show requires the organization's configured storefront route. Disable clears public visibility and retains catalog data.

The public `GET /api/products/` lists active products of all three types from the installation's configured active organization when Product Commerce is installed, enabled and publicly shown. The list includes ordered image metadata and public URLs. Existing catalog write locking, portability schema and immutable operation receipts support the [catalog portability commands](../../../../../CATALOG_PORTABILITY.md).

## Operator catalog API

[PRD-01-ENH-01](PRD-01-ENH-01.md) extends the [PRD-01](PRD-01.md) Products API.
The collection, search and detail representations retain `product_type` and
`stock_quantity`. Management displays stock as not applicable for Digital and
Service items. Product Commerce enablement and the existing Products permissions
still govern access.

- `POST /api/operator/organizations/{organization_id}/products/` accepts
  `product_type` as `physical`, `digital` or `service`. Omitting it defaults to
  `physical`. Physical creation requires an explicit stock quantity. Digital
  and Service creation default to zero stock.
- `PATCH /api/operator/organizations/{organization_id}/products/{portable_id}/`
  accepts the same type values and retains omitted fields. A transition to
  Physical requires an explicit stock quantity, including when it is zero.
  A write resulting in a nonphysical item requires zero stock. Submit
  `stock_quantity: 0` explicitly to clear stored stock, either before or in
  the same PATCH as the type change. Validation errors appear under
  `errors.stock_quantity`.
- Existing service rows retain their identity, media and stored values. Clear
  legacy nonzero stock explicitly before saving changes to a nonphysical item
  or exporting it in a portability package.

## Direction

- [PRD-01](PRD-01.md) adds operator product entry and maintenance using the existing catalog.
- Future: catalog import/export workflows, including existing native portability formats and CSV/spreadsheets; validation, preview, mapping and conflict handling.
- Future: product media management, inventory workflows and product purchasing.

Keep public visibility independent of internal catalog maintenance. Preserve organization ownership, portable identities and existing capability controls. Payment integration is a separate concern.
