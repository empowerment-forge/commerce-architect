import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from threading import Event
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connections
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from catalog import capabilities, operator_products, services
from catalog.models import CatalogOperationReceipt, Product, ProductCommerceConfiguration, ProductImage
from catalog.portability.codec import decode_package
from catalog.portability.exporter import build_export_package
from organizations.installation import associate_primary_organization
from organizations.models import OrganizationAuditEvent, OrganizationMembership
from tests.test_contacts_api import assert_private
from tests.test_operator_reauthentication import authenticated_client
from tests.test_organization_membership import membership, verified_user
from tests.test_product_commerce_capability import operator, run_in_parallel, transition_input


pytestmark = pytest.mark.django_db
PAYLOAD = {"name": "  Field Widget  ", "sku": "FIELD-001", "price": "0.00", "stock_quantity": 0}
ACCESS = "/api/operator/access-context/"
PUBLIC = "/api/products/"


def route(organization, suffix=""):
    return f"/api/operator/organizations/{organization.pk}/products/{suffix}"


def enabled_operator(name, **kwargs):
    organization, actor = operator(name, **kwargs)
    ProductCommerceConfiguration.objects.get_or_create(organization=organization, defaults={"is_enabled": True})
    return organization, actor


@pytest.fixture
def catalog_scope():
    organization, actor = enabled_operator("product-entry-owner")
    return organization, authenticated_client(actor.user)


def submit(client, organization, /, **fields):
    return client.post(route(organization), json.dumps({**PAYLOAD, **fields}), content_type="application/json")


def search(client, organization, query="", **fields):
    return client.post(route(organization, "search/"), {"query": query, **fields}, format="json")


def test_catalog_workflow_and_audit(catalog_scope):
    organization, client = catalog_scope
    created = submit(client, organization)
    assert_private(created, 201)
    detail = created.json()
    identifier = detail["portable_id"]
    assert UUID(identifier).version == 4
    assert detail == {
        **PAYLOAD, "portable_id": identifier, "name": "Field Widget", "description": "",
        "is_active": True, "product_type": "physical", "created_at": detail["created_at"],
        "updated_at": detail["updated_at"],
    }
    assert detail["created_at"].endswith("Z")
    url = route(organization, f"{identifier}/")
    assert client.get(url).json() == detail

    summary = {key: value for key, value in detail.items() if key not in {"description", "created_at", "updated_at"}}
    for query in (" fIeLd wid ", "iELD-00", "   "):
        response = search(client, organization, query)
        assert_private(response, 200)
        assert response.json() == {"results": [summary], "page": 1, "has_more": False}

    changes = {
        "name": "Revised Widget", "sku": "REV_01", "description": " First line\nSecond line  ",
        "price": "99999999.99", "stock_quantity": 2_147_483_647, "is_active": False,
    }
    updated = client.patch(url, changes, format="json")
    assert_private(updated, 200)
    saved = updated.json()
    assert {key: saved[key] for key in changes} == changes
    assert saved["portable_id"] == identifier
    assert saved["created_at"] == detail["created_at"]
    assert saved["updated_at"] != detail["updated_at"]
    assert client.patch(url, changes, format="json").json() == saved
    assert client.get(route(organization)).json()["results"][0]["is_active"] is False
    assert search(client, organization, "rev_01").json()["results"][0]["is_active"] is False

    portable = decode_package(build_export_package(organization.pk))
    assert portable.catalog["products"] == [{
        **{field: value for field, value in changes.items() if field != "is_active"},
        "portable_id": identifier, "status": "inactive",
    }]
    assert client.patch(url, {"is_active": True}, format="json").json()["description"] == changes["description"]
    assert client.patch(url, {"stock_quantity": 0, "sku": changes["sku"]}, format="json").json()["stock_quantity"] == 0
    events = OrganizationAuditEvent.objects.filter(target_type="product").order_by("created_at")
    assert list(events.values_list("action", "before_state", "after_state")) == [
        ("product_commerce.product.created", {}, {"is_active": True}),
        ("product_commerce.product.updated", {"is_active": True}, {"is_active": False}),
        ("product_commerce.product.updated", {"is_active": False}, {"is_active": True}),
        ("product_commerce.product.updated", {}, {}),
    ]
    assert all(
        event.target_identifier == identifier and event.organization_id == organization.pk
        and event.reason == "" and event.actor_id == organization.memberships.get().user_id
        for event in events
    )
    assert not CatalogOperationReceipt.objects.exists()


