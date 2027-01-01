import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.fixture(autouse=True)
def restore_membership_schema():
    yield
    call_command("migrate", verbosity=0)


@pytest.mark.django_db(transaction=True)
def test_membership_migration_applies_cleanly_without_seeding_rows():
    executor = MigrationExecutor(connection)
    executor.migrate([("organizations", "0001_initial")])
    executor = MigrationExecutor(connection)
    executor.migrate([("organizations", "0003_organizationauditevent")])
    assert executor.loader.project_state(
        [("organizations", "0003_organizationauditevent")]
    ).apps.get_model("organizations", "OrganizationMembership").objects.count() == 0
    assert executor.loader.project_state(
        [("organizations", "0003_organizationauditevent")]
    ).apps.get_model("organizations", "OrganizationAuditEvent").objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_membership_migration_preserves_existing_organization_and_user_data():
    executor = MigrationExecutor(connection)
    executor.migrate([("organizations", "0001_initial")])
    old_apps = executor.loader.project_state(
        [("organizations", "0001_initial"), ("auth", "0012_alter_user_first_name_max_length")]
    ).apps
    OldOrganization = old_apps.get_model("organizations", "Organization")
    OldUser = old_apps.get_model("auth", "User")
    organization = OldOrganization.objects.create(name="Existing Organization")
    user = OldUser.objects.create_user(username="existing-user", email="existing@example.com")

    executor = MigrationExecutor(connection)
    target = [("organizations", "0003_organizationauditevent"), ("auth", "0012_alter_user_first_name_max_length")]
    executor.migrate(target)
    apps = executor.loader.project_state(target).apps
    Organization = apps.get_model("organizations", "Organization")
    User = apps.get_model("auth", "User")
    assert Organization.objects.get(pk=organization.pk).name == "Existing Organization"
    assert User.objects.get(pk=user.pk).email == "existing@example.com"


@pytest.mark.django_db(transaction=True)
def test_website_settings_migration_defaults_existing_primary_organization():
    from organizations.installation import get_primary_organization

    old_target = [("organizations", "0006_ciam_configuration")]
    executor = MigrationExecutor(connection)
    executor.migrate(old_target)
    old_apps = executor.loader.project_state(old_target).apps
    organization = old_apps.get_model("organizations", "Organization").objects.create(name="Existing Primary")
    old_apps.get_model("organizations", "InstallationConfiguration").objects.create(
        primary_organization=organization,
    )

    call_command("migrate", verbosity=0)
    primary = get_primary_organization()
    assert primary.pk == organization.pk and primary.name == "Existing Primary"
    assert primary.website_title == "Commerce Architect"
    assert primary.website_description == "Authentication and catalog development surface"
