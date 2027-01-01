from django.db import migrations


def preserve_percentage_drafts(apps, schema_editor):
    invoice = schema_editor.quote_name(apps.get_model("invoicing", "Invoice")._meta.db_table)
    line = schema_editor.quote_name(apps.get_model("invoicing", "InvoiceLine")._meta.db_table)
    # Update and lock the Draft before changing its lines, as the application does.
    schema_editor.execute(f"""
        WITH drafts AS (
            UPDATE {invoice}
               SET taxable_subtotal = subtotal,
                   nontaxable_subtotal = 0,
                   taxable_discount = discount_amount,
                   discounted_taxable_subtotal = discounted_subtotal,
                   taxability_review_required = TRUE
             WHERE status = 'draft' AND tax_mode = 'percentage' AND tax_value > 0
               AND taxable_subtotal IS NULL
         RETURNING id
        )
        UPDATE {line}
           SET taxable = TRUE
          FROM drafts
         WHERE {line}.invoice_id = drafts.id
    """)


class Migration(migrations.Migration):
    dependencies = [("invoicing", "0002_line_taxability_and_rates")]

    operations = [migrations.RunPython(preserve_percentage_drafts, migrations.RunPython.noop)]
