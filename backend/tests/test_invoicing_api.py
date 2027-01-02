from datetime import timedelta
from io import BytesIO
from threading import Event
from time import monotonic, sleep
from unicodedata import normalize
from uuid import uuid4

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from PIL import Image, PngImagePlugin
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas
from rest_framework.test import APIClient

from accounts.models import AccountSecurityState
from invoicing import documents, email_delivery, services
from invoicing.errors import InvoiceError
from invoicing.models import MAX_NUMBER, MAX_PDF_BYTES, EmailAttempt, Invoice, InvoiceSettings, IssuedPDF
from organizations.models import OrganizationAuditEvent, OrganizationMembership
from organizations.permissions import INVOICES_VOID
from tests.test_contacts_api import assert_private
from tests.test_operator_reauthentication import authenticated_client
from tests.test_organization_membership import membership, verified_user
from tests.test_product_commerce_capability import operator, run_in_parallel


pytestmark = pytest.mark.django_db
LOC_MEM = "django.core.mail.backends.locmem.EmailBackend"
ADDRESS = {"line1": "1 Main Street", "locality": "Montréal", "country": "Canada"}
LETTERHEAD = {"business_name": "Café Central", "address": ADDRESS}
BASIC = {
    "invoice_date": "2028-02-28",
    "bill_to": {"name": "Zoë Smith"},
    "letterhead": LETTERHEAD,
    "lines": [{"description": "Supplier service", "quantity": "1", "unit_price": "10.10"}],
}


def root(org):
    return f"/api/operator/organizations/{org.pk}/invoices/"


def send_json(client, url, payload, status, method="post"):
    response = getattr(client, method)(url, payload, format="json")
    assert_private(response, status)
    return response.json()


def create(client, org, payload=None):
    result = send_json(client, root(org), BASIC if payload is None else payload, 201)
    return root(org) + result["id"] + "/", result


def issue(client, url, revision=1):
    return send_json(client, url + "issue/", {"revision": revision}, 200)


def pdf_pages(data):
    return PdfReader(BytesIO(data)).pages


def assert_watermark(page, mark):
    assert mark in page.extract_text()
    transforms = [operands for operands, operator in page.get_contents().operations if operator == b"cm"]
    assert any(matrix[0] and matrix[1] and matrix[2] and matrix[3] for matrix in transforms)
    assert any(0 < state.get("/ca", 1) < 1 for state in page["/Resources"]["/ExtGState"].values())


def add_operator(org, name, role):
    user = verified_user(name)
    membership(org, user, role)
    return authenticated_client(user)


@pytest.fixture
def scope():
    org, request = operator("invoice-owner")
    return org, authenticated_client(request.user)


@pytest.fixture
def delivery(settings):
    settings.MAILERS = {"default": {"BACKEND": LOC_MEM}}


@pytest.mark.parametrize("role", ["owner", "administrator", "manager", "staff"])
def test_permissions_and_lifecycle(scope, role, delivery):
    org, owner = scope
    client = owner if role == "owner" else add_operator(org, f"invoice-{role}", role)
    url, _ = create(client, org)
    patched = send_json(client, url, {"revision": 1, "notes": "Operator notes"}, 200, "patch")
    assert patched["revision"] == 2
    assert send_json(client, url, {"revision": 2, "notes": "Operator notes"}, 200, "patch") == patched
    assert_private(client.get(url + "pdf/draft/?revision=2"), 200)
    duplicate = send_json(client, url + "duplicate/", {}, 201)
    assert_private(client.delete(root(org) + duplicate["id"] + "/?revision=1"), 204)
    settings_url = root(org) + "settings/"
    can_configure = role in {"owner", "administrator"}
    assert_private(client.get(settings_url), 200 if can_configure else 403)
    assert_private(client.patch(settings_url, {"starting_number": 11}, format="json"), 200 if can_configure else 403)
    if role == "staff":
        assert send_json(client, url + "issue/", {"revision": 2}, 403)["code"] == "operator_not_authorized"
        issued = issue(owner, url, 2)
    else:
        issued = issue(client, url, 2)
    assert issued["number"] == (11 if can_configure else 1)
    assert_private(client.get(url + "pdf/"), 200)
    assert_private(client.get(url + "pdf/original/"), 200)
    assert not getattr(mail, "outbox", [])
    email = send_json(client, url + "email/", {"operation_id": str(uuid4()), "recipient": "invoice@example.com"}, 201)
    assert email["status"] == "submitted"
    assert "recipient" not in email
    assert_private(client.post(url + "void/", {}, format="json"), 200 if can_configure else 403)
    if not can_configure:
        send_json(owner, url + "void/", {}, 200)
    assert_private(client.get(url + "pdf/"), 200)
    assert_private(client.get(url + "pdf/original/"), 200)


def test_default_settings_and_draft_composition(scope):
    org, client = scope
    settings_url = root(org) + "settings/"
    assert client.get(settings_url).json() == {
        "letterhead": {}, "has_graphic": False, "starting_number": 1, "starting_number_locked": False,
        "default_line_taxable": False, "default_tax_profile_id": None,
    }
    assert not InvoiceSettings.objects.exists()
    url, draft = create(client, org, {})
    assert draft["letterhead"] == {"business_name": org.name}
    assert draft["bill_to"] == {}
    assert draft["invoice_date"] is None and draft["due_date"] is None
    assert draft["number"] is None and draft["revision"] == 1 and draft["lines"] == []
    assert draft["discount"] == {"mode": "percentage", "value": "0.0000", "amount": "0.00"}
    assert send_json(client, url + "issue/", {"revision": 1}, 400)["code"] == "invalid_request"
    assert client.get(url + "pdf/draft/?revision=1").content.startswith(b"%PDF")
    response = send_json(client, url, {
        "revision": 1, "invoice_date": "2028-02-28", "terms": {"kind": "net_days", "days": 2}, "notes": "Two\nlines",
    }, 200, "patch")
    assert response["due_date"] == "2028-03-01"
    assert response["notes"] == "Two\nlines"
    assert send_json(client, url, {"revision": 2, "invoice_date": None}, 200, "patch")["due_date"] is None
    assert InvoiceSettings.objects.count() == 1


