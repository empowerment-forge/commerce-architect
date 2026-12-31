import re

from django.db import transaction
from django.db.models import Case, Exists, F, OuterRef, Q, Value, When
from django.db.models.functions import Concat, Lower
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import ValidationError

from organizations.audit import append_audit_event
from organizations.authorization import OperatorAuthorizationDenied, lock_operator_write, resolve_operator_authorization
from organizations.permissions import CONTACTS_DELETE, CONTACTS_EDIT, CONTACTS_VIEW

from .models import NAME_FIELDS, Contact, ContactAddress, ContactEmail, ContactPhone, Method


PHONE_FORMAT = re.compile(r"\+?[0-9 ().-]+")
PAGE_SIZE = 50
COLLECTIONS = {"phone_numbers": ContactPhone, "email_addresses": ContactEmail, "postal_addresses": ContactAddress}


class ContactNotFound(Exception):
    pass


def phone_digits(value):
    return re.sub(r"[^0-9]", "", value)


def authorize(request, organization_id, permission=CONTACTS_VIEW):
    context = resolve_operator_authorization(request, organization_id, CONTACTS_VIEW)
    if permission not in context.permissions:
        raise OperatorAuthorizationDenied
    return context


def scoped_contacts(context):
    return Contact.objects.filter(organization=context.organization)


@sensitive_variables()
def list_contacts(context, page, query=""):
    contacts = scoped_contacts(context).annotate(
        individual_name=Case(
            When(first_name="", then=F("last_name")),
            When(last_name="", then=F("first_name")),
            default=Concat("first_name", Value(" "), "last_name"),
        ),
    ).annotate(
        sort_name=Case(When(individual_name="", then=F("company_name")), default=F("individual_name")),
    )
    if query:
        emails = ContactEmail.objects.filter(contact_id=OuterRef("pk"), value__icontains=query)
        matches = Q(individual_name__icontains=query) | Q(company_name__icontains=query) | Q(Exists(emails))
        digits = phone_digits(query)
        if digits and PHONE_FORMAT.fullmatch(query):
            phones = ContactPhone.objects.filter(contact_id=OuterRef("pk"), digits__contains=digits)
            matches |= Q(Exists(phones))
        contacts = contacts.filter(matches)
    offset = (page - 1) * PAGE_SIZE
    rows = list(contacts.order_by(Lower("sort_name"), "id")[offset:offset + PAGE_SIZE + 1])
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def get_contact(contacts, contact_id):
    try:
        return contacts.get(pk=contact_id)
    except Contact.DoesNotExist:
        raise ContactNotFound from None


def read_contact(context, contact_id):
    return get_contact(scoped_contacts(context).prefetch_related(*COLLECTIONS), contact_id)


@sensitive_variables()
def validate_final(contact, changes, replacements):
    if not any(changes.get(field, getattr(contact, field)).strip() for field in NAME_FIELDS):
        raise ValidationError({"first_name": ["Enter a first name, last name or company name."]})
    method = changes.get("preferred_contact_method", contact.preferred_contact_method)
    if method == Method.UNSPECIFIED:
        return
    collection = "email_addresses" if method == Method.EMAIL else "phone_numbers"
    has_channel = bool(replacements[collection]) if collection in replacements else (
        bool(contact.pk and not contact._state.adding and getattr(contact, collection).exists())
    )
    if not has_channel:
        message = "Add an email address for this preference." if method == Method.EMAIL else (
            "Add a phone number for this preference."
        )
        raise ValidationError({"preferred_contact_method": [message]})


def audit(context, contact_id, action):
    append_audit_event(
        organization=context.organization, actor=context.membership.user,
        action=f"contacts.contact.{action}", target_type="contact", target_identifier=str(contact_id),
    )


@sensitive_variables()
@transaction.atomic
def save_contact(request, organization_id, data, contact_id=None):
    lock_operator_write(request, organization_id)
    context = authorize(request, organization_id, CONTACTS_EDIT)
    creating = contact_id is None
    contact = Contact(organization=context.organization) if creating else get_contact(
        scoped_contacts(context).select_for_update(), contact_id,
    )
    changes = {field: value for field, value in data.items() if field not in COLLECTIONS}
    replacements = {field: entries for field, entries in data.items() if field in COLLECTIONS}
    validate_final(contact, changes, replacements)

    changed = creating
    for field, value in changes.items():
        if getattr(contact, field) != value:
            setattr(contact, field, value)
            changed = True
    if creating:
        contact.save(force_insert=True)
    for field, entries in replacements.items():
        manager = getattr(contact, field)
        if entries and list(manager.values(*entries[0])) == entries:
            continue
        if not entries and not manager.exists():
            continue
        manager.all().delete()
        rows = [COLLECTIONS[field](contact=contact, position=position, **entry)
                for position, entry in enumerate(entries)]
        if field == "phone_numbers":
            for row in rows:
                row.digits = phone_digits(row.value)
        manager.bulk_create(rows)
        changed = True
    if changed:
        if not creating:
            contact.save()
        audit(context, contact.pk, "created" if creating else "updated")
    return read_contact(context, contact.pk)


@transaction.atomic
def delete_contact(request, organization_id, contact_id):
    lock_operator_write(request, organization_id)
    context = authorize(request, organization_id, CONTACTS_DELETE)
    contact = get_contact(scoped_contacts(context).select_for_update(), contact_id)
    identifier = contact.pk
    contact.delete()
    audit(context, identifier, "deleted")
