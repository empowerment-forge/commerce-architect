from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("organizations", "0006_ciam_configuration")]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="website_title",
            field=models.CharField(default="Commerce Architect", max_length=120),
        ),
        migrations.AddField(
            model_name="organization",
            name="website_description",
            field=models.CharField(
                blank=True, default="Authentication and catalog development surface", max_length=300,
            ),
        ),
    ]
