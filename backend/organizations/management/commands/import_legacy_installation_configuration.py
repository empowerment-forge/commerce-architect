import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from organizations.installation import (
    InstallationAssociationConflict,
    InstallationUninitialized,
    associate_primary_organization,
    get_primary_organization,
)
from organizations.models import Organization


class Command(BaseCommand):
    help = "Convert the verified legacy storefront association to persistent configuration."

    def handle(self, *args, **options):
        value = os.environ.get("STOREFRONT_ORGANIZATION_ID", "").strip()
        digits = value.removeprefix("+").lstrip("0")
        if not digits.isascii() or not digits.isdecimal():
            raise CommandError("STOREFRONT_ORGANIZATION_ID must be a positive integer.")
        if len(digits) > 19:  # An Organization primary key is a PostgreSQL bigint.
            raise CommandError("The legacy storefront Organization does not exist.")
        organization_id = int(digits)

        try:
            with transaction.atomic(durable=True):
                organization = Organization.objects.get(pk=organization_id)
                associate_primary_organization(organization)
        except Organization.DoesNotExist:
            raise CommandError("The legacy storefront Organization does not exist.") from None
        except InstallationAssociationConflict:
            raise CommandError("The installation already has a different primary Organization.") from None

        try:
            primary = get_primary_organization()
        except InstallationUninitialized:
            raise CommandError("Could not verify the persisted installation association.") from None
        if primary.pk != organization_id:
            raise CommandError("Could not verify the persisted installation association.")

        self.stdout.write("Installation association verified.")
