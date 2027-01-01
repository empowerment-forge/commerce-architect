# PRD-01 — Operator Product Entry

## Purpose

Give operators a Products area in Management, with the same list, search, detail and form workflow as Contacts. Operators can maintain physical products using the [existing catalog and capability controls](PRODUCT_DESIGN.md).

## Access and capability state

- Extend `GET /api/operator/access-context/` to advertise the `products` area for each organization where Product Commerce is installed and enabled and the operator has `product_commerce.products.view`. Use the effective state from `get_product_commerce_state`, which treats an absent configuration as disabled.
- Apply the same checks independently on every Products API request. Use `resolve_operator_authorization` with the organization ID from the route. It already checks the current access JWT and session generation, verified active user, active organization and membership, and the organization's active-owner requirement.
- Require `PRODUCTS_VIEW` for list, search and detail, and both `PRODUCTS_VIEW` and `PRODUCTS_EDIT` for create and update, including activation and deactivation. Owners, administrators and managers can edit under the existing grants. Staff can browse and search. Capability configuration permissions and recent-authentication proof remain requirements of the existing configuration workflows.
- Allow Management access when the capability is enabled and hidden, including for organizations without the configured public storefront. The public visibility flag and public installation scope are independent of Management authorization. Operators use the organization selected in Management.
- Disable removes the Products area and denies its API operations. Product rows, images, stock, active flags and portable IDs persist. Re-enable restores authorized access and starts with public visibility hidden, per the existing transition rules.

## Operator workflow

- Add Products to the existing Management navigation and mount its area for the selected organization. Position the Products tab immediately after Invoicing and before Capabilities. When Product Commerce is disabled, omit the tab entirely; when enabled, display it in that position for authorized operators, regardless of public catalog visibility. Use the access-context area and permission grants to render the tab and edit controls. Recheck access on navigation and organization change, and refresh it when a Product Commerce transition succeeds.
- Present a paged list with name, SKU, product type, price, stock and active status. Include inactive rows in the default list and in search. Search by name or SKU with the Contacts search, clear and paging patterns. Provide loading, empty catalog, no matches and retry states.
- Open a detail view from the list. Show the description along with the list fields. Include service records in list, search and detail with a visible Service type and a read-only detail view. Offer New product and Edit only to operators with edit permission and offer Edit only on physical products.
- Use a shared create/edit form for name, description, SKU, price, stock quantity and active status. Create defaults to Active and a blank description. Show price as USD with two decimal places. Keep the form's price as text and normalize valid entry to two decimal places before submission. Use the active field for both activation and deactivation, and explain in the form that active physical products can appear on a shown public storefront. Cancel returns to the prior list or detail without saving.
- Reuse `ValidationForm`, `ValidationField`, `flattenValidationErrors` and `Feedback`. Show field errors inline and in the shared summary, focus the first invalid field, and announce request status and save feedback. Focus the destination heading on view changes. Keep the draft on recoverable save errors and suppress duplicate submissions while a save is pending. On success, render the saved detail and refresh list data when returning to the list. Submit only fields changed from the loaded detail when editing.
- Use the shared authenticated requester and sign-in flow. Recheck access on `operator_not_authorized`, clear scoped data if access is lost, and return to an available Management area if Products is no longer available. On a missing detail, return to the list with feedback. Reset search, paging, selection and drafts on organization change, and abort or ignore old scope responses so they cannot repopulate the new scope.

## Operator API

Mount new routes under `/api/operator/organizations/{organization_id}/products/` in the existing operator URL tree. Keep views thin and place product input validation, representations and scoped persistence in the catalog app. Use the Contacts JSON, authentication and private `no-store` response conventions. Reuse existing access-context and capability transition endpoints. The public `GET /api/products/` retains its current contract.

| Method and path relative to the collection | Permission | Success |
| --- | --- | --- |
| `GET /` with optional `?page=1` | View | `200` paged summaries |
| `POST /search/` with `{ "query": "widget", "page": 1 }` | View | `200` paged summaries |
| `GET /{portable_id}/` | View | `200` detail |
| `POST /` | View and edit | `201` saved detail |
| `PATCH /{portable_id}/` | View and edit | `200` saved detail |

- Scope all list and detail queries through `scoped_products` for the authorized organization, including lookup by portable UUID. The same UUID in a different organization is a different record. A missing or foreign UUID returns the same `404 product_not_found` to an otherwise eligible operator.
- List and search return `{ results, page, has_more }` with 50 rows per page, using a lookahead row for `has_more`. Page defaults to 1 and accepts integers from 1 to 2,147,483,647. Search takes a required string of at most 255 characters, trims surrounding whitespace and uses case-insensitive substring matching on name or SKU. Blank search matches the unfiltered list. Sort by case-insensitive name and then portable UUID for stable paging.
- A summary contains `portable_id`, `name`, `sku`, `product_type`, `price`, `stock_quantity` and `is_active`. Detail adds `description`, `created_at` and `updated_at`. Use a two-decimal string for price and the existing DRF datetime representation for timestamps.
- Use strict JSON objects for writes and search. Reject unknown keys, unexpected query parameters or bodies, and empty PATCH bodies. PATCH modifies only supplied fields and works against the current row in the write transaction. A PATCH to a service returns `409 product_type_read_only`. DELETE and full replacement are outside this API.
- Return `{ code, detail }` for errors and add `errors` keyed by field or `non_field_errors` for validation failures. Use `400 invalid_request` for bad input, including duplicate SKU under `errors.sku`. Use `401 not_authenticated` for missing or invalid authentication and `403 operator_not_authorized` for denied operator context, permission or disabled or uninstalled capability. Map catalog lock timeout to `409 catalog_busy` with refresh and retry guidance. Follow the operator conventions for method, content negotiation and media type errors. Sanitize unexpected failures without returning submitted values or database details.

