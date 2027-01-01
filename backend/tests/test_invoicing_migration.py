import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from contacts.models import Contact
from invoicing.models import EmailAttempt, Invoice, InvoiceSettings, IssuedPDF
from organizations.models import Organization, OrganizationMembership
from tests.test_organization_membership import membership, verified_user


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("populated", [False, True])
def test_invoicing_initial_migration_is_additive_without_backfill(populated):
    try:
        MigrationExecutor(connection).migrate([("invoicing", None)])
        if populated:
            user = verified_user("existing-invoice-operator")
            organization = Organization.objects.create(name="Existing business")
            owner = membership(organization, user, "owner")
            contact = Contact.objects.create(organization=organization, company_name="Existing customer")

        target = ("invoicing", "0001_initial")
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        historical = executor.loader.project_state([target]).apps
        for model in (Invoice, InvoiceSettings, IssuedPDF, EmailAttempt):
            assert not historical.get_model("invoicing", model.__name__).objects.exists()
        if populated:
            assert OrganizationMembership.objects.get(pk=owner.pk).user_id == user.pk
            assert Contact.objects.get(pk=contact.pk).company_name == "Existing customer"
            assert Organization.objects.get(pk=organization.pk).name == "Existing business"
    finally:
        call_command("migrate", verbosity=0)


@pytest.mark.django_db(transaction=True)
def test_taxability_migration_preserves_legacy_amounts_and_official_documents():
    from datetime import date
    from decimal import Decimal
    from io import BytesIO

    from django.utils import timezone
    from reportlab.pdfgen.canvas import Canvas

    from invoicing.models import InvoiceLine, TaxRateProfile
    from tests.test_invoicing_api import LETTERHEAD, assert_watermark, issue, pdf_pages, root, send_json
    from tests.test_operator_reauthentication import authenticated_client

    target = ("invoicing", "0001_initial")
    org = Organization.objects.create(name="Legacy invoices")
    owner = verified_user("tax-migration-owner")
    membership(org, owner, "owner")
    client = authenticated_client(owner)
    buffer = BytesIO()
    document = Canvas(buffer)
    document.drawString(50, 700, "Historic invoice with unknown line taxability")
    document.save()
    original = buffer.getvalue()
    try:
        MigrationExecutor(connection).migrate([target])
        old = MigrationExecutor(connection).loader.project_state([target]).apps
        old_invoice = old.get_model("invoicing", "Invoice")
        old_line = old.get_model("invoicing", "InvoiceLine")
        old_pdf = old.get_model("invoicing", "IssuedPDF")
        old_settings = old.get_model("invoicing", "InvoiceSettings")
        old_settings.objects.create(organization_id=org.pk, next_number=11, starting_number_locked=True)
        values = {
            "organization_id": org.pk, "invoice_date": date(2029, 7, 1), "due_date": date(2029, 7, 1),
            "bill_to": {"name": "Legacy buyer"}, "letterhead": LETTERHEAD, "subtotal": Decimal("100.00"),
            "discounted_subtotal": Decimal("90.00"), "discount_value": Decimal("10.00"),
            "discount_amount": Decimal("10.00"), "tax_mode": "percentage", "tax_value": Decimal("7.2501"),
            "tax_amount": Decimal("6.53"), "total_due": Decimal("96.53"), "revision": 3,
        }
        percentage = old_invoice.objects.create(**values)
        fixed = old_invoice.objects.create(**{**values, "tax_mode": "fixed", "tax_value": Decimal("6.53")})
        zero = old_invoice.objects.create(**{**values, "tax_value": 0, "tax_amount": 0, "total_due": 90})
        issued = old_invoice.objects.create(**values, status="issued", number=9, issued_at=timezone.now())
        voided = old_invoice.objects.create(
            **values, status="void", number=10, issued_at=timezone.now(), voided_at=timezone.now(),
        )
        for invoice in (percentage, fixed, zero, issued, voided):
            old_line.objects.create(invoice=invoice, position=0, description="Old line", quantity=1,
                                    unit_price=100, extended_amount=100)
        for invoice in (issued, voided):
            old_pdf.objects.create(invoice=invoice, content=original)
        call_command("migrate", verbosity=0)
        late = old_invoice.objects.create(**values)
        old_line.objects.create(invoice=late, position=0, description="Late legacy line", quantity=1,
                                unit_price=100, extended_amount=100)

        assert not TaxRateProfile.objects.exists()
        settings = InvoiceSettings.objects.get(organization=org)
        assert settings.default_line_taxable is False and settings.default_tax_profile_id is None
        assert settings.next_number == 11 and settings.starting_number_locked
        migrated = Invoice.objects.get(pk=percentage.pk)
        assert migrated.taxability_review_required and migrated.revision == 3
        assert migrated.taxable_subtotal == migrated.subtotal == Decimal("100.00")
        assert migrated.taxable_discount == migrated.discount_amount == Decimal("10.00")
        assert migrated.discounted_taxable_subtotal == migrated.discounted_subtotal == Decimal("90.00")
        assert InvoiceLine.objects.get(invoice_id=percentage.pk).taxable is True
        for legacy in (fixed, zero, issued, voided):
            after = Invoice.objects.get(pk=legacy.pk)
            assert (after.total_due, after.tax_amount, after.tax_value) == (legacy.total_due, legacy.tax_amount, legacy.tax_value)
            assert not after.taxability_review_required
            assert after.taxable_subtotal is None and InvoiceLine.objects.get(invoice=after).taxable is None

        def route(invoice):
            return root(org) + str(invoice.pk) + "/"

        path = route(percentage)
        late_detail = client.get(route(late)).json()
        assert late_detail["taxability_review_required"] and late_detail["lines"][0]["taxable"]
        assert late_detail["total_due"] == "96.53"
        assert late_detail["taxable_net_subtotal"] == "100.00"
        send_json(client, route(late) + "issue/", {"revision": 3}, 400)
        blocked = send_json(client, path + "issue/", {"revision": 3}, 400)
        assert "confirm_taxability_review" in blocked["errors"]
        saved = send_json(client, path, {"revision": 3, "notes": "Reviewed separately"}, 200, "patch")
        assert saved["tax"]["value"] == "7.2501" and saved["total_due"] == "96.53"
        assert saved["taxability_review_required"]
        assert_watermark(pdf_pages(client.get(path + "pdf/draft/?revision=4").content)[0], "DRAFT")
        reviewed = send_json(client, path, {"revision": 4, "confirm_taxability_review": True}, 200, "patch")
        assert not reviewed["taxability_review_required"] and reviewed["revision"] == 5
        assert issue(client, path, 5)["number"] == 11

        old_input = {"description": "Old line", "quantity": "1", "unit_price": "100"}
        send_json(client, route(fixed), {"revision": 3, "notes": "Review still needed"}, 400, "patch")
        send_json(client, route(fixed), {"revision": 3, "lines": [old_input]}, 400, "patch")
        fixed_result = send_json(client, route(fixed), {"revision": 3, "lines": [dict(old_input, taxable=False)]}, 200, "patch")
        assert fixed_result["tax"]["amount"] == "6.53" and fixed_result["total_due"] == "96.53"
        assert fixed_result["taxable_subtotal"] == "0.00"
        for historical in (issued, voided):
            detail = client.get(route(historical)).json()
            assert detail["lines"][0]["taxable"] is None and detail["taxable_subtotal"] is None
            assert detail["taxable_net_subtotal"] is None and detail["nontaxable_net_subtotal"] is None
            assert detail["line_discount_total"] == "0.00" and detail["net_subtotal"] == detail["subtotal"]
            assert detail["lines"][0]["net_extended_amount"] == detail["lines"][0]["extended_amount"]
            assert detail["total_due"] == "96.53"
            assert client.get(route(historical) + "pdf/original/").content == original
        assert client.get(route(issued) + "pdf/").content == original
        assert_watermark(pdf_pages(client.get(route(voided) + "pdf/").content)[0], "VOID")
        copy = send_json(client, route(issued) + "duplicate/", {}, 201)
        assert copy["taxability_review_required"] and copy["lines"][0]["taxable"]
        assert copy["tax"]["value"] == "7.2501" and copy["total_due"] == "96.53"
    finally:
        call_command("migrate", verbosity=0)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("review_required", [True, False])
