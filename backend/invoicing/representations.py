from django.db import transaction

from . import composition, email_delivery, services


def date_value(value):
    return value.isoformat() if value else None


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
        "discounted_subtotal": format(invoice.discounted_subtotal, ".2f"),
        "discount": composition.adjustment_detail(invoice, "discount"),
        "tax": composition.adjustment_detail(invoice, "tax"),
        "lines": [{
            "description": line["description"],
            "quantity": format(line["quantity"], ".3f"),
            "unit_price": format(line["unit_price"], ".2f"),
            "extended_amount": format(line["extended_amount"], ".2f"),
        } for line in services.lines_for(invoice)],
        **{field: email_delivery.timestamp(getattr(invoice, field))
           for field in ("created_at", "updated_at", "issued_at", "voided_at")},
        "last_email_attempt": email_delivery.summary(email_delivery.latest_attempt(invoice)),
    }
