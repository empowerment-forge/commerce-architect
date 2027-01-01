from django.db import transaction

from . import composition, email_delivery, services


def date_value(value):
    return value.isoformat() if value else None


def tax_rate(profile):
    fields = ("name", "country", "region", "locality", "note", "archived")
    return {
        "id": str(profile.pk), "rate": format(profile.rate, ".2f"),
        **{field: getattr(profile, field) for field in fields},
        "created_at": email_delivery.timestamp(profile.created_at),
        "updated_at": email_delivery.timestamp(profile.updated_at),
    }


def summary(invoice):
    return {
        "id": str(invoice.pk),
        "number": invoice.number,
        "status": invoice.status,
        "invoice_date": date_value(invoice.invoice_date),
        "due_date": date_value(invoice.due_date),
        "reference_number": invoice.reference_number,
        "bill_to_display_name": composition.display_name(invoice.bill_to),
        "currency": invoice.currency,
        "total_due": format(invoice.total_due, ".2f"),
    }


@transaction.atomic
def detail(context, invoice_id):
    invoice = services.get_invoice(context, invoice_id, lock=True)
    lines = services.lines_for(invoice)
    composition.prepare_legacy_draft(invoice, lines)
    breakdown = {field: getattr(invoice, field) for field in composition.TAX_BREAKDOWN}
    breakdown.update({field: composition.net_subtotal(invoice, field) for field in composition.NET_SUBTOTALS})
    return {
        **summary(invoice),
        "revision": invoice.revision,
        "bill_to": invoice.bill_to,
        "letterhead": invoice.letterhead,
        "terms": invoice.terms,
        "notes": invoice.notes,
        "payment_instructions": invoice.payment_instructions,
        "has_graphic": invoice.has_graphic,
        "subtotal": format(invoice.subtotal, ".2f"),
        "line_discount_total": format(invoice.line_discount_total, ".2f"),
        "discounted_subtotal": format(invoice.discounted_subtotal, ".2f"),
        "discount": composition.adjustment_detail(invoice, "discount"),
        "tax": composition.adjustment_detail(invoice, "tax"),
        "tax_profile_id": str(invoice.tax_profile_id) if invoice.tax_profile_id else None,
        "tax_profile": invoice.tax_profile,
        "taxability_review_required": invoice.taxability_review_required,
        **{field: format(value, ".2f") if value is not None else None for field, value in breakdown.items()},
        "lines": [{
            "description": line["description"],
            "quantity": format(line["quantity"], ".3f"),
            "unit_price": format(line["unit_price"], ".2f"),
            "extended_amount": format(line["extended_amount"], ".2f"),
            "net_extended_amount": format(line["net_extended_amount"], ".2f"),
            "discount": {
                "mode": line["discount_mode"], "value": format(line["discount_value"], ".2f"),
                "amount": format(line["discount_amount"], ".2f"),
            },
            "taxable": line["taxable"],
        } for line in lines],
        **{field: email_delivery.timestamp(getattr(invoice, field))
           for field in ("created_at", "updated_at", "issued_at", "voided_at")},
        "last_email_attempt": email_delivery.summary(email_delivery.latest_attempt(invoice)),
    }