@pytest.mark.parametrize("role", ["owner", "administrator", "manager", "staff"])
def test_roles_access_context_and_writes(role):
    organization, actor = enabled_operator(f"product-role-{role}", role=role)
    if role != "owner":
        membership(organization, verified_user("catalog-owner"), "owner")
    client = authenticated_client(actor.user)
    areas = client.get(ACCESS).json()["organizations"][0]["areas"]
    assert areas.index("products") == areas.index("invoicing") + 1
    assert_private(client.get(route(organization)), 200)
    assert_private(search(client, organization, "search term"), 200)
    item = Product.objects.create(
        organization=organization, product_type="physical", name="Role test", sku="ROLE", price="0", stock_quantity=0,
    )
    url = route(organization, f"{item.portable_id}/")
    assert_private(client.get(url), 200)
    expected = 403 if role == "staff" else 201
    assert_private(submit(client, organization), expected)
    assert_private(client.patch(url, {"is_active": False}, format="json"), 403 if role == "staff" else 200)


def test_scopes_service_rows_and_duplicate_skus(catalog_scope):
    organization, client = catalog_scope
    other, actor = enabled_operator("other-catalog")
    membership(other, organization.memberships.get().user, "manager")
    foreign = submit(authenticated_client(actor.user), other).json()
    assert_private(submit(client, organization), 201)
    service = Product.objects.create(
        organization=organization, product_type="service", name="Consulting", sku="SVC", price="20", stock_quantity=0,
        is_active=False,
    )
    service_url = route(organization, f"{service.portable_id}/")
    assert [row["product_type"] for row in client.get(route(organization)).json()["results"]] == ["service", "physical"]
    assert search(client, organization, "sVc").json()["results"][0]["is_active"] is False
    assert client.get(service_url).json()["product_type"] == "service"
    edited = client.patch(service_url, {"name": "Consulting updated"}, format="json")
    assert_private(edited, 200)
    assert edited.json()["name"] == "Consulting updated"

    for sku in ("SVC", "FIELD-001"):
        duplicate = submit(client, organization, sku=sku)
        assert_private(duplicate, 400)
        assert "sku" in duplicate.json()["errors"]

    assert search(client, organization, "widget").json()["results"][0]["portable_id"] != foreign["portable_id"]
    for method, params in [(client.get, {}), (client.patch, {"data": {"name": "Updated"}, "format": "json"})]:
        missing = method(route(organization, f"{uuid4()}/"), **params)
        other_scope = method(route(organization, foreign["portable_id"] + "/"), **params)
        assert_private(other_scope, 404)
        assert missing.json() == other_scope.json() == {"code": "product_not_found", "detail": "Product was not found."}

    Product.objects.create(
        organization=organization, product_type="physical", name="Local copy", sku="COPY", price="1.00",
        stock_quantity=0, portable_id=foreign["portable_id"],
    )
    assert client.get(route(organization, foreign["portable_id"] + "/")).json()["name"] == "Local copy"
    assert client.get(route(other, foreign["portable_id"] + "/")).json() == foreign


def test_stable_paging_and_search_contract(catalog_scope):
    organization, client = catalog_scope
    products = [
        Product(organization=organization, name="WIDGET" if index % 2 else "widget", sku=f"ITEM-{index}",
                product_type="physical", price=Decimal("1.00"), stock_quantity=0, portable_id=UUID(int=index, version=4))
        for index in range(51, 0, -1)
    ]
    Product.objects.bulk_create(products)
    first = client.get(route(organization)).json()
    assert first["has_more"] is True
    assert [row["portable_id"] for row in first["results"]] == [str(row.portable_id) for row in products[:0:-1]]
    second = search(client, organization, " widget ", page=2).json()
    assert second["has_more"] is False and second["page"] == 2
    assert second["results"][0]["portable_id"] == str(products[0].portable_id)
    assert client.get(route(organization) + "?page=2147483647").json() == {
        "results": [], "page": 2_147_483_647, "has_more": False,
    }
    for params in ("page=0", "page=2147483648", "page=1&page=2", "page=1.0", "other=1"):
        assert_private(client.get(route(organization) + "?" + params), 400)
    for body in ({}, {"query": None}, {"query": []}, {"query": " " * 256}, {"query": "", "page": True},
                 {"query": "", "page": "1"}, {"query": "", "page": 0}, {"query": "", "extra": 0}):
        assert_private(client.post(route(organization, "search/"), body, format="json"), 400)