@pytest.mark.parametrize(("discount", "tax", "expected"), [
    ({"mode": "percentage", "value": "12.5"}, {"mode": "percentage", "value": "7.25"}, ("1.26", "8.84", "0.64", "9.48")),
    ({"mode": "fixed", "value": "1.26"}, {"mode": "percentage", "value": "7.25"}, ("1.26", "8.84", "0.64", "9.48")),
    ({"mode": "percentage", "value": "12.5000"}, {"mode": "fixed", "value": "0.64"}, ("1.26", "8.84", "0.64", "9.48")),
    ({"mode": "fixed", "value": "10.10"}, {"mode": "fixed", "value": "1.50"}, ("10.10", "0.00", "1.50", "1.50")),
    ({"mode": "percentage", "value": "100"}, {"mode": "percentage", "value": "100"}, ("10.10", "0.00", "0.00", "0.00")),
])
def test_money_and_duplicate(scope, discount, tax, expected):
    org, client = scope
    url, draft = create(client, org, {
        **BASIC, "discount": discount, "tax": tax, "reference_number": "REF",
        "terms": {"kind": "fixed_date", "date": "2028-02-29"},
        "lines": [
            {"description": "Rounded up", "quantity": "0.005", "unit_price": "1.00", "taxable": True},
            {"description": "Second", "quantity": "3", "unit_price": "3.03", "taxable": True},
            {"description": "Third", "quantity": "1", "unit_price": "1.00", "taxable": True},
        ],
    })
    assert [line["extended_amount"] for line in draft["lines"]] == ["0.01", "9.09", "1.00"]
    assert draft["subtotal"] == "10.10"
    official = issue(client, url)
    duplicate = send_json(client, url + "duplicate/", {}, 201)
    for row in (draft, official, duplicate):
        assert (row["discount"]["amount"], row["discounted_subtotal"], row["tax"]["amount"], row["total_due"]) == expected
    for field in ("discount", "tax", "lines", "bill_to", "letterhead"):
        assert draft[field] == official[field] == duplicate[field]
    assert duplicate["terms"] == {"kind": "fixed_date"}
    assert duplicate["invoice_date"] is None and duplicate["due_date"] is None and duplicate["reference_number"] == ""
    assert duplicate["last_email_attempt"] is None and duplicate["number"] is None
    assert OrganizationAuditEvent.objects.get(action="invoicing.invoice.duplicated").after_state["source_id"] == draft["id"]


@pytest.mark.parametrize("payload", [
    {"discount": {"mode": "fixed", "value": "10.11"}},
    {"discount": {"mode": "fixed", "value": "0.001"}},
    {"tax": {"mode": "percentage", "value": "7.12345"}},
    {"tax": {"mode": "percentage", "value": "100.0001"}},
    {"tax": {"mode": "fixed", "value": "999999999999.99"}},
    {"tax": {"mode": "fixed", "value": 1}},
    {"tax": {"mode": "fixed", "value": "+1"}},
    {"tax": {"mode": "fixed", "value": "1e0"}},
    {"tax": {"mode": "fixed", "value": "1", "amount": "1"}},
    {"lines": [{"description": "Overflow", "quantity": "2", "unit_price": "999999999999.99"}]},
    {"lines": [{"description": "Subtotal overflow", "quantity": "1", "unit_price": "999999999999.99"}] * 2},
    {"lines": [{"description": "Quantity", "quantity": "0", "unit_price": "1"}]},
    {"lines": [{"description": "Quantity", "quantity": "1.0001", "unit_price": "1"}]},
    {"lines": [{"description": "Quantity", "quantity": "1000000", "unit_price": "1"}]},
    {"lines": [{"description": "Unit price", "quantity": "1", "unit_price": "1.001"}]},
    {"terms": {"kind": "due_on_receipt", "days": 1}},
    {"terms": {"kind": "net_days", "days": 3651}},
    {"terms": {"kind": "fixed_date", "date": "2028-02-27"}},
    {"invoice_date": "9999-12-31", "terms": {"kind": "net_days", "days": 1}},
    {"bill_to": {"name": "Customer", "address": {"country": "Canada"}}},
    {"bill_to": {"email": "invalid-private-value"}},
    {"number": 7}, {"revision": 1}, {"organization": 1}, {"status": "issued"}, {"total_due": "0"},
])
def test_reject_invalid_composition(scope, payload):
    org, client = scope
    response = send_json(client, root(org), {**BASIC, **payload}, 400)
    assert response["code"] == "invalid_request"
    assert response["errors"]
    assert "invalid-private-value" not in str(response)
    assert not Invoice.objects.exists()
    assert not InvoiceSettings.objects.exists()


