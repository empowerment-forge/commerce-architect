# Product Commerce Design

## Current foundation

The organization-owned catalog already supports Product records with name, description, physical/service type, decimal price, active status, SKU, stock quantity, immutable portable UUID and timestamps. SKU and portable identity are unique within an organization. ProductImage supports storage keys, alternative text, ordering and a primary image.

ProductCommerceConfiguration independently represents capability enablement and public visibility; public visibility requires enablement. The public product list uses installation eligibility and returns active physical products belonging to the resolved organization. Existing catalog write locking, portability schema and immutable operation receipts provide foundations for catalog maintenance and portability.

This baseline is based on the existing catalog models and public list implementation; it is not an exhaustive inventory of portability commands or operator endpoints.

## Direction

- PRD-01: operator product entry and maintenance using the existing catalog.
- Future: catalog import/export workflows, including existing native portability formats and CSV/spreadsheets; validation, preview, mapping and conflict handling.
- Future: product media management, inventory workflows and product purchasing.

Keep public visibility independent of internal catalog maintenance. Preserve organization ownership, portable identities and existing capability controls. Payment integration is a separate concern.
