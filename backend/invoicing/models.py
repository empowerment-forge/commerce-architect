from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length, Lower
from django.db.models.lookups import GreaterThan, LessThanOrEqual


MAX_NUMBER = 999_999_999
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_GRAPHIC_BYTES = 2 * 1024 * 1024
MAX_MONEY = Decimal("999999999999.99")
ZERO = Decimal("0.00")


class Status(models.TextChoices):
    DRAFT = "draft"
    ISSUED = "issued"
    VOID = "void"


class Mode(models.TextChoices):
    FIXED = "fixed"
    PERCENTAGE = "percentage"


class AttemptStatus(models.TextChoices):
    PENDING = "pending"
    SUBMITTED = "submitted"
    FAILED = "failed"
    UNKNOWN = "unknown"


def money():
    return models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)


def adjustment_value():
    return models.DecimalField(max_digits=16, decimal_places=4, default=ZERO)


def default_terms():
    return {"kind": "due_on_receipt"}


class TaxRateProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    country = models.CharField(max_length=100, blank=True)
    region = models.CharField(max_length=100, blank=True)
    locality = models.CharField(max_length=100, blank=True)
    note = models.CharField(max_length=500, blank=True)
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "organization", condition=Q(archived=False),
                                    name="invoice_tax_rate_active_name"),
            models.CheckConstraint(condition=Q(rate__range=(0, 100)), name="invoice_tax_rate_range"),
        ]


class InvoiceSettings(models.Model):
    organization = models.OneToOneField("organizations.Organization", on_delete=models.PROTECT)
    letterhead = models.JSONField(default=dict)
    graphic = models.BinaryField(max_length=MAX_GRAPHIC_BYTES, null=True)
    starting_number = models.PositiveIntegerField(default=1)
    next_number = models.PositiveIntegerField(default=1)
    starting_number_locked = models.BooleanField(default=False)
    default_line_taxable = models.BooleanField(default=False, db_default=False)
    default_tax_profile = models.ForeignKey(TaxRateProfile, on_delete=models.PROTECT, null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(starting_number__range=(1, MAX_NUMBER)), name="invoice_start_range"),
            models.CheckConstraint(condition=Q(next_number__range=(1, MAX_NUMBER + 1)), name="invoice_next_range"),
        ]


class Invoice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    revision = models.PositiveIntegerField(default=1)
    number = models.PositiveIntegerField(null=True, editable=False)
    invoice_date = models.DateField(null=True)
    due_date = models.DateField(null=True)
    reference_number = models.CharField(max_length=100, blank=True)
    bill_to = models.JSONField(default=dict)
    letterhead = models.JSONField(default=dict)
    graphic = models.BinaryField(max_length=MAX_GRAPHIC_BYTES, null=True)
    terms = models.JSONField(default=default_terms)
    notes = models.TextField(blank=True, max_length=2000)
    payment_instructions = models.TextField(blank=True, max_length=2000)
    currency = models.CharField(max_length=3, default="USD", editable=False)
    subtotal = money()
    line_discount_total = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, db_default=ZERO)
    # Null net amounts identify pre-INV-03 rows and fall back to the stored gross amounts.
    net_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    taxable_net_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    nontaxable_net_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    discounted_subtotal = money()
    discount_mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.PERCENTAGE)
    discount_value = adjustment_value()
    discount_amount = money()
    tax_mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.PERCENTAGE)
    tax_value = adjustment_value()
    tax_amount = money()
    tax_profile_id = models.UUIDField(null=True, editable=False)
    tax_profile = models.JSONField(null=True, editable=False)
    taxable_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    nontaxable_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    taxable_discount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    discounted_taxable_subtotal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    taxability_review_required = models.BooleanField(default=False, db_default=False)
    total_due = money()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    issued_at = models.DateTimeField(null=True)
    voided_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "-created_at", "id"], name="invoice_scope_created")]
        constraints = [
            models.UniqueConstraint(fields=["organization", "number"], condition=Q(number__isnull=False),
                                    name="invoice_org_number_unique"),
            models.CheckConstraint(condition=Q(number__isnull=True) | Q(number__range=(1, MAX_NUMBER)),
                                   name="invoice_number_range"),
            models.CheckConstraint(
                condition=(
                    Q(status=Status.DRAFT, number__isnull=True, issued_at__isnull=True, voided_at__isnull=True)
                    | Q(status=Status.ISSUED, number__isnull=False, issued_at__isnull=False, voided_at__isnull=True)
                    | Q(status=Status.VOID, number__isnull=False, issued_at__isnull=False, voided_at__isnull=False)
                ), name="invoice_valid_lifecycle",
            ),
            models.CheckConstraint(condition=Q(discount_mode__in=Mode.values, tax_mode__in=Mode.values),
                                   name="invoice_adjustment_modes"),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0, discounted_subtotal__gte=0, discount_value__gte=0,
                            discount_amount__gte=0, tax_value__gte=0, tax_amount__gte=0, total_due__gte=0),
                name="invoice_nonnegative_amounts",
            ),
            models.CheckConstraint(condition=Q(revision__gte=1, currency="USD"), name="invoice_revision_currency"),
        ]


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=9, decimal_places=3)
    unit_price = money()
    extended_amount = money()
    discount_mode = models.CharField(
        max_length=10, choices=Mode.choices, default=Mode.PERCENTAGE, db_default=Mode.PERCENTAGE,
    )
    discount_value = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, db_default=ZERO)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO, db_default=ZERO)
    net_extended_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    taxable = models.BooleanField(null=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "position"], name="invoice_line_order_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0, unit_price__gte=0, extended_amount__gte=0),
                                   name="invoice_line_valid_amounts"),
        ]


class IssuedPDF(models.Model):
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, primary_key=True)
    content = models.BinaryField(max_length=MAX_PDF_BYTES)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=GreaterThan(Length("content"), 0) & LessThanOrEqual(Length("content"), MAX_PDF_BYTES),
                name="invoice_pdf_size",
            ),
        ]


class EmailAttempt(models.Model):
    operation_id = models.UUIDField(primary_key=True, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="email_attempts")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recipient = models.EmailField(max_length=254)
    status = models.CharField(max_length=9, choices=AttemptStatus.choices, default=AttemptStatus.PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["invoice", "-requested_at", "operation_id"], name="invoice_email_latest")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status=AttemptStatus.PENDING, resolved_at__isnull=True)
                | Q(status__in=[AttemptStatus.SUBMITTED, AttemptStatus.FAILED, AttemptStatus.UNKNOWN],
                    resolved_at__isnull=False),
                name="invoice_email_valid_state",
            ),
        ]
