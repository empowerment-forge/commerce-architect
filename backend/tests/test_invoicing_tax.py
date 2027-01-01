import re
from decimal import Decimal
from unicodedata import normalize
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction

from contacts.services import PAGE_SIZE
from invoicing.models import InvoiceSettings, TaxRateProfile
from organizations.models import OrganizationAuditEvent
from tests.test_contacts_api import assert_private
from tests.test_invoicing_api import (
    BASIC, add_operator, assert_watermark, create, issue, pdf_pages, root, send_json,
)
from tests.test_operator_reauthentication import authenticated_client
from tests.test_product_commerce_capability import operator, run_in_parallel


pytestmark = pytest.mark.django_db


@pytest.fixture
def scope():
    org, request = operator("invoice-tax-owner")
    return org, authenticated_client(request.user)


def line(amount, taxable, description="Item"):
    return {"description": description, "quantity": "1", "unit_price": amount, "taxable": taxable}


def profile(client, org, name="Market rate", rate="7.00", **details):
    return send_json(client, root(org) + "tax-rates/", {"name": name, "rate": rate, **details}, 201)


def test_profile_lifecycle_and_isolated_defaults(scope):
    org, owner = scope
    staff = add_operator(org, "rate-staff", "staff")
    administrator = add_operator(org, "rate-administrator", "administrator")
    manager = add_operator(org, "rate-manager", "manager")
    foreign, request = operator("other-tax-owner")
    foreign_owner = authenticated_client(request.user)
    collection = root(org) + "tax-rates/"
    settings = root(org) + "settings/"
    note = "Free text such as customer@example.test stays out of audit state."
    rate = profile(administrator, org, name="Market Rate", country="US", region="IN", locality="Town", note=note)
    foreign_rate = profile(foreign_owner, foreign, name="market rate")
    path = collection + rate["id"] + "/"
    assert rate["rate"] == "7.00"
    for editor in (staff, manager):
        assert_private(editor.get(collection), 200)
        assert_private(editor.get(collection + "?scope=all"), 403)
        assert_private(editor.patch(settings, {"default_line_taxable": True}, format="json"), 403)
        send_json(editor, collection, {"name": "Denied", "rate": "3"}, 403)
        send_json(editor, path, {"rate": "6"}, 403, "patch")
        send_json(editor, path + "archive/", {}, 403)
    send_json(owner, collection, {"name": " market rate ", "rate": "8"}, 400)
    with pytest.raises(IntegrityError), transaction.atomic():
        TaxRateProfile.objects.create(organization=org, name="MARKET RATE", rate=Decimal("6"))
    send_json(owner, collection + foreign_rate["id"] + "/", {"rate": "8"}, 404, "patch")
    send_json(owner, collection + str(uuid4()) + "/archive/", {}, 404)
    send_json(owner, settings, {"default_tax_profile_id": foreign_rate["id"]}, 400, "patch")
    send_json(owner, settings, {"default_line_taxable": "true"}, 400, "patch")
    send_json(owner, root(org), {"tax_profile_id": foreign_rate["id"]}, 400)
    send_json(owner, root(org), {"tax_profile_id": rate["id"], "tax": {"mode": "percentage", "value": "7"}}, 400)
    send_json(owner, root(org), {"lines": [{"description": "Bad", "quantity": "1", "unit_price": "1", "taxable": 1}]}, 400)
    assert send_json(owner, settings, {"default_tax_profile_id": rate["id"], "default_line_taxable": True}, 200, "patch")[
        "default_line_taxable"
    ]
    assert staff.get(collection).json()["default_line_taxable"] is True
    url, draft = create(staff, org)
    assert draft["lines"][0]["taxable"] is True
    assert draft["tax_profile_id"] == rate["id"]
    assert draft["tax_profile"] == {
        "name": "Market Rate", "rate": "7.00", "country": "US", "region": "IN", "locality": "Town",
    }
    assert "note" not in draft["tax_profile"]
    send_json(administrator, path, {"name": "Renamed rate", "rate": "8.25"}, 200, "patch")
    assert staff.get(url).json() == draft
    refreshed = send_json(staff, url, {"revision": 1, "tax_profile_id": rate["id"]}, 200, "patch")
    assert refreshed["tax_profile"]["name"] == "Renamed rate"
    assert refreshed["tax"] == {"mode": "percentage", "value": "8.2500", "amount": "0.83"}
    send_json(staff, url, {"revision": 1, "tax_profile_id": None}, 409, "patch")
    assert send_json(administrator, path + "archive/", {}, 200)["archived"]
    send_json(administrator, path + "archive/", {}, 200)
    send_json(administrator, path, {"rate": "6"}, 409, "patch")
    assert owner.get(settings).json()["default_tax_profile_id"] is None
    assert staff.get(collection).json()["results"] == []
    assert owner.get(collection + "?scope=all").json()["results"][0]["archived"]
    assert staff.get(url).json() == refreshed
    send_json(staff, url, {"revision": 2, "tax_profile_id": rate["id"]}, 400, "patch")
    send_json(owner, settings, {"default_tax_profile_id": rate["id"]}, 400, "patch")
    cloned = send_json(staff, url + "duplicate/", {}, 201)
    assert cloned["tax_profile"] == refreshed["tax_profile"]
    custom = send_json(staff, url, {"revision": 2, "tax_profile_id": None}, 200, "patch")
    assert custom["tax_profile"] is None and custom["tax"] == refreshed["tax"]
    replacement = profile(owner, org, name="renamed RATE", rate="100.00")
    override = send_json(staff, url, {"revision": 3, "tax_profile_id": replacement["id"]}, 200, "patch")
    override = send_json(staff, url, {"revision": override["revision"], "tax": {"mode": "fixed", "value": "2.50"}}, 200, "patch")
    assert override["tax_profile_id"] is None
    assert override["tax"] == {"mode": "fixed", "value": "2.50", "amount": "2.50"}
    events = OrganizationAuditEvent.objects.filter(target_identifier=rate["id"]).order_by("created_at")
    assert [event.action for event in events] == [
        "invoicing.tax_profile.created", "invoicing.tax_profile.updated", "invoicing.tax_profile.archived",
    ]
    assert all(event.before_state == event.after_state == {} and event.reason == "" for event in events)


