import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from contacts.models import Contact
from invoicing.models import EmailAttempt, Invoice, InvoiceSettings, IssuedPDF
from organizations.models import Organization, OrganizationMembership
from tests.test_organization_membership import membership, verified_user


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("populated", [False, True])
def test_invoicing_initial_migration_is_additive_without_backfill(populated):
    try:
        MigrationExecutor(connection).migrate([("invoicing", None)])
        if populated:
            user = verified_user("existing-invoice-operator")
            organization = Organization.objects.create(name="Existing business")
            owner = membership(organization, user, "owner")
            contact = Contact.objects.create(organization=organization, company_name="Existing customer")

        MigrationExecutor(connection).migrate([("invoicing", "0001_initial")])
        for model in (Invoice, InvoiceSettings, IssuedPDF, EmailAttempt):
            assert not model.objects.exists()
        if populated:
            assert OrganizationMembership.objects.get(pk=owner.pk).user_id == user.pk
            assert Contact.objects.get(pk=contact.pk).company_name == "Existing customer"
            assert Organization.objects.get(pk=organization.pk).name == "Existing business"
    finally:
        call_command("migrate", verbosity=0)