def test_revision_state_and_isolated_numbering(scope):
    org, client = scope
    another, another_request = operator("invoice-another")
    another_client = authenticated_client(another_request.user)
    settings_url = root(org) + "settings/"
    send_json(client, settings_url, {"starting_number": MAX_NUMBER - 1}, 200, "patch")
    url, draft = create(client, org)
    send_json(client, url, {"revision": 1, "reference_number": "change"}, 200, "patch")
    assert_client_conflict = "invoice_revision_conflict"
    assert send_json(client, url, {"revision": 1, "notes": "stale"}, 409, "patch")["code"] == assert_client_conflict
    assert client.delete(url + "?revision=1").json()["code"] == assert_client_conflict
    assert client.get(url + "pdf/draft/?revision=1").json()["code"] == assert_client_conflict
    assert send_json(client, url + "issue/", {"revision": 1}, 409)["code"] == assert_client_conflict
    first = issue(client, url, 2)
    assert first["number"] == MAX_NUMBER - 1 and issue(client, url, 2) == first
    assert send_json(client, settings_url, {"starting_number": 1}, 409, "patch")["code"] == "invoice_numbering_locked"
    voided = send_json(client, url + "void/", {}, 200)
    assert send_json(client, url + "void/", {}, 200) == voided
    assert send_json(client, url + "issue/", {"revision": 2}, 409)["code"] == "invoice_state_conflict"
    assert client.delete(url + "?revision=2").json()["code"] == "invoice_state_conflict"
    duplicated = send_json(client, url + "duplicate/", {}, 201)
    replacement = root(org) + duplicated["id"] + "/"
    send_json(client, replacement, {"revision": 1, "invoice_date": "2028-04-05"}, 200, "patch")
    assert issue(client, replacement, 2)["number"] == MAX_NUMBER
    exhausted, _ = create(client, org)
    assert send_json(client, exhausted + "issue/", {"revision": 1}, 409)["code"] == "invoice_numbering_exhausted"
    assert client.get(exhausted).json()["number"] is None
    other_url, _ = create(another_client, another)
    assert issue(another_client, other_url)["number"] == 1
    assert Invoice.objects.get(pk=draft["id"]).number == MAX_NUMBER - 1


@pytest.mark.parametrize(("failure", "status", "code"), [
    ("renderer", 500, "invoice_pdf_failed"),
    ("size", 422, "invoice_pdf_too_large"),
    ("audit", 500, "invoicing_unavailable"),
    ("persistence", 500, "invoicing_unavailable"),
])
def test_issuance_rollback(scope, monkeypatch, failure, status, code):
    org, client = scope
    url, _ = create(client, org)

    def raise_error(*args, **kwargs):
        if failure == "renderer":
            raise InvoiceError("invoice_pdf_failed")
        raise IntegrityError("PRIVATE diagnosed data")

    with monkeypatch.context() as patch:
        if failure == "renderer":
            patch.setattr(documents, "render", raise_error)
        elif failure == "size":
            patch.setattr(documents, "render", lambda *_: b"x" * (MAX_PDF_BYTES + 1))
        elif failure == "audit":
            patch.setattr(services, "append_audit_event", raise_error)
        else:
            patch.setattr(IssuedPDF.objects, "create", raise_error)
        result = send_json(client, url + "issue/", {"revision": 1}, status)
        assert result["code"] == code
        assert "PRIVATE" not in str(result)
    assert not IssuedPDF.objects.exists()
    assert InvoiceSettings.objects.get(organization=org).next_number == 1
    assert not InvoiceSettings.objects.get(organization=org).starting_number_locked
    assert Invoice.objects.get().status == "draft"
    assert issue(client, url)["number"] == 1


def test_search_paging_private_and_scope(scope):
    org, client = scope
    private_org, _ = operator("invoice-private-org")
    issued_url, _ = create(client, org, {**BASIC, "reference_number": "PO_%#42", "bill_to": {"company_name": "Älv AB"}})
    issue(client, issued_url)
    Invoice.objects.bulk_create([Invoice(organization=org) for _ in range(51)])
    first = client.get(root(org)).json()
    assert first["page"] == 1 and first["has_more"] and len(first["results"]) == 50
    second = client.get(root(org) + "?page=2").json()
    assert second["page"] == 2 and not second["has_more"] and len(second["results"]) == 2
    assert first["results"][0]["id"] != second["results"][0]["id"]
    for raw in ("  po_%#", "älv", "1"):
        found = send_json(client, root(org) + "search/", {"query": raw, "status": "issued"}, 200)
        assert len(found["results"]) == 1
    assert send_json(client, root(org) + "search/", {"query": '"', "status": "issued"}, 200)["results"] == []
    assert client.get(root(org) + "?query=private").status_code == 400
    assert client.get(root(org) + "?page=1&page=2").status_code == 400
    assert_private(APIClient().get(root(org)), 401)
    assert_private(client.get(root(private_org)), 403)
    private_client = add_operator(private_org, "invoice-private-staff", "staff")
    foreign_id = issued_url.split("/")[-2]
    for variant in ("", "pdf/", "pdf/draft/?revision=1", "pdf/original/"):
        missing = private_client.get(root(private_org) + foreign_id + "/" + variant)
        assert_private(missing, 404)
        another = private_client.get(root(private_org) + str(uuid4()) + "/" + variant)
        assert missing.json() == another.json()
    technical = verified_user("invoice-django-superuser")
    technical.is_staff = technical.is_superuser = True
    technical.save()
    assert_private(authenticated_client(technical).get(root(org)), 403)


def test_revoked_membership_and_stale_generation(scope):
    org, client = scope
    url, _ = create(client, org)
    member = verified_user("invoice-revoked")
    record = membership(org, member, "staff")
    viewer = authenticated_client(member)
    assert_private(viewer.get(url), 200)
    OrganizationMembership.objects.filter(pk=record.pk).update(status="revoked")
    assert_private(viewer.get(url + "pdf/draft/?revision=1"), 403)
    other = verified_user("invoice-stale")
    membership(org, other, "staff")
    stale = authenticated_client(other)
    assert_private(stale.get(url), 200)
    AccountSecurityState.objects.filter(user=other).update(session_generation=99)
    assert_private(stale.get(url), 403)