@pytest.mark.parametrize("invalid", ["7.001", "100.01", "-0.01", 7, "1e1"])
def test_rate_precision_and_bounds(scope, invalid):
    org, client = scope
    send_json(client, root(org) + "tax-rates/", {"name": "Invalid", "rate": invalid}, 400)


def test_tax_rate_listing_is_bounded_and_private(scope):
    org, client = scope
    path = root(org) + "tax-rates/"
    TaxRateProfile.objects.bulk_create([TaxRateProfile(organization=org, name=f"Rate {i:02}", rate=0) for i in range(PAGE_SIZE + 1)])
    first = client.get(path)
    assert_private(first, 200)
    assert first.json()["has_more"]
    second = client.get(path + "?page=2")
    assert_private(second, 200)
    assert first.json()["results"][-1]["name"] < second.json()["results"][0]["name"]
    for query in ("?page=0", "?page=9999999999", "?scope=unknown", "?page=1&page=2"):
        assert_private(client.get(path + query), 400)


def test_example_pdf_history_and_second_rate(scope):
    org, client = scope
    first = profile(client, org, "First destination", region="Test region")
    second = profile(client, org, "Second destination", "4.00")
    items = [line("25", True, "Goods A"), line("25", True, "Goods B"), line("900", False, "Labor")]
    url, draft = create(client, org, {
        **BASIC,
        "bill_to": {"name": "Zoë Smith", "company_name": "Example buyer", "address": BASIC["letterhead"]["address"]},
        "reference_number": "PO-332", "terms": {"kind": "net_days", "days": 30},
        "notes": "Thank you for your business.", "payment_instructions": "Pay by bank transfer.",
        "tax_profile_id": first["id"], "lines": items,
    })
    assert (draft["taxable_subtotal"], draft["nontaxable_subtotal"], draft["tax"]["amount"], draft["total_due"]) == (
        "50.00", "900.00", "3.50", "953.50",
    )
    draft_pdf = client.get(url + "pdf/draft/?revision=1")
    assert_private(draft_pdf, 200)
    draft_pages = pdf_pages(draft_pdf.content)
    assert len(draft_pages) == 1
    assert_watermark(draft_pages[0], "DRAFT")
    official = issue(client, url)
    assert (official["number"], official["tax"]["value"]) == (1, "7.0000")
    stored = client.get(url + "pdf/").content
    pages = pdf_pages(stored)
    assert len(pages) == 1
    text = normalize("NFKC", pages[0].extract_text())
    for label in ("Taxable", "Taxable subtotal", "Discounted taxable subtotal", "First destination", "7.00%", "$953.50"):
        assert label in text
    assert re.search(r"Description\s+Taxable\s+Quantity", text)
    assert len(re.findall(r"(?<![\w-])Taxable(?! subtotal)", text)) == 1
    assert text.count("✓") == 2
    assert text.count("–") == 1
    assert "Thank you for your business." in text and "Pay by bank transfer." in text
    duplicate = send_json(client, url + "duplicate/", {}, 201)
    new_url = root(org) + duplicate["id"] + "/"
    assert duplicate["tax_profile"] == official["tax_profile"]
    discount = send_json(client, new_url, {"revision": 1, "discount": {"mode": "percentage", "value": "10.00"}}, 200, "patch")
    assert tuple(discount[key] for key in ("discounted_subtotal", "taxable_discount", "discounted_taxable_subtotal")) == (
        "855.00", "5.00", "45.00",
    )
    assert (discount["tax"]["amount"], discount["total_due"]) == ("3.15", "858.15")
    _, other = create(client, org, {**BASIC, "tax_profile_id": second["id"], "lines": items})
    assert other["tax"]["amount"] == "2.00"
    assert client.get(url).json() == official
    send_json(client, url, {"revision": 1, "tax_profile_id": second["id"]}, 409, "patch")
    assert client.get(url + "pdf/").content == stored
    send_json(client, url + "void/", {}, 200)
    assert_watermark(pdf_pages(client.get(url + "pdf/").content)[0], "VOID")
    assert client.get(url + "pdf/original/").content == stored


