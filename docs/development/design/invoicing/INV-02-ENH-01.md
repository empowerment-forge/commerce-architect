# INV-02-ENH-01 — Invoicing Acceptance Enhancements

Status: Draft — acceptance findings in progress.

## 1. Purpose

Consolidate approved enhancements identified during INV-02 acceptance testing. INV-01.md and INV-02.md remain authoritative for existing business behavior.

## 2. PDF layout and pagination

### 2.1 Finding

Taxability labels consume additional lines beneath item descriptions. Together with the expanded tax breakdown, this causes unnecessary vertical expansion: a three-line invoice with short notes can spill onto a second page.

### 2.2 Requirements

- Replace standalone taxability text beneath descriptions with a compact, clearly labeled Taxable column. Use a PDF-compatible check mark for taxable items and a dash for non-taxable items.
- Maximize available description width while maintaining legible, aligned quantity, unit price and amount columns. Wrap descriptions only when their content requires it.
- Reduce unnecessary vertical padding in line-item rows and spacing between tax-breakdown rows without sacrificing readability.
- Retain the Invoice heading and logo above the invoice information. Present invoice metadata, From and Bill to in three top-aligned columns in that order from left to right.
- Size the columns to preserve all existing information and allow natural wrapping, including for long names, addresses and email addresses.
- Keep section headings with the start of their associated content when a section crosses a page boundary.
- Retain all financial breakdown information, notes, payment instructions, branding and existing watermark behavior.
- Preserve correct multipage pagination, repeated table headers where applicable, and prevent clipping or overlap.
- Apply the improved layout to draft PDFs and newly issued official PDFs. Preserve previously issued official PDF bytes and existing historical-document behavior, including void overlays.

### 2.3 Acceptance criteria

- A representative invoice with five short line-item descriptions, complete sender and recipient information, branding, mixed taxability, the full financial breakdown and short notes fits on one page at the existing page size.
- Taxability is unambiguous and does not add a separate line beneath short descriptions.
- Long descriptions wrap naturally; long invoices paginate correctly without missing or overlapping content.
- Draft and void watermark behavior remains correct on every applicable page.
- Financial calculations and historical official PDF bytes remain unchanged.

## 3. Scope boundaries

Presentation only. No changes to tax calculations, invoice lifecycle, API contracts, database schema or email behavior. Additional approved acceptance findings may be appended before implementation.