def test_five_line_branded_pdf_fits_with_top_aligned_wrapping_header(scope):
    org, client = scope
    logo = BytesIO()
    Image.new("RGB", (600, 240), (30, 80, 170)).save(logo, "PNG")
    assert_private(client.post(root(org) + "settings/graphic/", {
        "graphic": SimpleUploadedFile("logo.png", logo.getvalue()),
    }), 200)
    sender = {
        "business_name": "Northwest Commercial Design and Fabrication Cooperative",
        "address": {"line1": "1700 Northern Waterfront Industrial Parkway", "line2": "Suite 550",
                    "locality": "Portland", "region": "OR", "postal_code": "97201", "country": "United States"},
        "phone": "+1 503 555 0100",
        "email": "northwest-commercial-fabrication-accounts@example.com",
    }
    recipient = {
        "name": "Alex Morgan", "company_name": "Southeast Regional Research and Development Associates",
        "address": {"line1": "2900 Southern Riverfront Research and Technology Avenue", "line2": "Building 810",
                    "locality": "Raleigh", "region": "NC", "postal_code": "27601", "country": "United States"},
        "phone": "+1 919 555 0100",
        "email": "southeast-research-and-development-payables@example.com",
    }
    descriptions = ("Design", "Materials", "Fabrication", "Delivery", "Installation")
    url, _ = create(client, org, {
        **BASIC, "letterhead": sender, "bill_to": recipient, "reference_number": "PO-591",
        "terms": {"kind": "net_days", "days": 30}, "notes": "Thank you for your business.",
        "payment_instructions": "Pay by bank transfer.",
        "discount": {"mode": "percentage", "value": "10"}, "tax": {"mode": "percentage", "value": "7"},
        "lines": [{"description": label, "quantity": "1", "unit_price": "100", "taxable": index % 2 == 0}
                  for index, label in enumerate(descriptions)],
    })
    draft = client.get(url + "pdf/draft/?revision=1")
    assert_private(draft, 200)
    issue(client, url)
    official = client.get(url + "pdf/")
    assert_private(official, 200)

    for response, first_label in ((draft, "Invoice date: 2028-02-28"), (official, "Invoice number: 000001")):
        page, = pdf_pages(response.content)
        spans = []
        images = []

        def visit_text(text, cm, tm, font, size):
            if text.strip():
                spans.append((normalize("NFKC", text.strip()), cm[4] + tm[4], cm[5] + tm[5]))

        def visit_operand(operator, args, cm, tm):
            if operator == b"Do":
                images.append(cm)

        text = normalize("NFKC", page.extract_text(visitor_text=visit_text, visitor_operand_before=visit_operand))
        positions = {label: (x, y) for label, x, y in spans}
        left, middle, right = (positions[label] for label in (first_label, "From", "Bill to"))
        assert left[0] < middle[0] < right[0]
        assert (middle[1], right[1]) == pytest.approx((left[1], left[1]))
        logo_matrix, = images
        assert positions["Invoice"][1] > logo_matrix[5] + logo_matrix[3] > logo_matrix[5] > left[1]
        for party, x in ((sender, middle[0]), (recipient, right[0])):
            column = [label for label, span_x, y in spans
                      if span_x == x and positions["Description"][1] < y < left[1]]
            column_text = " ".join(column)
            address = party["address"]
            for field in (party.get("business_name") or party["company_name"], address["line1"], address["line2"],
                          " ".join(address[key] for key in ("locality", "region", "postal_code")),
                          address["country"], party["phone"]):
                assert field in column_text
            email_lines = column[column.index(party["phone"]) + 1:]
            assert len(email_lines) > 1 and "".join(email_lines) == party["email"]
        assert all(label in text for label in (
            "Alex Morgan", "Invoice date: 2028-02-28", "Reference: PO-591", "Terms: Net 30 days",
            "Due date: 2028-03-29", "Description", "Taxable", "Quantity", "Unit price", "Amount", *descriptions,
            "Invoice subtotal", "Subtotal", "Invoice-wide discount (10.00%)", "Discounted subtotal",
            "Tax calculation", "Taxable net subtotal", "Taxable portion of invoice-wide discount",
            "Taxable amount after discounts", "Amount due",
            "Tax (Custom rate, 7.00%)", "Total due (USD)", "$468.90", "Thank you for your business.",
            "Pay by bank transfer.",
        ))
        assert text.count("✓") == 3 and text.count("–") == 2
    assert_watermark(pdf_pages(draft.content)[0], "DRAFT")
    assert "DRAFT" not in text


@pytest.mark.parametrize(("field", "label"), [("notes", "Notes"), ("payment_instructions", "Payment instructions")])
def test_pdf_moves_section_heading_with_its_content(scope, field, label):
    org, client = scope
    content = "Please include the invoice number."
    url, _ = create(client, org, {
        **BASIC, field: content, "discount": {"mode": "percentage", "value": "10.00"},
        "lines": [{**BASIC["lines"][0], "taxable": index % 2 == 0} for index in range(23)],
    })
    response = client.get(url + "pdf/draft/?revision=1")
    assert_private(response, 200)
    first, second = (normalize("NFKC", page.extract_text()) for page in pdf_pages(response.content))
    assert "Total due (USD)" in first and label not in first
    assert f"{label}\n{content}" in second


