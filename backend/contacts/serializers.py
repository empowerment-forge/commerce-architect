from rest_framework import serializers

from .models import Contact, ContactAddress, ContactEmail, ContactPhone
from .services import PHONE_FORMAT, phone_digits


PAGE_MAX = 2_147_483_647


class StrictFields(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and data.keys() - self.fields.keys():
            raise serializers.ValidationError({"non_field_errors": ["Unexpected fields."]})
        return super().to_internal_value(data)


class Text(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        try:
            data.encode("utf-8")
        except UnicodeEncodeError:
            self.fail("invalid")
        return super().to_internal_value(data)


class Email(Text, serializers.EmailField):
    pass


class Choice(serializers.ChoiceField):
    default_error_messages = {"invalid_choice": "Select a valid choice."}

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid_choice")
        return super().to_internal_value(data)


class PhoneEntry(StrictFields):
    label = Choice(choices=ContactPhone._meta.get_field("label").choices, default="other")
    value = Text(max_length=50)

    def validate_value(self, value):
        if not PHONE_FORMAT.fullmatch(value) or not 3 <= len(phone_digits(value)) <= 20:
            raise serializers.ValidationError("Enter a phone number with 3 to 20 digits and valid formatting.")
        return value


class EmailEntry(StrictFields):
    label = Choice(choices=ContactEmail._meta.get_field("label").choices, default="other")
    value = Email(max_length=254)


class AddressEntry(StrictFields):
    label = Choice(choices=ContactAddress._meta.get_field("label").choices, default="other")
    line1 = Text(max_length=255)
    line2 = Text(max_length=255, allow_blank=True, default="")
    locality = Text(max_length=100, allow_blank=True, default="")
    region = Text(max_length=100, allow_blank=True, default="")
    postal_code = Text(max_length=32, allow_blank=True, default="")
    country = Text(max_length=100, allow_blank=True, default="")


class ContactInput(StrictFields):
    first_name = Text(required=False, allow_blank=True, max_length=255)
    last_name = Text(required=False, allow_blank=True, max_length=255)
    company_name = Text(required=False, allow_blank=True, max_length=255)
    notes = Text(required=False, allow_blank=True, max_length=2000, trim_whitespace=False)
    preferred_contact_method = Choice(choices=Contact._meta.get_field("preferred_contact_method").choices, required=False)
    phone_numbers = PhoneEntry(many=True, max_length=20, required=False)
    email_addresses = EmailEntry(many=True, max_length=20, required=False)
    postal_addresses = AddressEntry(many=True, max_length=20, required=False)


class Page(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class SearchInput(StrictFields):
    query = Text(allow_blank=True, max_length=255)
    page = Page(min_value=1, max_value=PAGE_MAX, default=1)


class ContactSummary(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = Contact
        fields = ("id", "first_name", "last_name", "company_name", "display_name")


class ContactDetail(ContactSummary):
    phone_numbers = PhoneEntry(many=True, read_only=True)
    email_addresses = EmailEntry(many=True, read_only=True)
    postal_addresses = AddressEntry(many=True, read_only=True)

    class Meta(ContactSummary.Meta):
        fields = ContactSummary.Meta.fields + (
            "preferred_contact_method", "notes", "phone_numbers", "email_addresses",
            "postal_addresses", "created_at", "updated_at",
        )
