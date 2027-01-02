import pytest
from rest_framework.test import APIClient

from catalog.models import Product, ProductCommerceConfiguration
from organizations.models import Organization
from organizations import authorization
from organizations.permissions import INVOICES_EDIT, INVOICES_VIEW
from tests.test_contacts_api import assert_private
from tests.test_invoicing_api import BASIC, add_operator, create, issue, root, send_json
from tests.test_operator_reauthentication import authenticated_client
from tests.test_product_commerce_capability import operator


pytestmark = pytest.mark.django_db


@pytest.fixture
def scope():
    org, request = operator("invoice-catalog-owner")
    return org, authenticated_client(request.user)


def item(org, kind, *, name=None, active=True, price="10.00", stock=0, sku=None):
    return Product.objects.create(
        organization=org, product_type=kind, name=name or kind.title(), sku=sku or kind.upper(),
        price=price, stock_quantity=stock, is_active=active,
    )


def lookup(client, org, query="", status=200):
    return send_json(client, root(org) + "catalog/search/", {"query": query}, status)


def test_catalog_lookup_grants_visibility_and_scope(scope, monkeypatch):
    org, owner = scope
    staff = add_operator(org, "catalog-invoice-staff", "staff")
    assert lookup(staff, org) == {"results": [], "page": 1, "has_more": False}
    foreign = Organization.objects.create(name="Foreign catalog")
    item(foreign, "digital", name="Foreign")
    item(org, "digital")
    item(org, "physical")
    item(org, "service")
    item(org, "digital", name="Archived", sku="ARCHIVED", active=False)
    expected = [
        {"name": kind.title(), "product_type": kind, "price": "10.00", "sku": kind.upper()}
        for kind in ("digital", "physical", "service")
    ]
    assert lookup(staff, org)["results"] == expected
    config = ProductCommerceConfiguration.objects.create(organization=org, is_enabled=True, is_publicly_shown=False)
    assert lookup(staff, org, " igIT ")["results"] == expected[:1]
    assert lookup(staff, org, "YSIC")["results"] == expected[1:2]
    config.is_enabled = False
    config.save()
    assert lookup(staff, org)["results"] == expected
    assert lookup(staff, org, "foreign")["results"] == []
    assert lookup(staff, org, "archived")["results"] == []
    assert lookup(staff, foreign, status=403)["code"] == "operator_not_authorized"
    assert lookup(APIClient(), org, status=401)["code"] == "not_authenticated"
    address = root(org) + "catalog/search/"
    assert send_json(staff, address, {"query": "name", "product_id": str(org.pk)}, 400)["code"] == "invalid_request"
    assert_private(staff.get(address), 405)

    original_permissions = authorization.permissions_for_role
    monkeypatch.setattr(authorization, "permissions_for_role", lambda role: original_permissions(role) - {INVOICES_EDIT})
    assert INVOICES_VIEW in original_permissions("owner")
    assert lookup(owner, org, status=403)["code"] == "operator_not_authorized"


def test_catalog_lines_keep_copied_values_and_issued_pdf(scope):
    org, client = scope
    physical = item(org, "physical", stock=4, price="20.00")
    digital = item(org, "digital", price="10.50")
    service = item(org, "service", price="14.00")
    products = {row["product_type"]: row for row in lookup(client, org)["results"]}
    lines = [
        {"description": products["physical"]["name"], "quantity": "2", "unit_price": products["physical"]["price"],
         "taxable": True, "discount": {"mode": "fixed", "value": "5.00"}},
        {"description": "Edited " + products["digital"]["name"], "quantity": "1", "unit_price": "10.00", "taxable": False},
        {"description": products["service"]["name"], "quantity": "1", "unit_price": products["service"]["price"],
         "taxable": True},
        {"description": "Manual line", "quantity": "1", "unit_price": "1.00", "taxable": False},
    ]
    url, saved = create(client, org, {
        **BASIC, "lines": lines, "tax": {"mode": "percentage", "value": "10.00"},
    })
    assert saved["line_discount_total"] == "5.00"
    assert saved["taxable_net_subtotal"] == "49.00"
    assert saved["tax"]["amount"] == "4.90"
    assert saved["total_due"] == "64.90"
    physical.name = "Changed name"
    physical.price = "99.99"
    physical.save()
    digital.is_active = False
    digital.save()
    assert client.get(url).json()["lines"] == saved["lines"]
    issued = issue(client, url)
    assert issued["lines"] == saved["lines"]
    original_pdf = client.get(url + "pdf/original/")
    assert_private(original_pdf, 200)
    service.delete()
    assert client.get(url).json()["lines"] == issued["lines"]
    assert client.get(url + "pdf/original/").content == original_pdf.content
    physical.refresh_from_db()
    digital.refresh_from_db()
    assert (physical.stock_quantity, digital.stock_quantity) == (4, 0)
