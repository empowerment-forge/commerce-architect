"""Organization-scoped composition, numbering and lifecycle operations."""

from django.db import transaction
from django.db.models import CharField, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import ValidationError

from contacts.services import PAGE_SIZE
from organizations.audit import append_audit_event
from organizations.authorization import OperatorAuthorizationDenied, lock_operator_write, resolve_operator_authorization
from organizations.permissions import INVOICES_CONFIGURE, INVOICES_EDIT, INVOICES_ISSUE, INVOICES_VIEW, INVOICES_VOID

from . import composition, documents
from .errors import InvoiceError
from .models import MAX_NUMBER, MAX_PDF_BYTES, Invoice, InvoiceLine, InvoiceSettings, IssuedPDF, Status


def authorize(request, organization_id, permission=INVOICES_VIEW):
    context = resolve_operator_authorization(request, organization_id, INVOICES_VIEW)
    if permission not in context.permissions:
        raise OperatorAuthorizationDenied
    return context


def authorize_write(request, organization_id, permission):
    lock_operator_write(request, organization_id)
    return authorize(request, organization_id, permission)


def invoices(context):
    return Invoice.objects.filter(organization=context.organization)


def get_invoice(context, invoice_id, *, lock=False, with_graphic=False):
    rows = invoices(context)
    if lock:
        rows = rows.select_for_update()
    if not with_graphic:
        rows = rows.defer("graphic").annotate(has_graphic=Q(graphic__isnull=False))
    try:
        return rows.get(pk=invoice_id)
    except Invoice.DoesNotExist:
        raise InvoiceError("invoice_not_found") from None


@sensitive_variables()
def list_invoices(context, page, status=None, query=""):
    rows = invoices(context).only(
        "id", "number", "status", "invoice_date", "due_date", "reference_number", "bill_to", "currency", "total_due",
    )
    if status:
        rows = rows.filter(status=status)
    if query:
        rows = rows.annotate(
            displayed_number=Cast("number", CharField()),
            billing_name=KeyTextTransform("name", "bill_to"),
            billing_company=KeyTextTransform("company_name", "bill_to"),
        ).filter(
            Q(displayed_number__icontains=query) | Q(reference_number__icontains=query)
            | Q(billing_name__icontains=query) | Q(billing_company__icontains=query),
        )
    offset = (page - 1) * PAGE_SIZE
    results = list(rows.order_by("-created_at", "id")[offset:offset + PAGE_SIZE + 1])
    return results[:PAGE_SIZE], len(results) > PAGE_SIZE


def number_settings(context, *, create=False):
    rows = InvoiceSettings.objects.select_for_update()
    if create:
        row, _ = rows.get_or_create(organization=context.organization)
        return row
    return rows.filter(organization=context.organization).first()


def settings_detail(row):
    return {
        "letterhead": row.letterhead,
        "has_graphic": row.has_graphic,
        "starting_number": row.starting_number,
        "starting_number_locked": row.starting_number_locked,
    }


def read_settings(context):
    row = InvoiceSettings.objects.filter(organization=context.organization).defer("graphic").annotate(
        has_graphic=Q(graphic__isnull=False),
    ).first() or InvoiceSettings()
    if row._state.adding:
        row.has_graphic = False
    return settings_detail(row)


def audit(context, action, invoice_id=None, *, before=None, after=None):
    append_audit_event(
        organization=context.organization, actor=context.membership.user,
        action=f"invoicing.{action}", target_type="invoice" if invoice_id else "invoice_settings",
        target_identifier=str(invoice_id or context.organization.pk), before_state=before, after_state=after,
    )


@sensitive_variables()
@transaction.atomic
def save_settings(request, organization_id, data):
    context = authorize_write(request, organization_id, INVOICES_CONFIGURE)
    row = number_settings(context, create=True)
    fields = [field for field, value in data.items() if getattr(row, field) != value]
    if "starting_number" in fields:
        if row.starting_number_locked:
            raise InvoiceError("invoice_numbering_locked")
        row.next_number = data["starting_number"]
        fields.append("next_number")
    for field, value in data.items():
        setattr(row, field, value)
    if fields:
        row.save(update_fields=fields)
        audit(context, "settings.updated")
    row.has_graphic = row.graphic is not None
    return settings_detail(row)


