from uuid import uuid4

from django.db import models
from django.db.models import Q


class Method(models.TextChoices):
    UNSPECIFIED = "unspecified", "Unspecified"
    TEXT = "text", "Text"
    EMAIL = "email", "Email"
    VOICE = "voice", "Voice"


class Label(models.TextChoices):
    HOME = "home", "Home"
    WORK = "work", "Work"
    OTHER = "other", "Other"
    MOBILE = "mobile", "Mobile"


STANDARD_LABELS = (Label.HOME, Label.WORK, Label.OTHER)
NAME_FIELDS = ("first_name", "last_name", "company_name")
# Match the whitespace stripped by Python, including non-breaking spaces.
NON_WHITESPACE = r"[^\s" + "\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"


class Contact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT, editable=False)
    first_name = models.CharField(max_length=255, blank=True, default="")
    last_name = models.CharField(max_length=255, blank=True, default="")
    company_name = models.CharField(max_length=255, blank=True, default="")
    preferred_contact_method = models.CharField(max_length=11, choices=Method.choices, default=Method.UNSPECIFIED)
    notes = models.TextField(max_length=2000, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(first_name__regex=NON_WHITESPACE)
                | Q(last_name__regex=NON_WHITESPACE)
                | Q(company_name__regex=NON_WHITESPACE),
                name="contact_has_name",
            ),
            models.CheckConstraint(
                condition=Q(preferred_contact_method__in=Method.values),
                name="contact_preferred_method_valid",
            ),
        ]

    @property
    def display_name(self):
        return " ".join(name for name in (self.first_name, self.last_name) if name) or self.company_name


class ContactEntry(models.Model):
    position = models.PositiveIntegerField()

    class Meta:
        abstract = True
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["contact", "position"], name="%(class)s_contact_position_unique"),
        ]


class ContactPhone(ContactEntry):
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name="phone_numbers")
    label = models.CharField(max_length=6, choices=Label.choices, default=Label.OTHER)
    value = models.CharField(max_length=50)
    digits = models.CharField(max_length=20, editable=False)

    class Meta(ContactEntry.Meta):
        constraints = ContactEntry.Meta.constraints + [
            models.CheckConstraint(condition=Q(label__in=Label.values), name="contact_phone_label_valid"),
            models.CheckConstraint(condition=Q(digits__regex=r"^[0-9]{3,20}$"), name="contact_phone_digits_valid"),
        ]


class ContactEmail(ContactEntry):
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name="email_addresses")
    label = models.CharField(max_length=6, choices=[(label, label.label) for label in STANDARD_LABELS],
                             default=Label.OTHER)
    value = models.EmailField(max_length=254)

    class Meta(ContactEntry.Meta):
        constraints = ContactEntry.Meta.constraints + [
            models.CheckConstraint(condition=Q(label__in=STANDARD_LABELS), name="contact_email_label_valid"),
        ]


class ContactAddress(ContactEntry):
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name="postal_addresses")
    label = models.CharField(max_length=6, choices=[(label, label.label) for label in STANDARD_LABELS],
                             default=Label.OTHER)
    line1 = models.CharField(max_length=255)
    line2 = models.CharField(max_length=255, blank=True, default="")
    locality = models.CharField(max_length=100, blank=True, default="")
    region = models.CharField(max_length=100, blank=True, default="")
    postal_code = models.CharField(max_length=32, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="")

    class Meta(ContactEntry.Meta):
        constraints = ContactEntry.Meta.constraints + [
            models.CheckConstraint(condition=Q(label__in=STANDARD_LABELS), name="contact_address_label_valid"),
            models.CheckConstraint(condition=Q(line1__regex=NON_WHITESPACE), name="contact_address_has_line1"),
        ]
