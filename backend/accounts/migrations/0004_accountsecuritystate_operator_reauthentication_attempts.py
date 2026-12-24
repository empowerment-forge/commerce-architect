from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_accountprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="accountsecuritystate",
            name="operator_reauthentication_attempts",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