def require_state(invoice, state):
    if invoice.status != state:
        raise InvoiceError("invoice_state_conflict")


def require_revision(invoice, revision):
    if invoice.revision != revision:
        raise InvoiceError("invoice_revision_conflict")


def lines_for(invoice):
    return list(invoice.lines.values(*composition.LINE_INPUTS, "extended_amount"))


def persist_lines(invoice, lines):
    invoice.lines.all().delete()
    InvoiceLine.objects.bulk_create(
        [InvoiceLine(invoice=invoice, position=index, **line) for index, line in enumerate(lines)],
    )


@sensitive_variables()
def apply_composition(invoice, data, settings, lines):
    for field in composition.TEXT_INPUTS:
        if field in data:
            setattr(invoice, field, data[field])
    for name in composition.ADJUSTMENTS:
        if name in data:
            for field, value in data[name].items():
                setattr(invoice, f"{name}_{field}", value)
    graphic_action = data.get("graphic_action")
    if graphic_action == "remove":
        invoice.graphic = None
    elif graphic_action == "use_current":
        if settings is None or settings.graphic is None:
            raise ValidationError({"graphic_action": ["Configure a letterhead graphic first."]})
        invoice.graphic = settings.graphic
    composition.validate_bill_to(invoice.bill_to)
    invoice.due_date = composition.due_date(invoice.invoice_date, invoice.terms)
    composition.calculate(invoice, lines)


def content_signature(invoice):
    return (
        *(getattr(invoice, field) for field in composition.TEXT_INPUTS),
        *(composition.adjustment_input(invoice, name) for name in composition.ADJUSTMENTS),
        bytes(invoice.graphic) if invoice.graphic is not None else None,
    )


@sensitive_variables()
@transaction.atomic
def save_draft(request, organization_id, data, invoice_id=None, revision=None):
    context = authorize_write(request, organization_id, INVOICES_EDIT)
    creating = invoice_id is None
    settings = number_settings(context, create=creating) if creating or data.get("graphic_action") == "use_current" else None
    if creating:
        letterhead = {**settings.letterhead}
        letterhead["business_name"] = letterhead.get("business_name") or context.organization.name
        invoice = Invoice(organization=context.organization, letterhead=letterhead, graphic=settings.graphic)
        previous_lines = []
    else:
        invoice = get_invoice(context, invoice_id, lock=True, with_graphic=True)
        require_state(invoice, Status.DRAFT)
        require_revision(invoice, revision)
        previous_lines = lines_for(invoice)
    previous = content_signature(invoice)
    lines = [dict(line) for line in data.get("lines", previous_lines)]
    apply_composition(invoice, data, settings, lines)
    if creating or previous != content_signature(invoice) or previous_lines != lines:
        if not creating:
            invoice.revision += 1
        invoice.save()
        if creating or previous_lines != lines:
            persist_lines(invoice, lines)
        audit(context, "invoice.created" if creating else "invoice.updated", invoice.pk,
              after={"status": Status.DRAFT, "revision": invoice.revision})
    return invoice


@transaction.atomic
def delete_draft(request, organization_id, invoice_id, revision):
    context = authorize_write(request, organization_id, INVOICES_EDIT)
    invoice = get_invoice(context, invoice_id, lock=True)
    require_state(invoice, Status.DRAFT)
    require_revision(invoice, revision)
    invoice.delete()
    audit(context, "invoice.deleted", invoice_id, before={"status": Status.DRAFT, "revision": revision})


