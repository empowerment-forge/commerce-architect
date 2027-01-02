from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError

from catalog.services import CatalogNotConfigured, get_storefront_organization
from organizations.installation import (
    InstallationAssociationConflict,
    associate_primary_organization,
    get_primary_organization,
)
from organizations.models import InstallationConfiguration, Organization


pytestmark = pytest.mark.django_db(transaction=True)


def run_concurrently(operation, inputs):
    start = Barrier(len(inputs))

    def worker(value):
        try:
            start.wait(timeout=10)
            return operation(value)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(inputs)) as pool:
        futures = [pool.submit(worker, value) for value in inputs]
        return [future.result(timeout=20) for future in futures]


def test_schema_migration_keeps_existing_rows_and_leaves_installation_uninitialized():
    previous = ("organizations", "0003_organizationauditevent")
    current = ("organizations", "0004_installationconfiguration")
    executor = MigrationExecutor(connection)
    executor.migrate([previous])
    catalog = ("catalog", "0006_product_commerce_configuration")
    model_names = (
        ("organizations", "Organization"),
        ("organizations", "OrganizationMembership"),
        ("catalog", "Product"),
        ("catalog", "ProductCommerceConfiguration"),
    )
    try:
        old_apps = executor.loader.project_state([previous, catalog]).apps
        old_org, old_membership, old_product, old_capability = (old_apps.get_model(*name) for name in model_names)
        old_org.objects.create(name="Other Organization")
        primary = old_org.objects.create(name="Legacy Organization")
        old_product.objects.create(
            organization=primary, name="Legacy product", product_type="physical",
            sku="LEGACY", price="12.00", stock_quantity=5,
        )
        old_capability.objects.create(
            organization=primary, is_enabled=True, is_publicly_shown=True,
        )
        user = get_user_model().objects.create_user(username="owner")
        old_membership.objects.create(organization=primary, user_id=user.pk, role="owner", status="active")
        before = [list(old_apps.get_model(*name).objects.order_by("pk").values()) for name in model_names]

        MigrationExecutor(connection).migrate([current])
        new_apps = executor.loader.project_state([current, catalog]).apps
        assert [list(new_apps.get_model(*name).objects.order_by("pk").values()) for name in model_names] == before
        assert not new_apps.get_model("organizations", "InstallationConfiguration").objects.exists()
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.parametrize("violation,sqlstate", [
    ("singleton_key", "23514"),
    ("duplicate_singleton", "23505"),
    ("missing_target", "23503"),
    ("null_target", "23502"),
])
def test_postgresql_constraints(violation, sqlstate):
    primary = Organization.objects.create(name="Primary")
    other = Organization.objects.create(name="Other")
    fields = {"primary_organization_id": primary.pk}
    if violation == "singleton_key":
        fields["id"] = 2
    elif violation == "duplicate_singleton":
        assert associate_primary_organization(other) is True
    elif violation == "missing_target":
        fields["primary_organization_id"] = other.pk + 1
    elif violation == "null_target":
        fields["primary_organization_id"] = None

    with pytest.raises(IntegrityError) as failure, transaction.atomic():
        InstallationConfiguration.objects.create(**fields)
    assert failure.value.__cause__.pgcode == sqlstate
    assert InstallationConfiguration.objects.count() == int(violation == "duplicate_singleton")


def test_primary_organization_has_a_unique_database_constraint():
    # The one-to-one uniqueness exists independently of the fixed primary key.
    field = InstallationConfiguration._meta.get_field("primary_organization")
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(
            cursor, InstallationConfiguration._meta.db_table
        )
    assert any(item["unique"] and item["columns"] == [field.column] for item in constraints.values())


def test_primary_lifecycle_protection_and_live_lookup():
    primary = Organization.objects.create(name="Primary")
    other = Organization.objects.create(name="Independent")
    associate_primary_organization(primary)
    with pytest.raises(ProtectedError):
        primary.delete()
    with pytest.raises(IntegrityError) as failure, transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM organizations_organization WHERE id = %s", [primary.pk])
    assert failure.value.__cause__.pgcode == "23503"

    assert get_storefront_organization() == primary
    primary.name = "Renamed"
    primary.status = Organization.STATUS_INACTIVE
    primary.save()
    assert associate_primary_organization(primary) is False
    assert get_primary_organization().name == "Renamed"
    assert get_primary_organization().status == Organization.STATUS_INACTIVE
    with pytest.raises(CatalogNotConfigured):
        get_storefront_organization()
    other.delete()
    assert get_primary_organization() == primary


def test_outer_transaction_rolls_back_organization_and_association():
    with pytest.raises(RuntimeError, match="interrupted"), transaction.atomic():
        primary = Organization.objects.create(name="Interrupted initialization")
        assert associate_primary_organization(primary) is True
        raise RuntimeError("interrupted")

    assert not Organization.objects.exists()
    assert not InstallationConfiguration.objects.exists()

    primary = Organization.objects.create(name="Persisted")
    assert associate_primary_organization(primary) is True
    with pytest.raises(InstallationAssociationConflict), transaction.atomic():
        competing = Organization.objects.create(name="Losing initialization")
        associate_primary_organization(competing)
    assert list(Organization.objects.all()) == [primary]
    assert get_primary_organization() == primary


def test_unrelated_integrity_error_propagates_and_rolls_back(monkeypatch):
    create = InstallationConfiguration.objects.create

    def invalid_insert(**kwargs):
        return create(id=2, **kwargs)

    monkeypatch.setattr(InstallationConfiguration.objects, "create", invalid_insert)
    with pytest.raises(IntegrityError) as failure, transaction.atomic():
        primary = Organization.objects.create(name="Failed initialization")
        associate_primary_organization(primary)
    assert failure.value.__cause__.pgcode == "23514"
    assert not Organization.objects.exists()
    assert not InstallationConfiguration.objects.exists()


def test_concurrent_bootstrap_candidates_use_singleton_constraint(monkeypatch):
    before_insert = Barrier(2)
    create = InstallationConfiguration.objects.create

    def wait_at_insert(**kwargs):
        before_insert.wait(timeout=10)
        return create(**kwargs)

    monkeypatch.setattr(InstallationConfiguration.objects, "create", wait_at_insert)

    def initialize(name):
        try:
            with transaction.atomic():
                candidate = Organization.objects.create(name=name)
                return associate_primary_organization(candidate)
        except InstallationAssociationConflict:
            return False

    assert sorted(run_concurrently(initialize, ["First", "Second"])) == [False, True]
    assert list(Organization.objects.all()) == [get_primary_organization()]
    assert InstallationConfiguration.objects.count() == 1
