# INV-03-ENH-01 — Line discount presentation refinement

**Status:** Approved acceptance refinement.

## Purpose

Improve the readability and reconciliation of line discounts and invoice totals without changing INV-03 financial calculations.

## Presentation requirements

- In the PDF line-item table, when line discounts are present, add a Total column between Unit price and Amount. Total is the gross extended line amount (quantity multiplied by unit price); Amount remains the net extended line amount after the line discount. Preserve the Discount column and its existing formats. When no line discounts apply, retain the compact undiscounted layout without a redundant Total column.
- In both the Management invoice UI and newly generated PDFs, present the financial summary in three distinct, visually separated sections in this order: Invoice subtotal, Tax calculation, and Amount due. Clearly distinguish line discounts from the invoice-wide discount.
- Relabel the allocation to taxable lines as the taxable portion of the invoice-wide discount; it is not an additional discount. Show the taxable net subtotal, its allocated invoice-wide discount, taxable amount after discounts, and applied tax together. Retain the complete underlying financial breakdown in existing data and API contracts; omit redundant gross taxable/non-taxable and non-taxable net subtotal rows from this presentation when not needed. Use the following ordered summary for the representative mixed-taxability percentage-discount case:
  - **Invoice subtotal:** Gross subtotal; Total line discounts; Net subtotal; Invoice-wide discount (with rate when percentage-based); Discounted subtotal.
  - **Tax calculation:** Taxable net subtotal; Taxable portion of invoice-wide discount; Taxable amount after discounts; Tax (with applicable rate and existing rate identity).
  - **Amount due:** Total due (USD, or applicable invoice currency).
  - Display discount deductions with a minus sign, emphasize the final total, and retain appropriate conditional behavior for zero discounts, fixed tax and other supported calculation modes without implying a percentage calculation where none applies.
- Right-align monetary values in the Management invoice summary and monetary table columns, using tabular numerals and consistent currency precision so decimal places align. Maintain the existing PDF numeric alignment.
- Preserve compact PDF layout, wrapping, pagination, watermarks, historical issued PDF bytes and all existing calculation, persistence and API contracts.

## Review example

Gross subtotal $3,550.00; line discounts $220.00; net subtotal $3,330.00; invoice-wide discount (5%) $166.50; discounted subtotal $3,163.50. Taxable net subtotal $2,000.00; taxable portion of invoice-wide discount $100.00; taxable amount after discounts $1,900.00; tax (7%) $133.00; total due $3,296.50.

The remaining $66.50 of the invoice-wide discount applies to non-taxable lines. The allocation does not change the total invoice-wide discount.

## Acceptance

Verify gross and net line amounts for percentage, fixed and zero discounts; conditional columns; aligned monetary values; the approved three-section summary and labels in both Management and PDF; and unchanged financial results and historical PDFs. Include representative single-page and multipage PDF regression coverage.