def test_very_tall_invoice_header_can_continue_on_the_next_page(scope):
    org, client = scope
    name_parts = [f"R{index:02d}" for index in range(60)]
    url, _ = create(client, org, {**BASIC, "bill_to": {"name": "\n".join(name_parts)}})
    response = client.get(url + "pdf/draft/?revision=1")
    assert_private(response, 200)
    first, second = (page.extract_text() for page in pdf_pages(response.content))
    assert "From" in first and "Café Central" in first
    assert "Bill to\n" in first and name_parts[0] in first and name_parts[-1] in second
    assert all((first + second).count(part) == 1 for part in name_parts)
    assert "Supplier service" in second


def test_pdf_multipage_original_contact_and_graphic_snapshots(scope, monkeypatch):
    org, client = scope
    contact_url = f"/api/operator/organizations/{org.pk}/contacts/"
    contact = send_json(client, contact_url, {"first_name": "Zoë", "postal_addresses": [ADDRESS]}, 201)
    settings_url = root(org) + "settings/"
    send_json(client, settings_url, {"letterhead": LETTERHEAD}, 200, "patch")
    image_data = BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "PRIVATE metadata")
    Image.new("RGBA", (40, 30), (30, 80, 170, 150)).save(image_data, "PNG", pnginfo=metadata)
    graphic_url = settings_url + "graphic/"
    assert_private(client.post(graphic_url, {"graphic": SimpleUploadedFile("good.png", image_data.getvalue())}), 200)
    assert b"PRIVATE" not in bytes(InvoiceSettings.objects.get().graphic)
    lines = [{"description": f"Line {index} <img src='https://example.invalid/image'/> " + "字" * 445,
              "quantity": "1.005", "unit_price": "11"} for index in range(100)]
    url, draft = create(client, org, {
        "bill_to": {"name": contact["first_name"], "address": ADDRESS}, "invoice_date": "2028-02-28",
        "lines": lines, "notes": "Žółć Αθήνα Київ שלום مرحبا नमस्ते สวัสดี বাংলা\n" + "A" * 1800,
        "payment_instructions": "Payment information\n" + "B" * 1970,
    })
    assert draft["has_graphic"]
    draft_pdf = client.get(url + "pdf/draft/?revision=1")
    assert_private(draft_pdf, 200)
    assert draft_pdf["X-Invoice-Revision"] == "1"
    assert draft_pdf["Content-Disposition"].startswith("inline;")
    assert draft_pdf["Content-Type"] == "application/pdf"
    assert draft_pdf["X-Content-Type-Options"] == "nosniff"
    assert client.get(url + "pdf/draft/?revision=1&download=1")["Content-Disposition"].startswith("attachment;")
    pages = pdf_pages(draft_pdf.content)
    assert len(pages) > 2
    page_texts = [page.extract_text() for page in pages]
    assert all("DRAFT" in text for text in page_texts)
    for page in pages:
        assert_watermark(page, "DRAFT")
    assert PdfReader(BytesIO(draft_pdf.content)).metadata.title == "Draft Invoice"
    assert all(text.count("Description") <= 1 for text in page_texts)
    assert all("Taxable" in text and "Quantity" in text for text in page_texts if "Line " in text)
    text = "\n".join(page_texts)
    assert all(value in text for value in ("Café Central", "Zoë", "字", "Žółć", "Αθήνα", "Київ"))
    assert "example.invalid" in text and "Invoice number:" not in text
    for index in range(100):
        assert text.count(f"Line {index} ") == 1
    assert text.count("字") == 100 * 445
    assert not IssuedPDF.objects.exists() and InvoiceSettings.objects.get().next_number == 1
    assert client.get(url + "pdf/").json()["code"] == "invoice_state_conflict"
    assert client.get(url + "pdf/original/").json()["code"] == "invoice_state_conflict"
    issued = issue(client, url)
    stored = bytes(IssuedPDF.objects.get().content)
    assert MAX_PDF_BYTES > len(stored) > 0
    assert all("DRAFT" not in page.extract_text() for page in pdf_pages(stored))
    assert_private(client.delete(contact_url + contact["id"] + "/"), 204)
    assert_private(client.delete(graphic_url), 204)
    send_json(client, settings_url, {"letterhead": {"business_name": "Updated"}}, 200, "patch")
    monkeypatch.setattr(documents, "render", lambda *_: pytest.fail("Stored PDF must be reused."))
    assert client.get(url).json() == issued
    assert client.get(url + "pdf/").content == stored
    assert client.get(url + "pdf/draft/?revision=1").json()["code"] == "invoice_state_conflict"
    send_json(client, url + "void/", {}, 200)
    derivative = client.get(url + "pdf/")
    assert_private(derivative, 200)
    assert derivative.content != stored and len(derivative.content) < MAX_PDF_BYTES
    marked = pdf_pages(derivative.content)
    assert len(marked) == len(pages)
    for page in marked:
        assert_watermark(page, "VOID")
    assert PdfReader(BytesIO(derivative.content)).metadata.title == "Invoice 000001 — Void"
    assert all(tuple(left.mediabox) == tuple(right.mediabox) for left, right in zip(marked, pages))
    original = client.get(url + "pdf/original/")
    assert original.content == stored and original["Content-Disposition"].endswith('invoice-1-original.pdf"')
    assert bytes(IssuedPDF.objects.get().content) == stored