## Product validation

Use a strict write serializer with the six editable fields below. Apply the existing model validation and database constraints when saving. POST sets `organization` from the authorized context and `product_type` to `physical`; the model generates the portable UUIDv4 and timestamps. Reject attempts to supply IDs, ownership, type, timestamps or media on create or update.

| Field | Create and update rules |
| --- | --- |
| `name` | Required on create. Nonblank string up to 255 characters. Trim surrounding whitespace on input. |
| `description` | Optional string, blank by default. Preserve line breaks and enforce the portability v1 limit of 1 MiB in UTF-8 on submitted descriptions. |
| `sku` | Required on create. Match the shared canonical pattern `[A-Z0-9][A-Z0-9._-]{0,63}` over the entire value. Require canonical input and show the permitted characters in the form. Unique within the organization across physical and service records, including inactive rows. An unchanged SKU on the same product is valid. |
| `price` | Required on create. Canonical unsigned USD decimal string with two fractional digits, from `0.00` to `99999999.99`. Parse with decimal arithmetic and reject excess precision or out-of-range values. |
| `stock_quantity` | Required on create. JSON integer from 0 to 2,147,483,647. Reject booleans, fractions and numeric strings. An edit sets the stored quantity directly. |
| `is_active` | Optional JSON boolean, true by default. A status change uses the same PATCH as other product fields. |

Reject null values and invalid UTF-8 text. For PATCH, preserve omitted fields, including existing descriptions and their formatting. Keep ownership, portable identity, type and attached images intact across edits and status changes. No schema migration or backfill is required.

## Transactions and audit

- Run create and update inside `catalog_write_transaction`. Acquire the shared `lock_operator_write` locks in order (user, security state, organization, membership), then re-resolve permissions and re-read capability enablement before loading or changing a product. The organization row lock serializes the operation with capability transitions and catalog maintenance, including import and reset. The transaction uses the catalog's existing bounded lock wait.
- Load the scoped current row after acquiring the organization lock, validate supplied fields and save through `Product.save()`. Check SKU uniqueness within that scope while holding the lock, excluding the edited row. Translate an integrity failure for `product_organization_sku_unique` after rollback to the same SKU field error. A repeated PATCH with identical values returns the saved detail without advancing timestamps or writing an audit event. If a create response is lost, the operator can search by SKU to verify the outcome before submitting again.
- Extend the organization audit allowlist with target type `product` and actions `product_commerce.product.created` and `product_commerce.product.updated`. Use `append_audit_event` with the authorized actor, organization and product portable UUID as target. For creation, record the active flag in the after state. For an update that changes active status, record the before and after active flags. Leave the other state objects and the free-text reason empty. A save that includes a status change writes one event. Save the product and event in the same transaction so both roll back together on failure. Keep catalog operation receipts for the existing portability workflows.

## Acceptance and regression checks

| Scenario | Expected result |
| --- | --- |
| Catalog workflow | Create a physical product, find it by partial name and SKU with mixed case, open it, edit all supported fields, deactivate and reactivate it. Inactive rows stay discoverable. Paging and clearing search work, price displays with two decimals, and valid zero and maximum values round-trip. Service records remain readable and reject writes. |
| Validation | Duplicate SKUs in the same organization, including on inactive and service records, produce SKU feedback. The same SKU in a different organization is valid. Check malformed SKU, missing and blank required values, negative or over-precision price, negative, fractional, boolean and over-limit stock, and submitted IDs, ownership or type. The form keeps the draft and focuses the first invalid field. |
| Access and scope | Exercise all existing roles, invalid or expired authentication, revoked membership and inactive organization. Confirm staff can read but cannot write via the API. With two organizations, verify independent navigation, filtered results, equivalent missing and foreign detail errors, and no stale results during scope changes. |
| Capability and storefront | With enabled/hidden capability, verify full authorized Management access and the existing hidden public response. With the public section shown for the configured organization, verify only its active physical products are listed, including zero-stock products under current eligibility. Verify activation/deactivation changes public results without deleting data and disabled or absent configuration denies Management access. Re-enable and confirm the original records return with unchanged portable IDs, images and stock, while public visibility starts hidden. |
| Transactions and audit | Exercise concurrent duplicate creation, lock contention and a disable or membership change committed before a waiting write is authorized. Check that write failures leave no partial row changes or audit events, that each committed change produces one scoped event, and that a no-op PATCH produces none. |
| Existing contracts | Export an operator-created or edited product and validate the existing portability package, including canonical SKU and price, active status, stock and stable portable ID. Run import/export, scope, locking, receipt and configuration regressions, and verify the public product response, image order, unavailable responses and storefront navigation still follow the existing contracts. |

For implementation acceptance, run the backend PostgreSQL suite (`pytest`), `python manage.py check` and `python manage.py makemigrations --check --dry-run`. Run `npm test -- --run`, `npm run lint` and `npm run build` in `frontend/`. Add focused backend coverage for the operator API and transaction rules, and frontend coverage for access, search, validation, save feedback and scope changes.

## Out of scope

Bulk import/export UI, spreadsheets, CSV, media uploads, stock movement accounting, checkout, payment integration and service catalog management.