@pytest.mark.parametrize(("items", "discount", "tax", "expected"), [
    ([line("5", True)], "0", "100", ("0.00", "5.00", "10.00")),
    ([line("5", False)], "0", "100", ("0.00", "0.00", "5.00")),
    ([line("0", True), line("0", False)], "0", "7", ("0.00", "0.00", "0.00")),
    ([line("1", True), line("1", False)], "0.01", "50", ("0.01", "0.50", "2.49")),
    ([line("1", True), line("2", False)], "0.01", "0", ("0.00", "0.00", "2.99")),
    ([line("1", True), line("1", False)], "2", "100", ("1.00", "0.00", "0.00")),
    ([line("999999999999.97", True), line("0.01", False)], "500000000000.00", "0",
     ("499999999999.99", "0.00", "499999999999.98")),
])
def test_discount_cent_allocation(scope, items, discount, tax, expected):
    org, client = scope
    _, saved = create(client, org, {
        "lines": items, "discount": {"mode": "fixed", "value": discount}, "tax": {"mode": "percentage", "value": tax},
    })
    assert (saved["taxable_discount"], saved["tax"]["amount"], saved["total_due"]) == expected
    taxable_discount = Decimal(saved["taxable_discount"])
    nontaxable_discount = Decimal(saved["discount"]["amount"]) - taxable_discount
    assert 0 <= taxable_discount <= Decimal(saved["taxable_subtotal"])
    assert 0 <= nontaxable_discount <= Decimal(saved["nontaxable_subtotal"])


def test_reclassification_custom_rates_and_server_owned_fields(scope):
    org, client = scope
    url, _ = create(client, org, {"lines": [line("8", False)]})
    changed = send_json(client, url, {"revision": 1, "lines": [line("8", True)],
                                       "tax": {"mode": "percentage", "value": "12.50"}}, 200, "patch")
    assert changed["tax"]["amount"] == "1.00"
    changed = send_json(client, url, {"revision": 2, "lines": [line("8", False)]}, 200, "patch")
    assert changed["tax"]["amount"] == "0.00"
    for supplied in ("taxable_subtotal", "taxable_discount", "tax_profile", "taxability_review_required"):
        send_json(client, url, {"revision": 3, supplied: "0.00"}, 400, "patch")
    assert client.get(url).json() == changed
    send_json(client, root(org), {"lines": [line("999999999999.99", True)],
                                  "tax": {"mode": "percentage", "value": "100"}}, 400)


@pytest.mark.django_db(transaction=True)
def test_concurrent_archive_and_default_write_never_leaves_archived_default(scope):
    org, owner = scope
    administrator = add_operator(org, "tax-racing-admin", "administrator")
    rate = profile(owner, org)
    settings = root(org) + "settings/"
    path = root(org) + "tax-rates/" + rate["id"] + "/archive/"

    def set_default():
        response = owner.patch(settings, {"default_tax_profile_id": rate["id"]}, format="json")
        assert response.status_code in (200, 400)
        assert_private(response, response.status_code)

    run_in_parallel(set_default, lambda: send_json(administrator, path, {}, 200))
    assert not InvoiceSettings.objects.filter(organization=org, default_tax_profile__archived=True).exists()
    assert TaxRateProfile.objects.get(pk=rate["id"]).archived


@pytest.mark.django_db(transaction=True)
def test_concurrent_profile_creates_honor_case_insensitive_uniqueness(scope):
    org, owner = scope
    administrator = add_operator(org, "tax-duplicate-admin", "administrator")
    path = root(org) + "tax-rates/"

    def create_rate(client, name):
        return client.post(path, {"name": name, "rate": "5.5"}, format="json").status_code

    results = run_in_parallel(lambda: create_rate(owner, "Rate"), lambda: create_rate(administrator, "rate"))
    assert sorted(results) == [201, 400]
    assert TaxRateProfile.objects.filter(organization=org).count() == 1