@pytest.mark.parametrize(("number", "display"), [(1, "000001"), (1234567, "1234567"), (MAX_NUMBER, str(MAX_NUMBER))])
def test_official_pdf_presentation_keeps_numeric_api_and_download_headers(scope, number, display):
    org, client = scope
    send_json(client, root(org) + "settings/", {"starting_number": number}, 200, "patch")
    url, _ = create(client, org, {
        **BASIC,
        "lines": [
            {"description": "Service", "quantity": "1.000", "unit_price": "1200"},
            {"description": "Travel", "quantity": "2.250", "unit_price": "1"},
        ],
        "discount": {"mode": "percentage", "value": "12.5000"},
        "tax": {"mode": "percentage", "value": "7.2501"},
    })
    detail = issue(client, url)
    assert detail["number"] == number
    assert detail["lines"][1]["quantity"] == "2.250"
    assert detail["discount"]["value"] == "12.5000"
    response = client.get(url + "pdf/?download=1")
    assert_private(response, 200)
    assert response["Content-Disposition"] == f'attachment; filename="invoice-{number}.pdf"'
    pdf = PdfReader(BytesIO(response.content))
    assert pdf.metadata.title == f"Invoice {display}"
    text = pdf.pages[0].extract_text()
    assert f"Invoice number: {display}" in text
    assert all(item in text for item in ("$1,200.00", "$2.25", "12.50%", "7.2501%", "2.25"))
    assert all(item not in text for item in ("DRAFT", "VOID", "1.000", "2.250", "12.5000%"))


def test_pre_enhancement_pdf_retains_original_presentation_and_bytes(scope, delivery, monkeypatch):
    org, client = scope
    legacy = BytesIO()
    canvas = Canvas(legacy)
    canvas.setTitle("Invoice")
    canvas.drawString(50, 700, "Invoice number: 1")
    canvas.drawString(50, 680, "Discount allocated to taxable lines")
    canvas.save()
    original = legacy.getvalue()

    url, _ = create(client, org, {
        **BASIC, "letterhead": {**LETTERHEAD, "business_name": "Café\nCentral"},
    })
    with monkeypatch.context() as patch:
        patch.setattr(documents, "render", lambda *_: original)
        issue(client, url)
    send_json(client, root(org) + "settings/", {"letterhead": {"business_name": "New company"}}, 200, "patch")
    assert client.get(url + "pdf/").content == original
    send_json(client, url + "email/", {"operation_id": str(uuid4()), "recipient": "legacy@example.com"}, 201)
    message = mail.outbox[0]
    assert message.subject == "Invoice 000001 — Café Central"
    assert message.body.endswith("\n\nCafé Central")
    assert message.attachments == [("invoice-000001.pdf", original, "application/pdf")]
    send_json(client, url + "void/", {}, 200)
    void_pdf = PdfReader(BytesIO(client.get(url + "pdf/").content))
    assert void_pdf.pdf_header == "%PDF-1.4"
    assert "Invoice number: 1" in void_pdf.pages[0].extract_text()
    assert "Discount allocated to taxable lines" in void_pdf.pages[0].extract_text()
    assert_watermark(void_pdf.pages[0], "VOID")
    assert client.get(url + "pdf/original/").content == original
    assert bytes(IssuedPDF.objects.get().content) == original


@pytest.mark.parametrize(("fmt", "size", "expected"), [("PNG", (2001, 1), 400), ("GIF", (5, 5), 400), ("JPEG", (20, 20), 200)])
def test_graphic_validation_and_draft_actions(scope, fmt, size, expected):
    org, client = scope
    url, _ = create(client, org, {})
    assert send_json(client, url, {"revision": 1, "graphic_action": "use_current"}, 400, "patch")["errors"]
    output = BytesIO()
    Image.new("RGB", size).save(output, fmt)
    graphic = SimpleUploadedFile("image.file", output.getvalue())
    response = client.post(root(org) + "settings/graphic/", {"graphic": graphic}, format="multipart")
    assert_private(response, expected)
    if expected == 200:
        updated = send_json(client, url, {"revision": 1, "graphic_action": "use_current"}, 200, "patch")
        assert updated["has_graphic"]
        assert not send_json(client, url, {"revision": 2, "graphic_action": "remove"}, 200, "patch")["has_graphic"]


def test_email_replay_failure_retry_unknown_and_void(scope, delivery, monkeypatch):
    org, client = scope
    url, draft = create(client, org)
    email_url = url + "email/"
    payload = {"operation_id": str(uuid4()), "recipient": "alternate@example.com"}
    assert send_json(client, email_url, payload, 409)["code"] == "invoice_state_conflict"
    issue(client, url)
    assert send_json(client, email_url, {**payload, "recipient": "wrong"}, 400)["code"] == "invalid_request"
    assert send_json(client, email_url, {**payload, "operation_id": 123}, 400)["code"] == "invalid_request"
    assert not EmailAttempt.objects.exists()
    stored = client.get(url + "pdf/").content
    with monkeypatch.context() as patch:
        patch.setattr(email_delivery.MemoryBackend, "send_messages", lambda *_: 0)
        failed = send_json(client, email_url, payload, 201)
        assert failed["status"] == "failed"
        assert send_json(client, email_url, payload, 200) == failed
    second = {**payload, "operation_id": str(uuid4())}
    sent = send_json(client, email_url, second, 201)
    assert sent["status"] == "submitted"
    assert send_json(client, email_url, second, 200) == sent
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == [payload["recipient"]]
    assert message.subject == "Invoice 000001 — Café Central"
    assert message.body == "Thank you for your business. Please find Invoice 000001 attached.\n\nCafé Central"
    assert message.attachments == [("invoice-000001.pdf", stored, "application/pdf")]
    mime_pdf = list(message.message().iter_attachments())[0]
    assert mime_pdf.get_filename() == "invoice-000001.pdf"
    assert mime_pdf.get_payload(decode=True) == stored
    assert send_json(client, email_url, {**second, "recipient": "conflict@example.com"}, 409)["code"] == "operation_id_conflict"
    other_url, _ = create(client, org)
    assert send_json(client, other_url + "email/", second, 409)["code"] == "operation_id_conflict"
    other_operator = add_operator(org, "other-invoice-sender", "staff")
    assert send_json(other_operator, email_url, second, 409)["code"] == "operation_id_conflict"

    def lost_connection(*args, **kwargs):
        raise OSError("PRIVATE transport detail")

    third = {**payload, "operation_id": str(uuid4())}
    with monkeypatch.context() as patch:
        patch.setattr(email_delivery.MemoryBackend, "send_messages", lost_connection)
        assert send_json(client, email_url, third, 201)["status"] == "unknown"
    resend = {**payload, "operation_id": str(uuid4())}
    assert send_json(client, email_url, resend, 201)["status"] == "submitted"
    assert len(mail.outbox) == 2
    send_json(client, url + "void/", {}, 200)
    assert send_json(client, email_url, second, 200) == sent
    assert send_json(client, email_url, {**payload, "operation_id": str(uuid4())}, 409)["code"] == "invoice_state_conflict"
    events = OrganizationAuditEvent.objects.filter(action__startswith="invoicing.email.", target_identifier=draft["id"])
    assert events.count() == 8 and events.values("operation_id").distinct().count() == 8
    assert set(events.values_list("action", flat=True)) == {"invoicing.email.requested", "invoicing.email.resolved"}
    assert "example.com" not in str(list(events.values_list("after_state", flat=True)))


