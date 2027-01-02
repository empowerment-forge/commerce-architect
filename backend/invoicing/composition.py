from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext

from rest_framework.exceptions import ValidationError

from .models import MAX_MONEY, ZERO, Mode, Status


LINE_FIELDS = (
    "description", "quantity", "unit_price", "taxable", "extended_amount",
    "discount_mode", "discount_value", "discount_amount", "net_extended_amount",
)
NET_SUBTOTALS = {
    "net_subtotal": "subtotal",
    "taxable_net_subtotal": "taxable_subtotal",
    "nontaxable_net_subtotal": "nontaxable_subtotal",
}
TEXT_INPUTS = (
    "invoice_date", "reference_number", "bill_to", "letterhead", "terms", "notes", "payment_instructions",
)
ADJUSTMENTS = ("discount", "tax")
TAX_BREAKDOWN = ("taxable_subtotal", "nontaxable_subtotal", "taxable_discount", "discounted_taxable_subtotal")


def round_money(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def bound(amount, field):
    if amount > MAX_MONEY:
        raise ValidationError({field: ["The calculated amount exceeds the maximum USD amount."]})
    return amount


def applied_amount(mode, value, base, field):
    amount = value if mode == Mode.FIXED else base * value / 100
    return bound(round_money(amount), field)


def net_subtotal(invoice, field="net_subtotal"):
    value = getattr(invoice, field)
    return getattr(invoice, NET_SUBTOTALS[field]) if value is None else value


def prepare_legacy_draft(invoice, lines):
    # An INV-01 process can still save a draft while the new deployment starts.
    if invoice.status != Status.DRAFT or invoice.tax_mode != Mode.PERCENTAGE or not invoice.tax_value:
        return
    if invoice.taxable_subtotal is not None and all(line["taxable"] is not None for line in lines):
        return
    for line in lines:
        line["taxable"] = True
    invoice.taxable_subtotal = invoice.subtotal
    invoice.nontaxable_subtotal = ZERO
    invoice.taxable_discount = invoice.discount_amount
    invoice.discounted_taxable_subtotal = invoice.discounted_subtotal
    invoice.taxability_review_required = True


def calculate(invoice, lines):
    errors = [{} for line in lines]
    for index, line in enumerate(lines):
        gross = bound(round_money(line["quantity"] * line["unit_price"]), "lines")
        discount = applied_amount(line["discount_mode"], line["discount_value"], gross, "lines")
        if discount > gross:
            errors[index] = {"discount": {"value": ["The line discount cannot exceed the gross line amount."]}}
        line.update(extended_amount=gross, discount_amount=discount, net_extended_amount=gross - discount)
    if any(errors):
        raise ValidationError({"lines": errors})
    invoice.subtotal = bound(sum((line["extended_amount"] for line in lines), ZERO), "lines")
    invoice.line_discount_total = sum((line["discount_amount"] for line in lines), ZERO)
    invoice.net_subtotal = invoice.subtotal - invoice.line_discount_total
    invoice.discount_amount = applied_amount(invoice.discount_mode, invoice.discount_value, invoice.net_subtotal, "discount")
    if invoice.discount_amount > invoice.net_subtotal:
        raise ValidationError({"discount": ["The invoice-wide discount cannot exceed the net subtotal."]})
    invoice.discounted_subtotal = invoice.net_subtotal - invoice.discount_amount
    if any(line["taxable"] is None for line in lines):
        if invoice.tax_mode == Mode.PERCENTAGE and invoice.tax_value:
            raise ValidationError({"lines": ["Set taxability for each line before applying a percentage tax."]})
        for field in (*TAX_BREAKDOWN, "taxable_net_subtotal", "nontaxable_net_subtotal"):
            setattr(invoice, field, None)
        taxable_base = ZERO
    else:
        invoice.taxable_subtotal = sum((line["extended_amount"] for line in lines if line["taxable"]), ZERO)
        invoice.nontaxable_subtotal = invoice.subtotal - invoice.taxable_subtotal
        invoice.taxable_net_subtotal = sum((line["net_extended_amount"] for line in lines if line["taxable"]), ZERO)
        invoice.nontaxable_net_subtotal = invoice.net_subtotal - invoice.taxable_net_subtotal
        # Keep enough digits to distinguish values just below a half-cent at the USD limit.
        # The remaining cents go to the non-taxable portion. Both portions fit their cent-valued bases.
        with localcontext() as context:
            context.prec = 40
            invoice.taxable_discount = (
                round_money(invoice.discount_amount * invoice.taxable_net_subtotal / invoice.net_subtotal)
                if invoice.net_subtotal else ZERO
            )
        invoice.discounted_taxable_subtotal = invoice.taxable_net_subtotal - invoice.taxable_discount
        taxable_base = invoice.discounted_taxable_subtotal
    invoice.tax_amount = applied_amount(invoice.tax_mode, invoice.tax_value, taxable_base, "tax")
    invoice.total_due = bound(invoice.discounted_subtotal + invoice.tax_amount, "tax")


def due_date(invoice_date, terms):
    if not invoice_date:
        return None
    if terms["kind"] == "due_on_receipt":
        return invoice_date
    if terms["kind"] == "net_days" and terms.get("days"):
        try:
            return invoice_date + timedelta(days=terms["days"])
        except OverflowError:
            raise ValidationError({"terms": ["The resulting due date is outside the supported range."]}) from None
    if terms["kind"] == "fixed_date" and terms.get("date"):
        fixed = date.fromisoformat(terms["date"])
        if fixed < invoice_date:
            raise ValidationError({"terms": ["The due date must be on or after the invoice date."]})
        return fixed
    return None


def terms_text(terms):
    if terms["kind"] == "net_days":
        return f'Net {terms["days"]} days' if terms.get("days") else "Net days"
    return {"fixed_date": "Fixed date", "due_on_receipt": "Due on receipt"}[terms["kind"]]


def validate_bill_to(bill_to):
    address = bill_to.get("address", {})
    if any(address.values()) and not address.get("line1"):
        raise ValidationError({"bill_to": {"address": {"line1": ["Enter the first address line."]}}})


def validate_issuance(invoice, lines):
    errors = {}
    if invoice.taxability_review_required:
        errors["confirm_taxability_review"] = ["Review and save the taxability of each line before issuing."]
    business = invoice.letterhead
    if not business.get("business_name"):
        errors["letterhead"] = {"business_name": ["Enter the business name."]}
    address = business.get("address", {})
    missing = {field: ["This field is required."] for field in ("line1", "locality", "country") if not address.get(field)}
    if missing:
        errors.setdefault("letterhead", {})["address"] = missing
    if not (invoice.bill_to.get("name") or invoice.bill_to.get("company_name")):
        errors["bill_to"] = ["Enter an individual or company name."]
    if not invoice.invoice_date:
        errors["invoice_date"] = ["Enter an invoice date."]
    elif not invoice.due_date:
        errors["terms"] = ["Complete the payment terms."]
    if not lines:
        errors["lines"] = ["Add at least one line item."]
    if errors:
        raise ValidationError(errors)


def adjustment_input(invoice, name):
    mode = getattr(invoice, f"{name}_mode")
    value = getattr(invoice, f"{name}_value")
    return {"mode": mode, "value": value}


def adjustment_detail(invoice, name):
    data = adjustment_input(invoice, name)
    value = format(data["value"], ".2f" if data["mode"] == Mode.FIXED else ".4f")
    return {"mode": data["mode"], "value": value, "amount": format(getattr(invoice, f"{name}_amount"), ".2f")}


def display_name(bill_to):
    return bill_to.get("name") or bill_to.get("company_name") or ""