@pytest.mark.parametrize("fields,key", [
    ({"name": " "}, "name"), ({"name": 50}, "name"), ({"name": "x" * 256}, "name"),
    ({"description": "é" * (512 * 1024 + 1)}, "description"), ({"description": None}, "description"),
    ({"description": "\ud800"}, "description"), ({"description": "\0"}, "description"),
    ({"sku": ""}, "sku"), ({"sku": "lowercase"}, "sku"), ({"sku": "-FIRST"}, "sku"), ({"sku": " ABC "}, "sku"),
    ({"price": "-1.00"}, "price"), ({"price": "1.001"}, "price"), ({"price": "100000000.00"}, "price"),
    ({"price": "01.00"}, "price"), ({"price": 1}, "price"),
    ({"stock_quantity": -1}, "stock_quantity"), ({"stock_quantity": 12.5}, "stock_quantity"),
    ({"stock_quantity": "1"}, "stock_quantity"), ({"stock_quantity": True}, "stock_quantity"),
    ({"stock_quantity": 2_147_483_648}, "stock_quantity"), ({"is_active": "true"}, "is_active"),
    ({"id": "REDACT_ME"}, "non_field_errors"), ({"portable_id": "REDACT_ME"}, "non_field_errors"),
    ({"organization": "REDACT_ME"}, "non_field_errors"), ({"product_type": "REDACT_ME"}, "product_type"),
    ({"images": []}, "non_field_errors"), ({"created_at": "REDACT_ME"}, "non_field_errors"),
])
def test_product_validation(catalog_scope, fields, key):
    organization, client = catalog_scope
    response = submit(client, organization, **fields)
    assert_private(response, 400)
    assert response.json()["code"] == "invalid_request"
    assert key in response.json()["errors"]
    assert b"REDACT_ME" not in response.content
    assert not Product.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


def test_request_shapes_and_negotiation(catalog_scope):
    organization, client = catalog_scope
    root = route(organization)
    created = submit(client, organization).json()
    detail = root + created["portable_id"] + "/"
    result = client.post(root, {}, format="json")
    assert set(result.json()["errors"]) == {"name", "sku", "price"}
    missing_stock = {key: value for key, value in PAYLOAD.items() if key != "stock_quantity"}
    result = client.post(root, missing_stock, format="json")
    assert_private(result, 400)
    assert "stock_quantity" in result.json()["errors"]
    for response, status, code in [
        (client.post(root, [], format="json"), 400, "invalid_request"),
        (client.post(root, "null", content_type="application/json"), 400, "invalid_request"),
        (client.post(root + "search/", '{"query":"widget","query":""}', content_type="application/json"),
         400, "invalid_request"),
        (client.post(root, b'{"name":"\xff"}', content_type="application/json; charset=latin-1"), 400, "invalid_request"),
        (client.patch(detail, {}, format="json"), 400, "invalid_request"),
        (client.patch(detail + "?page=1", {"name": "Other"}, format="json"), 400, "invalid_request"),
        (client.get(detail + "?page=1"), 400, "invalid_request"),
        (client.generic("GET", root, b"{}", "application/json"), 400, "invalid_request"),
        (client.delete(detail), 405, "method_not_allowed"),
        (client.put(detail, PAYLOAD, format="json"), 405, "method_not_allowed"),
        (client.get(root, HTTP_ACCEPT="text/html"), 406, "not_acceptable"),
        (client.post(root, "body", content_type="text/plain"), 415, "unsupported_media_type"),
    ]:
        assert_private(response, status)
        assert response.json()["code"] == code
    assert client.get(detail).json() == created


