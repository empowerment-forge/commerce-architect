import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from catalog.models import Product
from contacts.models import Contact
from organizations.models import Organization, OrganizationMembership
from tests.test_organization_membership import membership, verified_user


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("populated", [False, True])
def test_contacts_migration_is_additive_and_seeds_no_rows(populated):
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([("contacts", None)])
        if populated:
            user = verified_user("pre-contacts")
            org = Organization.objects.create(name="Existing Organization")
            member = membership(org, user, "owner")
            product = Product.objects.create(
                organization=org, name="Existing product", product_type="service",
                price="12.00", sku="BEFORE-CONTACTS", stock_quantity=0,
            )

        executor = MigrationExecutor(connection)
        executor.migrate([("contacts", "0001_initial")])
        assert not Contact.objects.exists()

        if populated:
            contact = Contact.objects.create(organization=org, company_name="New contact")
            contact.phone_numbers.create(position=0, value="123", digits="123")
            contact.delete()
            assert Product.objects.get(pk=product.pk).organization_id == org.pk
            assert OrganizationMembership.objects.get(pk=member.pk).user_id == user.pk
            assert Organization.objects.get(pk=org.pk).name == "Existing Organization"
    finally:
        call_command("migrate", verbosity=0)