def test_line_discount_migration_keeps_existing_draft_and_preview(review_required):
    from tests.test_invoicing_api import pdf_pages, root
    from tests.test_operator_reauthentication import authenticated_client
    from tests.test_product_commerce_capability import operator

    org, request = operator("line-migration-owner")
    client = authenticated_client(request.user)
    target = ("invoicing", "0003_review_legacy_percentage_drafts")
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        historical = executor.loader.project_state([target]).apps
        old_invoice = historical.get_model("invoicing", "Invoice")
        old_line = historical.get_model("invoicing", "InvoiceLine")
        invoice = old_invoice.objects.create(
            organization_id=org.pk, revision=7, subtotal="100.00", discount_value="12.3456", discount_amount="12.35",
            discounted_subtotal="87.65", tax_value="7.2501", tax_amount="6.35", total_due="94.00",
            taxable_subtotal="100.00", nontaxable_subtotal="0.00", taxable_discount="12.35",
            discounted_taxable_subtotal="87.65", taxability_review_required=review_required,
        )
        old_line.objects.create(invoice=invoice, position=0, description="Old line", quantity="1",
                                unit_price="100.00", extended_amount="100.00", taxable=True)

        call_command("migrate", verbosity=0)
        saved = Invoice.objects.get(pk=invoice.pk)
        assert saved.updated_at == invoice.updated_at
        path = root(org) + str(invoice.pk) + "/"
        detail = client.get(path).json()
        assert detail["taxability_review_required"] is review_required
        assert detail["revision"] == 7 and detail["total_due"] == "94.00"
        assert detail["discount"] == {"mode": "percentage", "value": "12.3456", "amount": "12.35"}
        assert detail["tax"] == {"mode": "percentage", "value": "7.2501", "amount": "6.35"}
        assert detail["taxable_net_subtotal"] == detail["net_subtotal"] == "100.00"
        assert detail["nontaxable_net_subtotal"] == "0.00"
        assert detail["line_discount_total"] == "0.00"
        line, = detail["lines"]
        assert line["discount"] == {"mode": "percentage", "value": "0.00", "amount": "0.00"}
        assert line["net_extended_amount"] == "100.00"
        preview = pdf_pages(client.get(path + "pdf/draft/?revision=7").content)[0].extract_text()
        assert "$94.00" in preview and "Taxable Quantity" in " ".join(preview.split())
    finally:
        call_command("migrate", verbosity=0)
