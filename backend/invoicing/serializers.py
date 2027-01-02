import re
from decimal import Decimal

from rest_framework import serializers

from contacts.serializers import Choice, Email
from organizations.operator_serializers import PAGE_MAX, StrictFields, StrictInteger, Text

from .models import MAX_MONEY, MAX_NUMBER, Mode, Status


def optional_text(length):
    return Text(max_length=length, allow_blank=True, default="")


class Boolean(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid")
        return data


class OperationId(serializers.UUIDField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", data):
            self.fail("invalid")
        return super().to_internal_value(data)


class Address(StrictFields):
    line1 = optional_text(255)
    line2 = optional_text(255)
    locality = optional_text(100)
    region = optional_text(100)
    postal_code = optional_text(32)
    country = optional_text(100)


class Party(StrictFields):
    address = Address(default=dict)
    phone = optional_text(50)
    email = Email(max_length=254, allow_blank=True, default="")


class Letterhead(Party):
    business_name = optional_text(255)


class BillTo(Party):
    name = optional_text(255)
    company_name = optional_text(255)


class Terms(StrictFields):
    kind = Choice(choices=["due_on_receipt", "net_days", "fixed_date"])
    days = StrictInteger(min_value=1, max_value=3650, required=False)
    date = serializers.DateField(required=False, allow_null=True)

    def validate(self, data):
        allowed = {"due_on_receipt": set(), "net_days": {"days"}, "fixed_date": {"date"}}
        if data.keys() - {"kind"} - allowed[data["kind"]]:
            raise serializers.ValidationError("These parameters do not apply to the selected terms.")
        if data.get("date"):
            data["date"] = data["date"].isoformat()
        return data


class UnsignedDecimal(serializers.Field):
    def __init__(self, places, maximum, **kwargs):
        self.places = places
        self.maximum = maximum
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str) or len(data) > 32 or not re.fullmatch(
            rf"[0-9]+(?:\.[0-9]{{1,{self.places}}})?", data,
        ):
            raise serializers.ValidationError(f"Enter an unsigned decimal with up to {self.places} decimal places.")
        value = Decimal(data)
        if value > self.maximum:
            raise serializers.ValidationError("The value exceeds the limit.")
        return value


class Adjustment(StrictFields):
    mode = Choice(choices=Mode.choices)
    value = UnsignedDecimal(4, MAX_MONEY)

    def validate(self, data):
        value = data["value"]
        if data["mode"] == Mode.FIXED and value.as_tuple().exponent < -2:
            raise serializers.ValidationError({"value": ["A fixed amount allows up to two decimal places."]})
        if data["mode"] == Mode.PERCENTAGE and value > 100:
            raise serializers.ValidationError({"value": ["A percentage must be between 0 and 100."]})
        return data


class LineDiscount(Adjustment):
    value = UnsignedDecimal(2, MAX_MONEY)


class Line(StrictFields):
    description = Text(max_length=500, trim_whitespace=True)
    quantity = UnsignedDecimal(3, Decimal("999999.999"))
    unit_price = UnsignedDecimal(2, MAX_MONEY)
    taxable = Boolean(required=False)
    discount = LineDiscount(required=False)

    def validate_quantity(self, quantity):
        if not quantity:
            raise serializers.ValidationError("Enter a positive quantity.")
        return quantity


class InvoiceInput(StrictFields):
    invoice_date = serializers.DateField(required=False, allow_null=True)
    reference_number = Text(max_length=100, allow_blank=True, required=False)
    bill_to = BillTo(required=False)
    letterhead = Letterhead(required=False)
    graphic_action = Choice(choices=["use_current", "remove"], required=False)
    terms = Terms(required=False)
    lines = Line(many=True, required=False, max_length=100)
    discount = Adjustment(required=False)
    tax = Adjustment(required=False)
    tax_profile_id = OperationId(required=False, allow_null=True)
    notes = Text(max_length=2000, trim_whitespace=False, allow_blank=True, required=False)
    payment_instructions = Text(max_length=2000, trim_whitespace=False, allow_blank=True, required=False)

    def validate(self, data):
        if data.get("tax_profile_id") is not None and "tax" in data:
            raise serializers.ValidationError({"tax_profile_id": ["Choose a saved rate or enter tax manually."]})
        return data


class RevisionInput(StrictFields):
    revision = StrictInteger(min_value=1, max_value=PAGE_MAX)


class DraftUpdate(InvoiceInput, RevisionInput):
    confirm_taxability_review = Boolean(required=False)

    def validate(self, data):
        if data.keys() == {"revision"}:
            raise serializers.ValidationError("Enter at least one field to update.")
        return super().validate(data)


class ListInput(StrictFields):
    page = StrictInteger(min_value=1, max_value=PAGE_MAX, default=1)
    status = Choice(choices=Status.choices, required=False)


class SearchInput(ListInput):
    query = Text(max_length=255, allow_blank=True)


class SettingsInput(StrictFields):
    letterhead = Letterhead(required=False)
    starting_number = StrictInteger(min_value=1, max_value=MAX_NUMBER, required=False)
    default_line_taxable = Boolean(required=False)
    default_tax_profile_id = OperationId(required=False, allow_null=True)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Enter at least one field to update.")
        return data


class TaxRateList(StrictFields):
    page = StrictInteger(min_value=1, max_value=PAGE_MAX, default=1)
    scope = Choice(choices=["active", "all"], default="active")


class TaxRateInput(StrictFields):
    name = Text(max_length=100, trim_whitespace=True)
    rate = UnsignedDecimal(2, Decimal("100"))
    country = optional_text(100)
    region = optional_text(100)
    locality = optional_text(100)
    note = optional_text(500)


class TaxRateUpdate(StrictFields):
    name = Text(max_length=100, trim_whitespace=True, required=False)
    rate = UnsignedDecimal(2, Decimal("100"), required=False)
    country = Text(max_length=100, allow_blank=True, required=False)
    region = Text(max_length=100, allow_blank=True, required=False)
    locality = Text(max_length=100, allow_blank=True, required=False)
    note = Text(max_length=500, allow_blank=True, required=False)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Enter at least one field to update.")
        return data


class EmailInput(StrictFields):
    operation_id = OperationId()
    recipient = Email(max_length=254)
