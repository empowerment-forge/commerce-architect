import django.db.models.deletion
from django.db import migrations, models


def enable_for_existing_organizations(apps, schema_editor):
    organizations = apps.get_model("organizations", "Organization")
    configurations = apps.get_model("organizations", "CIAMConfiguration")
    database = schema_editor.connection.alias
    organization_ids = organizations.objects.using(database).values_list("pk", flat=True)
    for organization_id in organization_ids.iterator(chunk_size=1000):
        configurations.objects.using(database).create(
            organization_id=organization_id, is_enabled=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("organizations", "0005_installationbootstrap_firstownerinvitation"),
    ]

    operations = [
        migrations.CreateModel(
            name="CIAMConfiguration",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_enabled", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("organization", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="ciam_configuration",
                    to="organizations.organization",
                )),
            ],
        ),
        migrations.RunPython(enable_for_existing_organizations, migrations.RunPython.noop),
    ]
