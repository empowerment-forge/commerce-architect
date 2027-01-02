from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0006_product_commerce_configuration")]

    operations = [
        migrations.AlterField(
            model_name="product",
            name="product_type",
            field=models.CharField(
                choices=[("physical", "Physical"), ("digital", "Digital"), ("service", "Service")],
                max_length=20,
            ),
        ),
    ]