@pytest.mark.parametrize("credentials", ["missing", "invalid", "expired", "stale", "revoked", "inactive"])
def test_live_access_is_required(catalog_scope, credentials):
    organization, client = catalog_scope
    member = organization.memberships.get()
    if credentials in {"missing", "invalid", "expired"}:
        client = APIClient()
        if credentials != "missing":
            token = "invalid"
            if credentials == "expired":
                token = AccessToken.for_user(member.user)
                token.set_exp(lifetime=timedelta(seconds=-1))
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        expected, code = 401, "not_authenticated"
    else:
        expected, code = 403, "operator_not_authorized"
        if credentials == "stale":
            client = authenticated_client(member.user, generation=1)
        elif credentials == "revoked":
            OrganizationMembership.objects.filter(pk=member.pk).update(status="revoked")
        else:
            organization.status = "inactive"
            organization.save(update_fields=["status"])
    for response in (client.get(route(organization)), search(client, organization), submit(client, organization)):
        assert_private(response, expected)
        assert response.json()["code"] == code


def test_capability_and_public_visibility_preserve_catalog(monkeypatch, settings):
    settings.MEDIA_PUBLIC_BASE_URL = "https://media.example"
    organization, actor = operator("product-capability-owner")
    other, _ = enabled_operator("product-independent", role="owner")
    membership(other, actor.user, "manager")
    client = authenticated_client(actor.user)
    associate_primary_organization(organization)

    def area_access():
        return {entry["id"]: "products" in entry["areas"] for entry in client.get(ACCESS).json()["organizations"]}

    assert area_access() == {organization.pk: False, other.pk: True}
    assert_private(submit(client, organization), 403)
    other_product = submit(client, other).json()
    assert client.get(PUBLIC).json()["code"] == "storefront_section_unavailable"
    capabilities.transition_product_commerce(**transition_input(organization, actor, "enable"))
    assert area_access() == {organization.pk: True, other.pk: True}
    assert client.get(PUBLIC).json()["code"] == "storefront_section_unavailable"

    item = submit(client, organization).json()
    assert item["stock_quantity"] == 0
    portable_id = item["portable_id"]
    detail_url = route(organization, f"{portable_id}/")
    product = Product.objects.get(organization=organization, portable_id=portable_id)
    image = ProductImage.objects.create(product=product, storage_key="sha256/" + "a" * 64)
    primary = ProductImage.objects.create(
        product=product, storage_key="sha256/" + "b" * 64, sort_order=1, is_primary=True,
    )
    Product.objects.create(
        organization=organization, product_type="service", name="Service", sku="SERVICE", price=5, stock_quantity=0,
    )
    capabilities.transition_product_commerce(**transition_input(organization, actor, "show"))
    public = client.get(PUBLIC).json()
    assert {entry["name"] for entry in public} == {item["name"], "Service"}
    physical = next(entry for entry in public if entry["product_type"] == "physical")
    assert [entry["portable_id"] for entry in physical["images"]] == [str(primary.portable_id), str(image.portable_id)]
    assert client.patch(detail_url, {"is_active": False}, format="json").status_code == 200
    assert [entry["product_type"] for entry in client.get(PUBLIC).json()] == ["service"]
    assert client.patch(detail_url, {"is_active": True, "stock_quantity": 1}, format="json").status_code == 200
    assert len(client.get(PUBLIC).json()) == 2
    before = client.get(detail_url).json()

    capabilities.transition_product_commerce(**transition_input(organization, actor, "disable"))
    assert area_access() == {organization.pk: False, other.pk: True}
    denied = [client.get(route(organization)), search(client, organization), client.get(detail_url),
              submit(client, organization), client.patch(detail_url, {"is_active": False}, format="json")]
    for response in denied:
        assert_private(response, 403)
    assert client.get(PUBLIC).json()["code"] == "storefront_section_unavailable"
    assert client.get(route(other, other_product["portable_id"] + "/")).json() == other_product

    capabilities.transition_product_commerce(**transition_input(organization, actor, "enable"))
    assert client.get(PUBLIC).json()["code"] == "storefront_section_unavailable"
    assert client.get(detail_url).json() == before
    assert set(product.images.values_list("portable_id", flat=True)) == {image.portable_id, primary.portable_id}

    monkeypatch.setattr(capabilities, "PRODUCT_COMMERCE", replace(capabilities.PRODUCT_COMMERCE, installed=False))
    assert area_access() == {organization.pk: False, other.pk: False}
    assert_private(client.get(detail_url), 403)


