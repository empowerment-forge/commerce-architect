# INV-03 — Line-item Discounts

## 1. Purpose and scope

Allow an operator to discount individual invoice lines without discounting other items. Retain the existing whole-invoice discount as a separate, optional adjustment. A Draft may use either or both.

Build on [INV-01](INV-01.md), [INV-02](INV-02.md) and [INV-02-ENH-01](INV-02-ENH-01.md). Preserve the current invoice lifecycle, operator grants, tax-rate profiles, numbering, and document immutability.

## 2. Operator experience

- Each line supports a fixed-dollar or percentage discount. New lines default to percentage `0.00%`; blank means zero. The fixed amount applies to the entire extended line, not to each unit.
- Show the original quantity and unit price, the line discount and the net line amount. Make discount entry compact and clearly distinguish line discounts from the existing invoice-wide discount.
- Keep the invoice-wide discount optional, defaulting to percentage `0.00%` on new Drafts, with the existing fixed option available.
- Use two-decimal money and new percentage inputs, consistent validation, field highlighting/focus and existing half-up mode conversion. Retain meaningful precision on legacy adjustments.
- Both adjustments are applied before percentage sales tax. The operator can still select taxable lines, saved/custom tax rates or the existing fixed-tax override.

## 3. Calculation

Use server-owned Decimal arithmetic and ROUND_HALF_UP to cents at each monetary rounding step. Preserve INV-01 money/quantity limits and INV-02's taxability and legacy-review rules.

1. For each line, gross extended amount = rounded quantity × unit price. Calculate its fixed discount or rounded gross extended amount × percentage ÷ 100. Require a nonnegative discount no greater than its gross amount; percentages must be 0–100. Net line amount = gross extended amount − line discount.
2. Gross subtotal = sum of gross extended amounts. Total line discounts = sum of line discount amounts. Net subtotal before invoice-wide discount = sum of net line amounts.
3. Calculate the invoice-wide discount against the **net subtotal** after line discounts. It cannot exceed that net subtotal. For percentage mode, round the resulting amount to cents.
4. Allocate the already-rounded invoice-wide discount between taxable and non-taxable **net** subtotals proportionally, using INV-02's half-up allocation and remainder rule. If net subtotal is zero, allocation is zero. Neither portion may exceed its net subtotal.
5. Discounted taxable base = taxable net subtotal − allocated taxable invoice-wide discount. Percentage tax = rounded discounted taxable base × effective tax rate ÷ 100. Fixed tax remains the explicit manual override.
6. Discounted subtotal = net subtotal − invoice-wide discount. Total due = discounted subtotal + tax. Enforce existing maximum-money constraints and never silently clamp an excessive discount.

**Example:** 10 taxable CAT6 connectors at $10 each and $600 non-taxable labor. A 5% line discount on connectors reduces their $100 gross to $95, leaving labor at $600. Gross subtotal $700, line discounts $5, net subtotal $695. At a manually selected 7% rate and no invoice-wide discount, tax is $6.65 and total is $701.65. With an additional 10% whole-invoice discount, that discount is $69.50 ($9.50 allocated to taxable goods); discounted subtotal $625.50, taxable base $85.50, tax $5.99 and total $631.49.

## 4. Persistence and API

- Add line discount mode, input value, computed amount and net extended amount, and persist invoice aggregates needed to explain the calculation. Use additive migrations; preexisting lines have zero line discounts. Preserve every existing Draft's totals and legacy-review status and all Issued/Void records and official PDF bytes. Historical amounts need not be recomputed to obtain zero-discount display values.
- Extend existing line input with optional `discount: {mode, value}` and line detail with the calculated `discount.amount` and net extended amount. Use decimal strings and the existing strict validation. Reject client writes to calculated values.
- Retain existing routes and the gross meaning of `extended_amount`, `subtotal`, `taxable_subtotal` and `nontaxable_subtotal`. Keep invoice-level `discount` for the whole-invoice adjustment, `taxable_discount` for its taxable allocation, and `discounted_subtotal` and `discounted_taxable_subtotal` as amounts after all discounts. Add explicit line-discount totals and net subtotal fields (including the taxable/non-taxable net amounts) rather than changing gross fields.
- An omitted line discount defaults to zero for new Drafts and replacement lists on Drafts without nonzero line discounts. Existing PATCH omission of the entire lines array retains all lines. On a Draft with nonzero line discounts, require explicit discount input for every line in a supplied nonempty replacement array; reject ambiguous omissions rather than silently removing discounts. Explicit zero clears a line discount. An explicit empty array clears all lines as before. Updated Management clients must send the complete discount inputs on line replacement. Document this conditional compatibility safeguard.
- Preserve organization scoping, existing grants, optimistic revisions, atomic persistence, audit redaction and lock order. Duplicating an invoice copies the line and invoice discount inputs and recalculates the new Draft; no issued document is altered. Existing tax profile snapshots and taxability review rules remain authoritative.

## 5. PDF and acceptance

Draft and newly issued PDFs clearly show line discounts where applied, net amounts, gross subtotal, total line discounts, invoice-wide discount (if any), the relevant taxable breakdown and final total. When any line has a nonzero discount, include a Discount column immediately after Taxable and before Quantity. Display percentage discounts as percentages (e.g. 5%), fixed discounts as currency amounts (e.g. $10.00), and zero discounts as a dash. Omit the Discount column when all line discounts are zero. Preserve original quantity and unit price; the Amount column displays the net extended line amount after the line discount. Omit unused discount summary rows where appropriate; follow the compact layout and pagination requirements of INV-02-ENH-01. Do not regenerate previously issued originals or change VOID derivation.

Verify:
- No-discount and invoice-wide-only scenarios match existing behavior; mixed taxable/non-taxable lines, fixed and percentage line discounts, combined discounts, zero and fully discounted lines, rounding ties, quantity greater than one, overflow and invalid discounts.
- The example in section 3 matches backend, Management, draft preview and newly issued PDF.
- Fresh/populated migrations, existing Draft totals and review status, additive API fields, legacy replacement safeguards, authorization, revision conflicts, duplication and exact historical PDF bytes.
- Desktop/mobile and keyboard usability, consistent field feedback and readable single-/multi-page PDFs.

Run the established backend PostgreSQL and frontend suites, migration/system checks, lint and production builds. No automatic promotion rules, volume-pricing engine, coupons, catalog pricing changes or payment integration are included.