def test_non_delivery_and_lost_outcome(scope, settings, monkeypatch, caplog):
    org, client = scope
    url, _ = create(client, org)
    issue(client, url)
    payload = {"operation_id": str(uuid4()), "recipient": "private-transport@example.com"}
    settings.MAILERS = {"default": {"BACKEND": "accounts.mail.ReadableConsoleEmailBackend"}}
    assert send_json(client, url + "email/", payload, 503)["code"] == "invoice_email_unavailable"
    assert not EmailAttempt.objects.exists()
    settings.MAILERS = {"default": {"BACKEND": LOC_MEM}}

    def fail(*args, **kwargs):
        raise IntegrityError("private-transport@example.com")

    original_audit = services.append_audit_event

    def fail_outcome_audit(**kwargs):
        if kwargs["action"] == "invoicing.email.resolved":
            fail()
        return original_audit(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(email_delivery.services, "append_audit_event", fail_outcome_audit)
        assert send_json(client, url + "email/", payload, 500)["code"] == "invoicing_unavailable"
    assert len(mail.outbox) == 1
    assert EmailAttempt.objects.get().status == "pending"
    assert send_json(client, url + "email/", payload, 200)["status"] == "pending"
    assert send_json(client, url + "void/", {}, 409)["code"] == "invoice_email_in_progress"
    assert send_json(client, url + "email/", {**payload, "operation_id": str(uuid4())}, 409)["code"] == "invoice_email_in_progress"
    EmailAttempt.objects.update(requested_at=timezone.now() - timedelta(days=1))
    assert client.get(url).json()["last_email_attempt"]["status"] == "unknown"
    assert send_json(client, url + "email/", payload, 200)["status"] == "unknown"
    send_json(client, url + "void/", {}, 200)
    assert EmailAttempt.objects.get().status == "unknown"
    assert "private-transport@example.com" not in caplog.text


@pytest.mark.django_db(transaction=True)
def test_concurrent_numbering_and_lifecycle_contention(scope):
    org, owner = scope
    manager = add_operator(org, "invoice-concurrent-manager", "manager")
    url, _ = create(owner, org)
    second, _ = create(owner, org)
    first, other = run_in_parallel(lambda: issue(owner, url), lambda: issue(manager, second))
    assert {first["number"], other["number"]} == {1, 2}
    url, _ = create(owner, org)

    def editing():
        return owner.patch(url, {"revision": 1, "notes": "Edited"}, format="json").status_code

    def issuing():
        return manager.post(url + "issue/", {"revision": 1}, format="json").status_code

    assert sorted(run_in_parallel(editing, issuing)) == [200, 409]
    url, _ = create(owner, org)
    deleted, issued = run_in_parallel(
        lambda: owner.delete(url + "?revision=1").status_code, issuing,
    )
    assert (deleted, issued) in {(204, 404), (409, 200)}
    url, _ = create(owner, org)
    once, replayed = run_in_parallel(lambda: issue(owner, url), lambda: issue(manager, url))
    assert once["number"] == replayed["number"]
    assert IssuedPDF.objects.filter(invoice_id=once["id"]).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_email_reservation_blocks_send_and_void(scope, delivery, monkeypatch):
    org, owner = scope
    staff = add_operator(org, "invoice-concurrent-staff", "staff")
    url, _ = create(owner, org)
    issue(owner, url)
    reserved = Event()
    checked = Event()
    transport = email_delivery.MemoryBackend.send_messages

    def hold(self, messages):
        assert not transaction.get_connection().in_atomic_block
        reserved.set()
        assert checked.wait(timeout=8)
        return transport(self, messages)

    monkeypatch.setattr(email_delivery.MemoryBackend, "send_messages", hold)
    payload = {"operation_id": str(uuid4()), "recipient": "transport@example.com"}

    def compete():
        assert reserved.wait(timeout=8)
        try:
            assert send_json(staff, url + "email/", payload, 200)["status"] == "pending"
            new = send_json(staff, url + "email/", {**payload, "operation_id": str(uuid4())}, 409)
            assert new["code"] == "invoice_email_in_progress"
            assert send_json(owner, url + "void/", {}, 409)["code"] == "invoice_email_in_progress"
        finally:
            checked.set()

    run_in_parallel(lambda: send_json(staff, url + "email/", payload, 201), compete)
    assert len(mail.outbox) == 1
    assert EmailAttempt.objects.get().status == "submitted"


@pytest.mark.django_db(transaction=True)
def test_email_outcome_and_void_serialize_in_operator_lock_order(scope, delivery, monkeypatch):
    org, owner = scope
    staff = add_operator(org, "invoice-outcome-staff", "staff")
    url, draft = create(owner, org)
    issue(owner, url)
    payload = {"operation_id": str(uuid4()), "recipient": "transport@example.com"}
    handoff_accepted = Event()
    void_scope_locked = Event()
    sender_pid = None
    send_messages = email_delivery.MemoryBackend.send_messages
    authorize_write = services.authorize_write

    def finish_handoff(self, messages):
        accepted = send_messages(self, messages)
        handoff_accepted.set()
        assert void_scope_locked.wait(timeout=5)
        return accepted

    def wait_for_competing_outcome(request, organization_id, permission):
        context = authorize_write(request, organization_id, permission)
        if permission == INVOICES_VOID:
            void_scope_locked.set()
            # Hold the scope locks until PostgreSQL reports that email completion
            # is waiting. An invoice-first outcome then forms a deadlock here.
            deadline = monotonic() + 5
            with connection.cursor() as cursor:
                while monotonic() < deadline:
                    cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [sender_pid])
                    if cursor.fetchone()[0]:
                        return context
                    sleep(0.01)
            pytest.fail("Email completion did not wait for the competing transaction")
        return context

    def send():
        nonlocal sender_pid
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            sender_pid, = cursor.fetchone()
        return send_json(staff, url + "email/", payload, 201)

    def void_during_completion():
        assert handoff_accepted.wait(timeout=5)
        return send_json(owner, url + "void/", {}, 409)

    with monkeypatch.context() as patch:
        patch.setattr(email_delivery.MemoryBackend, "send_messages", finish_handoff)
        patch.setattr(services, "authorize_write", wait_for_competing_outcome)
        submitted, blocked = run_in_parallel(send, void_during_completion)

    assert submitted["status"] == "submitted"
    assert blocked["code"] == "invoice_email_in_progress"
    assert len(mail.outbox) == 1
    resolution = OrganizationAuditEvent.objects.get(
        action="invoicing.email.resolved", target_identifier=draft["id"],
    )
    assert resolution.after_state == {"attempt_id": payload["operation_id"], "status": "submitted"}
    assert EmailAttempt.objects.get().resolved_at is not None
    send_json(owner, url + "void/", {}, 200)
    assert send_json(staff, url + "email/", payload, 200) == submitted
    assert len(mail.outbox) == 1


