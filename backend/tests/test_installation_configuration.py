from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test.utils import CaptureQueriesContext

from catalog.models import Product, ProductCommerceConfiguration
from catalog.services import CatalogNotConfigured, get_storefront_organization
from organizations.installation import (
    InstallationAssociationConflict,
    InstallationUninitialized,
    associate_primary_organization,
    get_primary_organization,
)
from organizations.management.commands import import_legacy_installation_configuration as importer
from organizations.models import InstallationConfiguration, Organization, OrganizationMembership


LEGACY_KEY = "STOREFRONT_ORGANIZATION_ID"
IMPORT_COMMAND = "import_legacy_installation_configuration"

pytestmark = pytest.mark.django_db(transaction=True)


def run_import():
    output = StringIO()
    call_command(IMPORT_COMMAND, stdout=output)
    return output.getvalue()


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


def test_schema_migration_keeps_existing_rows_and_leaves_installation_uninitialized(monkeypatch):
    previous = ("organizations", "0003_organizationauditevent")
    current = ("organizations", "0004_installationconfiguration")
    executor = MigrationExecutor(connection)
    executor.migrate([previous])
    try:
        Organization.objects.create(name="Other Organization")
        primary = Organization.objects.create(name="Legacy Organization")
        Product.objects.create(
            organization=primary, name="Legacy product", product_type="physical",
            sku="LEGACY", price="12.00", stock_quantity=5,
        )
        ProductCommerceConfiguration.objects.create(
            organization=primary, is_enabled=True, is_publicly_shown=True,
        )
        user = get_user_model().objects.create_user(username="owner")
        OrganizationMembership.objects.create(
            organization=primary, user=user, role="owner", status="active",
        )
        monkeypatch.setenv(LEGACY_KEY, str(primary.pk))
        models = (Organization, OrganizationMembership, Product, ProductCommerceConfiguration)
        before = [list(model.objects.order_by("pk").values()) for model in models]

        MigrationExecutor(connection).migrate([current])

        assert [list(model.objects.order_by("pk").values()) for model in models] == before
        assert not InstallationConfiguration.objects.exists()
        with pytest.raises(InstallationUninitialized):
            get_primary_organization()

        assert run_import() == "Installation association verified.\n"
        assert get_primary_organization() == primary
        assert [list(model.objects.order_by("pk").values()) for model in models] == before
    finally:
        MigrationExecutor(connection).migrate([current])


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


@pytest.mark.parametrize("status", [Organization.STATUS_ACTIVE, Organization.STATUS_INACTIVE])
def test_import_accepts_both_statuses_and_identical_retry_performs_no_writes(monkeypatch, status):
    Organization.objects.create(name="Other Organization")
    primary = Organization.objects.create(name="Legacy Organization", status=status)
    monkeypatch.setenv(LEGACY_KEY, f" {primary.pk} ")

    assert run_import() == "Installation association verified.\n"
    with CaptureQueriesContext(connection) as queries:
        assert run_import() == "Installation association verified.\n"
    assert not any(query["sql"].startswith(("INSERT", "UPDATE", "DELETE")) for query in queries)
    assert get_primary_organization() == primary
    assert Organization.objects.count() == 2


@pytest.mark.parametrize("value", [
    None, "", "  ", "invalid-private-value", "1.0", "0", "-1", "1_0",
    pytest.param("9" * 5000, id="oversized"), "9223372036854775808",
])
def test_import_rejects_invalid_values_without_writes_or_input_disclosure(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(LEGACY_KEY, raising=False)
    else:
        monkeypatch.setenv(LEGACY_KEY, value)

    primary = Organization.objects.create(name="Existing Organization")
    with pytest.raises(CommandError) as failure:
        run_import()
    assert len(str(failure.value)) < 120
    if value and len(value) > 2:
        assert value not in str(failure.value)
    assert not InstallationConfiguration.objects.exists()
    assert list(Organization.objects.all()) == [primary]


def test_import_rejects_dangling_and_conflicting_targets(monkeypatch):
    primary = Organization.objects.create(name="Installed")
    target = Organization.objects.create(name="Another")
    associate_primary_organization(primary)
    snapshot = list(Organization.objects.order_by("pk").values())

    monkeypatch.setenv(LEGACY_KEY, str(target.pk + 1))
    with pytest.raises(CommandError, match="does not exist"):
        run_import()
    monkeypatch.setenv(LEGACY_KEY, str(target.pk))
    with pytest.raises(CommandError, match="different primary Organization"):
        run_import()

    assert get_primary_organization() == primary
    assert list(Organization.objects.order_by("pk").values()) == snapshot


def test_import_rechecks_deleted_target_before_insert(monkeypatch):
    primary = Organization.objects.create(name="Removed during import")
    monkeypatch.setenv(LEGACY_KEY, str(primary.pk))
    associate = importer.associate_primary_organization

    def delete_before_associating(organization):
        # A separate transaction removes the target after the importer's initial read.
        def delete_target():
            try:
                Organization.objects.filter(pk=primary.pk).delete()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(delete_target).result(timeout=10)
        return associate(organization)

    monkeypatch.setattr(importer, "associate_primary_organization", delete_before_associating)
    with pytest.raises(CommandError, match="does not exist"):
        run_import()
    assert not InstallationConfiguration.objects.exists()


@pytest.mark.parametrize("after_commit", [False, True])
def test_interrupted_import_retries_safely(monkeypatch, after_commit):
    primary = Organization.objects.create(name="Legacy")
    monkeypatch.setenv(LEGACY_KEY, str(primary.pk))

    def interrupt(*args):
        raise KeyboardInterrupt()

    def interrupt_after_inserting(organization):
        associate_primary_organization(organization)
        interrupt()

    with monkeypatch.context() as attempt:
        if after_commit:
            attempt.setattr(importer, "get_primary_organization", interrupt)
        else:
            attempt.setattr(importer, "associate_primary_organization", interrupt_after_inserting)
        with pytest.raises(KeyboardInterrupt):
            run_import()

    assert InstallationConfiguration.objects.exists() == after_commit
    assert run_import() == "Installation association verified.\n"
    assert get_primary_organization() == primary
    assert Organization.objects.count() == 1


def test_concurrent_identical_imports_are_safe(monkeypatch):
    primary = Organization.objects.create(name="Legacy")
    monkeypatch.setenv(LEGACY_KEY, str(primary.pk))

    results = run_concurrently(lambda _: run_import(), [None, None])

    assert results == ["Installation association verified.\n"] * 2
    assert list(Organization.objects.all()) == [get_primary_organization()] == [primary]
    assert InstallationConfiguration.objects.count() == 1
