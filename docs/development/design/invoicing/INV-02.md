# INV-02 — Line-item Taxability and Saved Tax Rates

## Objective and boundaries

Extend the existing Organization-scoped invoicing system to calculate operator-configured sales tax **only on taxable invoice lines**, after allocating invoice-wide discounts. Provide reusable, named tax-rate profiles for businesses invoicing customers in different jurisdictions. The business chooses the tax treatment and rate; Commerce Architect calculates and preserves the result.

This is a manual tax-calculation feature, **not** a tax-compliance or jurisdiction-discovery engine. Do not infer taxability from "product" versus "service", customer location, shipping address or Organization location. Goods, services, labor, shipping and bundles can be taxed differently by jurisdiction. Do not hardcode Indiana's rate, any other rate, nexus threshold or legal classification.

Build on [INV-01](INV-01.md), [INVOICING](INVOICING.md) and the existing Django/PostgreSQL, operator authorization, atomic write and audit conventions. Preserve independent operation without Stripe, catalog, CIAM or other optional capabilities. Keep existing invoice numbering, PDF/email lifecycle, permissions and historical-document guarantees.

## Scope decisions

- **Per-line taxability:** Each new Draft line has an explicit, editable **Taxable** boolean, independent of item type. An Organization setting determines the default for newly added lines; default is **not taxable** until configured otherwise.
- **One effective percentage rate per invoice:** Choose a saved rate or enter a one-time rate. A single invoice can contain taxable and non-taxable lines. The selected percentage applies only to its discounted taxable subtotal. Different customer destinations can use different rates on different invoices.
- **Saved rate profiles:** Each Organization may maintain multiple named, reusable rates with descriptive jurisdiction metadata, one optional default, and active/archive status. The operator chooses the correct rate; address entry never chooses it silently. A rate profile is a convenience, not an assertion of legal correctness.
- **Manual fixed-tax option:** Retain INV-01's fixed tax adjustment as an explicitly labeled manual override, independent of the calculated taxable base. Preserve the existing fixed/percentage adjustment modes and arithmetic compatibility.
- **Invoice-wide discount:** Retain fixed or percentage discount applied to the entire invoice; allocate its resulting monetary amount proportionally between taxable and non-taxable portions before percentage tax is computed.
- **No multi-rate invoice in this iteration:** If items require different rates or sourcing within one sale, the operator must separate them into invoices or use the explicit manual fixed-tax override. Multi-jurisdiction or product-specific rate calculation within one invoice is future scope.

## Persistence and historical compatibility

Create additive PostgreSQL migrations, safely applicable to fresh and populated installations.

| Record | Additions |
| --- | --- |
| Organization Invoicing settings | `default_line_taxable` (false), optional default rate-profile UUID. No seeded rates or implicit jurisdiction default. |
| Tax rate profile | Organization FK with `PROTECT`, immutable UUID, unique active name within Organization (case-insensitive), percentage rate, optional jurisdiction descriptors (country, state/region, locality), optional note, active/archived status, timestamps. Use a decimal percentage from 0 through 100 with **at most two fractional digits**. Archived profiles cannot be newly selected; historical invoice snapshots remain unaffected. |
| Invoice line | Nullable `taxable` for faithful identification of pre-INV-02 historical records; all newly created/edited lines store a definite boolean. |
| Invoice | Persist the selected profile's optional UUID and **snapshot** of its name, jurisdiction description and effective rate, taxable and non-taxable subtotals, taxable discount share, discounted taxable base, and calculated tax amount. Add a legacy-Draft taxability-review flag only where needed for a safe migration. Keep the existing tax mode/value and total fields authoritative. |

Issued/Void invoices retain their original numbers, snapshots, totals and **exact official PDF bytes**. Do not regenerate, reinterpret or retroactively relabel historical lines as taxable/non-taxable when that status was never recorded. Historical summaries and documents remain readable.

Existing Drafts must not lose amounts or silently acquire a legally significant new classification. For existing Drafts with nonzero percentage tax, initialize their line taxability so the prior full-subtotal computation is preserved, **flag them for explicit operator review**, and block issuance until the operator confirms the classification. For existing Drafts using fixed tax or zero percentage, retain their adjustment and amounts; require a definite line classification when they are next edited. No backfill of invented rate profiles. A profile edit or archive never changes an already saved Draft automatically; the operator must explicitly reselect a rate to update it.

