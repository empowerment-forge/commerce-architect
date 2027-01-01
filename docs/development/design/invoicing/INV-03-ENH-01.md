# INV-03-ENH-01 — Line discount presentation refinement

**Status:** Proposed acceptance refinement; pending review.

## Purpose

Improve the readability and reconciliation of line discounts and invoice totals without changing INV-03 financial calculations.

## Presentation requirements

- In the PDF line-item table, when line discounts are present, add a Total column between Unit price and Amount. Total is the gross extended line amount (quantity multiplied by unit price); Amount remains the net extended line amount after the line discount. Preserve the Discount column and its existing formats. When no line discounts apply, retain the compact undiscounted layout without a redundant Total column.
- Present the financial summary in logical groups: invoice subtotal and discounts, tax calculation, and total due. Clearly distinguish line discounts from the invoice-wide discount.
- Relabel the allocation to taxable lines as the taxable portion of the invoice-wide discount; it is not an additional discount. Show the taxable net subtotal, its allocated invoice-wide discount, taxable amount after discounts, and applied tax together. Retain the complete underlying financial breakdown; avoid redundant presentation where appropriate. Final summary labels and grouping are subject to design review.
- Right-align monetary values in the Management invoice summary and monetary table columns, using tabular numerals and consistent currency precision so decimal places align. Maintain the existing PDF numeric alignment.
- Preserve compact PDF layout, wrapping, pagination, watermarks, historical issued PDF bytes and all existing calculation, persistence and API contracts.

## Review example

Gross subtotal $3,550.00; line discounts $220.00; net subtotal $3,330.00; invoice-wide discount (5%) $166.50; discounted subtotal $3,163.50. Taxable net subtotal $2,000.00; taxable portion of invoice-wide discount $100.00; taxable amount after discounts $1,900.00; tax (7%) $133.00; total due $3,296.50.

The remaining $66.50 of the invoice-wide discount applies to non-taxable lines. The allocation does not change the total invoice-wide discount.

## Acceptance

Verify gross and net line amounts for percentage, fixed and zero discounts; conditional columns; aligned monetary values; understandable summary grouping; and unchanged financial results and historical PDFs. Include representative single-page and multipage PDF regression coverage.