@pytest.mark.django_db(transaction=True)
def test_email_outcome_is_recorded_when_sender_loses_access_during_handoff(scope, delivery, monkeypatch):
    org, owner = scope
    sender = verified_user("invoice-revoked-during-handoff")
    sender_membership = membership(org, sender, "staff")
    staff = authenticated_client(sender)
    url, draft = create(owner, org)
    issue(owner, url)
    send_messages = email_delivery.MemoryBackend.send_messages

    def revoke_during_handoff(self, messages):
        accepted = send_messages(self, messages)
        OrganizationMembership.objects.filter(pk=sender_membership.pk).update(status="revoked")
        return accepted

    monkeypatch.setattr(email_delivery.MemoryBackend, "send_messages", revoke_during_handoff)
    payload = {"operation_id": str(uuid4()), "recipient": "transport@example.com"}
    assert send_json(staff, url + "email/", payload, 201)["status"] == "submitted"
    assert send_json(staff, url + "email/", payload, 403)["code"] == "operator_not_authorized"
    assert EmailAttempt.objects.get().status == "submitted"
    assert OrganizationAuditEvent.objects.get(
        action="invoicing.email.resolved", target_identifier=draft["id"],
    ).actor_id == sender.pk
    assert len(mail.outbox) == 1


def test_json_and_db_constraints(scope):
    org, client = scope
    assert_private(client.post(root(org), '{"notes":"one","notes":"two"}', content_type="application/json"), 400)
    assert_private(client.post(root(org), '[]', content_type="application/json"), 400)
    assert_private(client.post(root(org), b"", content_type="application/json"), 400)
    assert_private(client.post(root(org), '{"notes":"\\u0000"}', content_type="application/json"), 400)
    url, draft = create(client, org)
    issue(client, url)
    for changes in ({"number": 0}, {"status": "draft"}, {"tax_mode": "other"}, {"total_due": "-1"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Invoice.objects.filter(pk=draft["id"]).update(**changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        IssuedPDF.objects.filter(invoice_id=draft["id"]).update(content=b"x" * (MAX_PDF_BYTES + 1))


def test_void_overlay_preserves_rotated_page_boxes(scope):
    org, client = scope
    url, _ = create(client, org)
    issue(client, url)
    writer = PdfWriter(clone_from=BytesIO(client.get(url + "pdf/").content))
    page = writer.pages[0]
    page.rotate(90)
    page.cropbox.lower_left = (12, 15)
    page.cropbox.upper_right = (600, 780)
    buffer = BytesIO()
    writer.write(buffer)
    marked = pdf_pages(documents.mark_void(buffer.getvalue()))[0]
    assert marked.rotation == 90
    assert tuple(marked.mediabox) == tuple(page.mediabox)
    assert tuple(marked.cropbox) == tuple(page.cropbox)
    assert "VOID" in marked.extract_text()