@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicate_creation(catalog_scope):
    organization, first = catalog_scope
    _, actor = operator("second-writer", organization=organization, role="manager")
    second = authenticated_client(actor.user)
    responses = run_in_parallel(lambda: submit(first, organization), lambda: submit(second, organization))
    assert sorted(response.status_code for response in responses) == [201, 400]
    assert "sku" in next(response.json()["errors"] for response in responses if response.status_code == 400)
    assert Product.objects.count() == OrganizationAuditEvent.objects.filter(target_type="product").count() == 1


@pytest.mark.django_db(transaction=True)
def test_catalog_lock_timeout_returns_retry_guidance(catalog_scope, monkeypatch):
    organization, client = catalog_scope
    monkeypatch.setattr(services, "LOCK_TIMEOUT_SECONDS", 0.15)

    def attempt():
        try:
            return submit(client, organization)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(1) as executor, services.catalog_write_lock(organization.pk):
        response = executor.submit(attempt).result(timeout=5)
    assert_private(response, 409)
    assert response.json()["code"] == "catalog_busy"
    assert "Refresh and try again." in response.json()["detail"]
    assert not Product.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("invalidate", ["disable", "membership", "update"])
def test_waiting_write_reauthorizes_and_uses_current_row(catalog_scope, monkeypatch, invalidate):
    organization, client = catalog_scope
    item = submit(client, organization).json()
    url = route(organization, item["portable_id"] + "/")
    _, actor = operator("waiting-writer", organization=organization, role="manager")
    writer = authenticated_client(actor.user)
    reached_lock = Event()
    real_lock = operator_products.lock_operator_write

    def acquire(request, organization_id):
        reached_lock.set()
        return real_lock(request, organization_id)

    def attempt():
        try:
            return writer.patch(url, {"stock_quantity": 9}, format="json")
        finally:
            connections.close_all()

    monkeypatch.setattr(operator_products, "lock_operator_write", acquire)
    with ThreadPoolExecutor(1) as executor:
        with services.catalog_write_lock(organization.pk):
            future = executor.submit(attempt)
            assert reached_lock.wait(timeout=3)
            if invalidate == "disable":
                ProductCommerceConfiguration.objects.filter(organization=organization).update(is_enabled=False)
            elif invalidate == "membership":
                OrganizationMembership.objects.filter(organization=organization, user=actor.user).update(status="revoked")
            else:
                Product.objects.filter(organization=organization).update(description="Latest description")
        response = future.result(timeout=6)
    if invalidate == "update":
        assert_private(response, 200)
        assert response.json()["description"] == "Latest description"
        assert response.json()["stock_quantity"] == 9
        assert OrganizationAuditEvent.objects.filter(target_type="product").count() == 2
    else:
        assert_private(response, 403)
        assert Product.objects.get().stock_quantity == 0
        assert OrganizationAuditEvent.objects.filter(target_type="product").count() == 1


def test_audit_failure_rolls_back_changes_and_sanitizes_errors(catalog_scope, monkeypatch):
    organization, client = catalog_scope
    item = submit(client, organization).json()
    detail = route(organization, item["portable_id"] + "/")
    append_event = operator_products.append_audit_event

    def fail_after_event(**kwargs):
        append_event(**kwargs)
        raise IntegrityError("REDACT_ME")

    monkeypatch.setattr(operator_products, "append_audit_event", fail_after_event)
    for response in (
        client.patch(detail, {"is_active": False, "description": "REDACT_ME"}, format="json"),
        submit(client, organization, sku="OTHER"),
    ):
        assert_private(response, 500)
        assert response.json()["code"] == "products_unavailable"
        assert b"REDACT_ME" not in response.content
    assert client.get(detail).json() == item
    assert Product.objects.count() == OrganizationAuditEvent.objects.filter(target_type="product").count() == 1


def test_maximum_description_can_be_submitted_as_escaped_json(catalog_scope):
    organization, client = catalog_scope
    description = "é" * (512 * 1024)
    response = submit(client, organization, description=description)
    assert response.status_code == 201
    assert response.json()["description"] == description


