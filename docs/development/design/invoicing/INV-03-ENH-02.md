# INV-03-ENH-02 — Invoice PDF filenames

**Status:** Approved requirements.

## Purpose

Standardize invoice PDF filenames throughout the invoice lifecycle.

## Requirements

- Draft: `invoice-draft-rev_6-reggie-miller-20270105.pdf` (use the actual saved revision represented by the PDF).
- Issued: `invoice-000008-reggie-miller-20270105.pdf` (preserve official invoice number and leading zeros).
- Voided: `invoice-000008-reggie-miller-20270105-void.pdf`.
- Use the invoice billing recipient name, falling back to company name and then `recipient`. Use the saved invoice data or immutable issued snapshot, not live Contacts data or an overridden email recipient.
- Normalize names to lowercase, hyphen-separated, filesystem-safe text. Use the invoice date in YYYYMMDD format, not the download or send date.
- Centralize filename generation and apply it consistently to Management downloads, preview downloads, API PDF responses and email attachments, including resends and retries where applicable.
- Do not allocate official numbers to drafts or expose UUID fragments in filenames. Preserve historical official PDF bytes, lifecycle rules and financial calculations. No schema changes required.

## Acceptance

Verify filenames across lifecycle states and delivery paths, saved draft revisions, recipient fallbacks, safe normalization, date formatting, and unchanged historical PDF contents.