## Calculations and validation

Use backend `Decimal` and `ROUND_HALF_UP` throughout. Continue INV-01's USD limits, quantity/line rounding, discount modes, field-validation rules, revision checks and atomic persistence. Money is two-decimal USD. Saved/new selected rates are two-decimal percentages; retain existing legacy four-decimal invoice rates without silent truncation or recalculation unless the operator explicitly changes them.

For invoice lines with calculated extended amounts `L_i` (each line rounded to cents):

1. `subtotal = Σ L_i`; `taxable_subtotal = Σ L_i` for lines marked taxable; `nontaxable_subtotal = subtotal - taxable_subtotal`.
2. Determine the existing invoice-wide `discount_amount` using INV-01 fixed/percentage rules. Require `0 <= discount_amount <= subtotal`.
3. If subtotal is nonzero, `taxable_discount = round_half_up(discount_amount × taxable_subtotal / subtotal, $0.01)`; otherwise zero. `nontaxable_discount = discount_amount - taxable_discount`. This allocates **the already rounded discount amount** without losing or duplicating a cent. Neither allocation may exceed its respective subtotal.
4. `discounted_subtotal = subtotal - discount_amount`; `discounted_taxable_subtotal = taxable_subtotal - taxable_discount`. The discounted non-taxable amount is the difference from `discounted_subtotal`.
5. For percentage tax, `tax_amount = round_half_up(discounted_taxable_subtotal × selected_rate / 100, $0.01)`. A zero rate or no taxable lines produces zero tax. For fixed tax, use the operator-entered fixed amount as an explicit manual override, with no additional percentage tax.
6. `total_due = discounted_subtotal + tax_amount`; enforce existing nonnegative and maximum-money constraints.

Keep all derivations server-owned; never trust submitted monetary totals, calculated line amounts, allocated discounts or taxable bases. Reject conflicting supplied rate profile and manual tax value/mode. Changing line taxability, selected rate, discount or line composition recalculates the Draft atomically. The selected rate profile is **not** reapplied or refreshed on every read.

**Representative acceptance example:** taxable goods $25 + $25; non-taxable labor $900; subtotal $950; saved 7.00% rate. With no discount, taxable base $50, tax $3.50, total $953.50. With a 10.00% invoice-wide discount, discount $95, taxable discount $5, discounted subtotal $855, discounted taxable base $45, tax $3.15, total $858.15. Include cent-rounding and zero-subtotal boundary tests.

## Configuration and operator experience

Provide an Invoicing settings area for an Organization's saved tax rates and defaults. Owners and Administrators with `invoices.configure` can create/edit/archive profiles and set defaults. All invoice editors with `invoices.edit` can **select** active profiles or enter a one-time rate, but cannot modify profiles without `invoices.configure`. All access remains scoped by the live operator policy and `invoices.view`.

- Profiles have human-readable names, exact effective rates (always display two decimal places), and optional jurisdiction descriptors such as `US / IN` or a city/county label. Labels are informational; no automatic location lookup or rate verification. Avoid duplicate active names within an Organization.
- New Drafts inherit the Organization's default line-taxability choice and, if configured, its default rate profile. Otherwise start with percentage tax of `0.00%`. Discount defaults to percentage `0.00%`. The existing fixed option remains available for either adjustment.
- New line items display an accessible **Taxable** checkbox, independent of the description, quantity and unit price. Newly added lines inherit the current configured default; importing/selecting products or services must not secretly decide taxability.
- The invoice editor shows the selected profile (or **Custom rate**), the percentage, the taxable and non-taxable subtotals, the taxable discount allocation, the discounted taxable base, applied tax and total due. Switching to manual fixed tax is visibly identified as an override, not an automatically computed sales tax.
- Allow a one-time custom percentage without requiring a reusable profile; provide a separate, authorized way to save a named profile. Profile selection snapshots the name/description/rate onto the Draft. Editing/archiving a profile does not automatically modify saved Drafts.
- Clearly indicate legacy Drafts requiring taxability review. Confirmation must be explicit before issuing; do not silently approve an old all-taxable assumption.
- Draft PDF previews reflect saved taxability and breakdown. **Newly issued PDFs** identify taxable line items and show the taxable subtotal, discount allocation, rate label/value, tax amount and total clearly, within the existing 5 MiB/multipage/PDF layout rules. Historic issued originals remain byte-identical; VOID is still only an overlay on those stored bytes.
- No tax-related action implicitly creates/updates a customer, contact or product record. Use shared error/feedback/focus conventions and preserve usability at narrow viewports.