def test_sku_constraint_failure_rolls_back_before_reporting_conflict(catalog_scope, monkeypatch):
    organization, client = catalog_scope

    def competing_insert(product, **kwargs):
        # Raise the real PostgreSQL constraint during the save, after the
        # scoped duplicate check. Both inserts share the write transaction.
        Product.objects.bulk_create([Product(
            organization=organization, product_type="physical", name="Duplicate",
            sku=product.sku, price=Decimal("0.00"), stock_quantity=0,
        )])
        Product.objects.bulk_create([product])

    monkeypatch.setattr(Product, "save", competing_insert)
    response = submit(client, organization)
    assert_private(response, 400)
    assert "sku" in response.json()["errors"]
    assert not Product.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.parametrize("kind", ["physical", "digital", "service"])
def test_each_type_can_be_managed_with_existing_permissions(catalog_scope, kind):
    organization, client = catalog_scope
    payload = {**PAYLOAD, "product_type": kind}
    if kind != "physical":
        del payload["stock_quantity"]
    response = client.post(route(organization), payload, format="json")
    assert_private(response, 201)
    created = response.json()
    assert (created["product_type"], created["stock_quantity"]) == (kind, 0)
    url = route(organization, created["portable_id"] + "/")
    assert client.get(url).json() == created
    assert search(client, organization, "field-").json()["results"][0]["product_type"] == kind
    assert client.patch(url, {"name": "Revised", "is_active": False}, format="json").json()["is_active"] is False
    assert search(client, organization, "revised").json()["results"][0]["is_active"] is False
    reactivated = client.patch(url, {"is_active": True}, format="json").json()
    assert (reactivated["product_type"], reactivated["is_active"]) == (kind, True)
    assert OrganizationAuditEvent.objects.filter(target_identifier=created["portable_id"]).count() == 3


def test_type_changes_require_explicit_stock_and_preserve_identity(catalog_scope):
    organization, client = catalog_scope
    response = submit(client, organization, stock_quantity=9)
    assert_private(response, 201)
    original = response.json()
    url = route(organization, original["portable_id"] + "/")
    product = Product.objects.get(organization=organization, portable_id=original["portable_id"])
    image = ProductImage.objects.create(product=product, storage_key="sha256/" + "a" * 64)
    for payload in (
        {"product_type": "digital"}, {"product_type": "service", "stock_quantity": 9},
        {"product_type": None}, {"product_type": "Digital"},
    ):
        assert_private(client.patch(url, payload, format="json"), 400)
        assert client.get(url).json() == original
    changed = client.patch(url, {"product_type": "digital", "stock_quantity": 0}, format="json").json()
    assert changed == {**original, "product_type": "digital", "stock_quantity": 0, "updated_at": changed["updated_at"]}
    for payload in ({"stock_quantity": 1}, {"product_type": "physical"}, {"product_type": "physical", "stock_quantity": True}):
        rejected = client.patch(url, payload, format="json")
        assert_private(rejected, 400)
        assert "stock_quantity" in rejected.json()["errors"]
    assert client.patch(url, {"product_type": "service"}, format="json").json()["product_type"] == "service"
    restored = client.patch(url, {"product_type": "physical", "stock_quantity": 0}, format="json").json()
    assert restored["stock_quantity"] == 0
    assert restored["product_type"] == "physical"
    assert restored["portable_id"] == original["portable_id"]
    assert product.images.get().pk == image.pk
    assert OrganizationAuditEvent.objects.filter(target_identifier=original["portable_id"]).count() == 4


@pytest.mark.parametrize("kind", ["digital", "service"])
def test_nonphysical_stock_and_legacy_compatibility(catalog_scope, kind):
    organization, client = catalog_scope
    rejected = submit(client, organization, product_type=kind, stock_quantity=1)
    assert_private(rejected, 400)
    assert "stock_quantity" in rejected.json()["errors"]
    row = submit(client, organization, product_type=kind).json()
    Product.objects.filter(portable_id=row["portable_id"]).update(stock_quantity=7)
    url = route(organization, row["portable_id"] + "/")
    assert client.get(url).json()["stock_quantity"] == 7
    assert_private(client.patch(url, {"name": "Other"}, format="json"), 400)
    assert client.get(url).json()["stock_quantity"] == 7
    assert client.patch(url, {"name": "Other", "stock_quantity": 0}, format="json").json()["stock_quantity"] == 0
