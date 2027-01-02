"""Persistent installation identity and its insert-only initialization contract."""

from django.db import IntegrityError, transaction

from .models import InstallationConfiguration, Organization


class InstallationUninitialized(Exception):
    """This application's database has no primary Organization association."""


class InstallationAssociationConflict(Exception):
    """The installation already has a different primary Organization."""


def get_primary_organization_id():
    return InstallationConfiguration.objects.filter(pk=InstallationConfiguration.SINGLETON_ID).values_list(
        "primary_organization_id", flat=True,
    ).first()


def get_primary_organization():
    try:
        configuration = InstallationConfiguration.objects.select_related(
            "primary_organization"
        ).get(pk=InstallationConfiguration.SINGLETON_ID)
    except InstallationConfiguration.DoesNotExist as exc:
        raise InstallationUninitialized() from exc
    return configuration.primary_organization


def associate_primary_organization(organization):
    """Insert the association, returning whether this call created it.

    Call within the transaction that creates the Organization when initializing
    a fresh installation. Let failures escape that transaction so its writes
    roll back together.
    """
    if organization._state.adding:
        raise ValueError("Save the primary Organization before associating it.")

    configurations = InstallationConfiguration.objects
    singleton_id = InstallationConfiguration.SINGLETON_ID
    try:
        with transaction.atomic():
            # Recheck existence under lock, including for an inactive target.
            target = Organization.objects.select_for_update().get(pk=organization.pk)
            existing_id = configurations.filter(pk=singleton_id).values_list(
                "primary_organization_id", flat=True
            ).first()
            if existing_id is None:
                configurations.create(primary_organization=target)
                return True
    except IntegrityError as exc:
        cause = exc.__cause__
        constraint = getattr(getattr(cause, "diag", None), "constraint_name", None)
        table = InstallationConfiguration._meta.db_table
        if getattr(cause, "pgcode", None) != "23505" or constraint != f"{table}_pkey":
            raise
        # The failed insert has rolled back. Read the committed winner.
        existing_id = get_primary_organization().pk

    if existing_id != organization.pk:
        raise InstallationAssociationConflict()
    return False