@sensitive_variables()
@transaction.atomic
def duplicate(request, organization_id, invoice_id):
    context = authorize_write(request, organization_id, INVOICES_EDIT)
    source = get_invoice(context, invoice_id, lock=True, with_graphic=True)
    data = {field: getattr(source, field) for field in composition.TEXT_INPUTS}
    data.update(invoice_date=None, reference_number="", terms={**source.terms})
    data["terms"].pop("date", None)
    data.update({name: composition.adjustment_input(source, name) for name in composition.ADJUSTMENTS})
    draft = Invoice(organization=context.organization, graphic=source.graphic)
    lines = lines_for(source)
    apply_composition(draft, data, None, lines)
    draft.save(force_insert=True)
    persist_lines(draft, lines)
    audit(context, "invoice.duplicated", draft.pk, after={"source_id": str(source.pk), "status": Status.DRAFT})
    return draft


def require_pdf_limit(content):
    if len(content) > MAX_PDF_BYTES:
        raise InvoiceError("invoice_pdf_too_large")


@transaction.atomic
def issue(request, organization_id, invoice_id, revision):
    context = authorize_write(request, organization_id, INVOICES_ISSUE)
    settings = number_settings(context, create=True)
    invoice = get_invoice(context, invoice_id, lock=True, with_graphic=True)
    if invoice.status == Status.ISSUED:
        require_revision(invoice, revision)
        return invoice
    require_state(invoice, Status.DRAFT)
    require_revision(invoice, revision)
    lines = lines_for(invoice)
    composition.validate_issuance(invoice, lines)
    if settings.next_number > MAX_NUMBER:
        raise InvoiceError("invoice_numbering_exhausted")
    invoice.number = settings.next_number
    content = documents.render(invoice, lines)
    require_pdf_limit(content)
    invoice.status = Status.ISSUED
    invoice.issued_at = timezone.now()
    invoice.save(update_fields=["number", "status", "issued_at", "updated_at"])
    IssuedPDF.objects.create(invoice=invoice, content=content)
    settings.next_number += 1
    settings.starting_number_locked = True
    settings.save(update_fields=["next_number", "starting_number_locked"])
    audit(context, "invoice.issued", invoice.pk, before={"status": Status.DRAFT},
          after={"status": Status.ISSUED, "number": invoice.number})
    return invoice


@transaction.atomic
def void(request, organization_id, invoice_id):
    from . import email_delivery

    context = authorize_write(request, organization_id, INVOICES_VOID)
    invoice = get_invoice(context, invoice_id, lock=True)
    if invoice.status == Status.VOID:
        return invoice
    require_state(invoice, Status.ISSUED)
    email_delivery.clear_expired_pending(context, invoice)
    invoice.status = Status.VOID
    invoice.voided_at = timezone.now()
    invoice.save(update_fields=["status", "voided_at", "updated_at"])
    audit(context, "invoice.voided", invoice.pk, before={"status": Status.ISSUED},
          after={"status": Status.VOID, "number": invoice.number})
    return invoice


def official_bytes(invoice):
    return bytes(IssuedPDF.objects.values_list("content", flat=True).get(invoice=invoice))


@transaction.atomic
def draft_snapshot(context, invoice_id, revision):
    # Writers lock the parent before replacing lines. Release it before on-demand rendering.
    invoice = get_invoice(context, invoice_id, lock=True, with_graphic=True)
    require_state(invoice, Status.DRAFT)
    require_revision(invoice, revision)
    return invoice, lines_for(invoice)


def document(context, invoice_id, variant, revision):
    if variant == "draft":
        invoice, lines = draft_snapshot(context, invoice_id, revision)
        content = documents.render(invoice, lines, draft=True)
        require_pdf_limit(content)
        return content, f"invoice-draft-{invoice.pk}.pdf"
    invoice = get_invoice(context, invoice_id)
    if invoice.status == Status.DRAFT:
        raise InvoiceError("invoice_state_conflict")
    content = official_bytes(invoice)
    if variant == "original":
        return content, f"invoice-{invoice.number}-original.pdf"
    if invoice.status == Status.VOID:
        content = documents.mark_void(content)
        require_pdf_limit(content)
        return content, f"invoice-{invoice.number}-void.pdf"
    return content, f"invoice-{invoice.number}.pdf"