## API and authorization

Extend the existing versioned-by-repository REST contract additively; do not break clients using INV-01's existing routes or original request/response fields.

- Under `/api/operator/organizations/{organization_id}/invoices/`, provide Organization-scoped active/all profile listing, authorized profile creation/update/archive, and default-rate/default-taxability settings. Define routes with trailing slashes, UUID profile identifiers, bounded paging and standard private error responses.
- Include line `taxable` in create/edit/detail and computed read-only tax breakdown fields in invoice detail. Omitted `taxable` on **new** lines defaults to the Organization setting for backward-compatible clients. Existing line replacement semantics, optimistic revisions and issued immutability stay intact.
- Retain `tax: {mode, value, amount}` for clients. Add an optional invoice-level `tax_profile_id` for selecting an active profile, and read-only snapshotted profile metadata. Selecting a profile fixes the percentage rate from the profile, never from a conflicting client value. Supplying explicit `tax` clears the profile selection and is treated as a one-time manual adjustment. Explicitly clearing profile selection retains the already saved numeric percentage as a custom rate.
- Preserve the original `subtotal`, `discounted_subtotal`, `tax.amount` and `total_due` responses and their meanings. Add the new taxable breakdown; do not alter issued records.
- Use current grants, Organization-scoped lookups, authenticated requests, no-store headers, safe error messages, PII-free audit payloads, transactional writes and existing lock order. Profile changes and defaults are audited without customer data. Do not expose tax configuration publicly.

## Automated tests and independent acceptance

- Fresh/populated migrations, legacy Draft review and full preservation of Issued/Void PDFs; Organization isolation, role grants, profile uniqueness/archive/defaults, profile snapshot independence and concurrent settings/profile writes.
- Arithmetic: all taxable, none taxable, mixed goods/labor, fixed and percentage discounts, fixed tax override, custom/saved/zero rates, fraction-of-cent allocation and tie rounding, overflows, percent bounds, and stable sum of discount shares.
- API: unchanged legacy contract, additive fields, forbidden cross-Organization selection, archived profile selection rejection, conflicting inputs, revision conflicts, audit redaction and issued immutability.
- UI/PDF: taxable checkboxes, inherited defaults, selected/custom rates, legacy-Draft warning, detailed breakdown, large DRAFT/VOID marks and historic PDF exact-byte retention; responsive and keyboard operable.
- Manual example: issue an invoice for two $25 taxable goods and $900 non-taxable labor at a saved 7% rate; confirm tax of $3.50 and $953.50 total. Duplicate to a Draft, apply 10% discount and confirm tax $3.15 and $858.15 total. Create a different-destination invoice using a second saved rate and confirm first invoice's rate and issued PDF do not change. Test both read-only Staff access and authorized configuration.

Run established backend PostgreSQL tests, migration/system checks, frontend tests, lint/build and production-equivalent PDF validation. Codex implementation must identify any conflicts with these requirements rather than silently reinterpret them.

## Explicit exclusions

No automatic tax-rate feeds or updates, address geocoding, jurisdiction sourcing, economic-nexus determination, exemption certificate management, state/local component breakdown, tax reporting/remittance, tax holidays, product tax-code catalog, mixed rates within one invoice, shipping fulfillment logic, or integrations with tax providers. A shipping or delivery charge may be entered as a normal line; its taxability is operator-selected. Multi-jurisdiction automated tax compliance requires separate requirements.

Official tax guidance is jurisdiction-specific and may change. Operators must verify obligations and rates with relevant tax authorities. Reference entry points: [Indiana DOR remote sellers](https://www.in.gov/dor/i-am-a/business-corp/business-faq/remote-seller-faqs/), [Streamlined Sales Tax state rate resources](https://www.streamlinedsalestax.org/Shared-Pages/State-Detail), [Streamlined Sales Tax remote seller guidance](https://www.streamlinedsalestax.org/for-businesses/remote-seller-faqs).
