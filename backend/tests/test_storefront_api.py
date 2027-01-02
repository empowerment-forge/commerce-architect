from dataclasses import replace
from uuid import uuid4

import pytest
from django.db import OperationalError, connection
from django.test.utils import CaptureQueriesContext
from rest_framework_simplejwt.tokens import AccessToken

from catalog import capabilities
from catalog.models import CatalogOperationReceipt, Product, ProductCommerceConfiguration, ProductImage
from media_storage.local import LocalMediaStorageAdapter
from organizations.installation import associate_primary_organization
from organizations.models import InstallationConfiguration, Organization, OrganizationAuditEvent
from organizations.reauthentication import RECENT_AUTHENTICATION_PURPOSE

from tests.test_operator_capabilities_api import capabilities_url, post
from tests.test_organization_membership import verified_user
from tests.test_product_commerce_capability import ABSENT, DISABLED, ENABLED, SHOWN, operator, seed_state
from tests.test_operator_reauthentication import authenticated_client


DESCRIPTION = "/api/installation/description/"
PRODUCTS = "/api/products/"
DEFAULT_HEADER = {
    "website_title": "Commerce Architect",
    "website_description": "Authentication and catalog development surface",
}
EMPTY = {"sections": [], **DEFAULT_HEADER}
VISIBLE = {"sections": [{"type": "product_commerce", "data_url": PRODUCTS}], **DEFAULT_HEADER}
CATALOG_UNAVAILABLE = {
    "code": "catalog_not_configured",
    "detail": "The storefront catalog is not configured.",
}
INSTALLATION_UNINITIALIZED = {
    "code": "installation_uninitialized",
    "detail": "The installation has not been initialized.",
}
SECTION_UNAVAILABLE = {
    "code": "storefront_section_unavailable",
    "detail": "This storefront section is unavailable.",
}
CONDITIONAL_HEADERS = {
    "HTTP_IF_NONE_MATCH": "*",
    "HTTP_IF_MODIFIED_SINCE": "Wed, 01 Jan 2040 00:00:00 GMT",
}


def assert_no_store(response):
    assert response["Cache-Control"] == "private, no-store"
    assert "ETag" not in response
    assert "Last-Modified" not in response


def assert_public(response, status, body):
    assert response.status_code == status
    assert_no_store(response)
    assert response["Content-Type"] == "application/json"
    assert response.json() == body


def make_product(organization, name, **overrides):
    return Product.objects.create(
        organization=organization,
        name=name,
        sku=name.upper(),
        stock_quantity=11 if overrides.get("product_type", "physical") == "physical" else 0,
        price="12.34",
        **{"product_type": "physical", "description": "A description", **overrides},
    )


@pytest.mark.django_db
@pytest.mark.parametrize("scope,state,installed,description,products", [
    ("uninitialized", SHOWN, True, (503, INSTALLATION_UNINITIALIZED), (503, INSTALLATION_UNINITIALIZED)),
    ("inactive", ABSENT, True, (200, EMPTY), (503, CATALOG_UNAVAILABLE)),
    ("inactive", SHOWN, True, (200, EMPTY), (503, CATALOG_UNAVAILABLE)),
    ("active", SHOWN, False, (200, EMPTY), (404, SECTION_UNAVAILABLE)),
    ("active", ABSENT, True, (200, EMPTY), (404, SECTION_UNAVAILABLE)),
    ("active", DISABLED, True, (200, EMPTY), (404, SECTION_UNAVAILABLE)),
    ("active", ENABLED, True, (200, EMPTY), (404, SECTION_UNAVAILABLE)),
    ("active", SHOWN, True, (200, VISIBLE), (200, [])),
])
def test_public_policy_table(client, caplog, monkeypatch, scope, state, installed, description, products):
    shop = Organization.objects.create(
        name="Storefront",
        status=Organization.STATUS_INACTIVE if scope == "inactive" else Organization.STATUS_ACTIVE,
    )
    if scope != "uninitialized":
        associate_primary_organization(shop)
    monkeypatch.setattr(capabilities, "PRODUCT_COMMERCE", replace(capabilities.PRODUCT_COMMERCE, installed=installed))
    seed_state(shop, state)
    prior_config = list(ProductCommerceConfiguration.objects.values())
    prior_audit = list(OrganizationAuditEvent.objects.values())

    if products[0] != 200:
        def unexpected_catalog_read(*args, **kwargs):
            pytest.fail("Ineligible storefront attempted to read or serialize the catalog")
        monkeypatch.setattr("catalog.views.scoped_products", unexpected_catalog_read)
        monkeypatch.setattr("catalog.serializers.get_media_delivery", unexpected_catalog_read)

    with CaptureQueriesContext(connection) as queries:
        assert_public(client.get(DESCRIPTION, HTTP_ACCEPT="application/json"), *description)
        assert_public(client.get(PRODUCTS, HTTP_ACCEPT="*/*"), *products)
    if products[0] != 200:
        assert all(
            '"catalog_product"' not in query["sql"] and '"catalog_productimage"' not in query["sql"]
            for query in queries
        )
    if scope != "active" or not installed:
        assert all('"catalog_productcommerceconfiguration"' not in query["sql"] for query in queries)
    assert list(ProductCommerceConfiguration.objects.values()) == prior_config
    assert list(OrganizationAuditEvent.objects.values()) == prior_audit
    diagnostics = [record.getMessage() for record in caplog.records if record.name == "storefront.eligibility"]
    if scope == "uninitialized":
        assert diagnostics == ["Installation configuration is uninitialized."] * 2
    else:
        assert diagnostics == []
        if products[0] == 404:
            assert not any(record.levelname in {"ERROR", "CRITICAL"} for record in caplog.records)


@pytest.mark.django_db
@pytest.mark.parametrize("path", [DESCRIPTION, PRODUCTS])
@pytest.mark.parametrize("lookup", ["installation", "capability"])
def test_lookup_failure_uses_normal_logged_server_error(client, monkeypatch, caplog, path, lookup):
    shop = Organization.objects.create(name="Storefront")
    associate_primary_organization(shop)
    client.raise_request_exception = False

    def fail_lookup(*args, **kwargs):
        raise OperationalError("simulated configuration lookup failure")

    if lookup == "installation":
        monkeypatch.setattr(InstallationConfiguration.objects, "select_related", fail_lookup)
    else:
        monkeypatch.setattr(ProductCommerceConfiguration.objects, "filter", fail_lookup)
    response = client.get(path)
    assert response.status_code == 500
    assert_no_store(response)
    assert any(
        record.name == "django.request" and record.exc_info
        and isinstance(record.exc_info[1], OperationalError)
        for record in caplog.records
    )


@pytest.mark.django_db
@pytest.mark.parametrize("path", [DESCRIPTION, PRODUCTS])
def test_protocol_errors_and_options_do_not_read_eligibility(client, monkeypatch, path):
    def unexpected_lookup(*args, **kwargs):
        pytest.fail("Protocol or credentials error attempted a storefront lookup")

    monkeypatch.setattr("storefront.views.resolve_public_organization", unexpected_lookup)
    monkeypatch.setattr("catalog.views.evaluate_storefront", unexpected_lookup)
    for response, status in (
        (client.get(path, HTTP_ACCEPT="text/html"), 406),
        (client.post(path, {"organization_id": 999}), 405),
        (client.get(path, HTTP_AUTHORIZATION="Bearer invalid"), 401),
        (client.options(path), 200),
    ):
        assert response.status_code == status
        assert_no_store(response)
        assert response["Content-Type"] == "application/json"
        assert "sections" not in response.json()
    assert response.json().keys() >= {"name", "description"}


@pytest.mark.django_db
def test_public_scope_identity_and_exact_product_shape(client, settings):
    shop = Organization.objects.create(name="Storefront")
    foreign, operator_request = operator("public-scope-owner")
    owner = authenticated_client(operator_request.user)
    outsider = verified_user("public-scope-customer")
    associate_primary_organization(shop)
    settings.MEDIA_PUBLIC_BASE_URL = "https://media.example"
    seed_state(shop, SHOWN)
    seed_state(foreign, SHOWN)
    make_product(foreign, "Foreign")
    make_product(shop, "Inactive", is_active=False)
    service = make_product(
        shop, "Service", product_type="service", portable_id="00000000-0000-4000-8000-000000000003",
    )
    digital = make_product(
        shop, "Digital", product_type="digital", portable_id="00000000-0000-4000-8000-000000000004",
    )
    last = make_product(shop, "Last", portable_id="00000000-0000-4000-8000-000000000002")
    first = make_product(shop, "First", portable_id="00000000-0000-4000-8000-000000000001")
    image_specs = [
        (4, "d", 1, False),
        (3, "c", 1, False),
        (2, "b", 0, False),
        (1, "a", 99, True),
    ]
    for suffix, letter, sort_order, is_primary in image_specs:
        ProductImage.objects.create(
            product=first, portable_id=f"00000000-0000-4000-8000-{suffix:012}",
            storage_key=f"sha256/{letter * 64}", alt_text=letter,
            sort_order=sort_order, is_primary=is_primary,
        )
    assert owner.get(capabilities_url(foreign)).status_code == 200
    expected_products = [{
        "id": product.pk, "name": product.name, "description": "A description",
        "product_type": product.product_type, "price": "12.34", "is_active": True,
        "created_at": product.created_at.isoformat().replace("+00:00", "Z"),
        "images": [
            {
                "portable_id": f"00000000-0000-4000-8000-{suffix:012}",
                "url": f"https://media.example/sha256/{letter * 64}",
                "alt_text": letter, "sort_order": sort_order, "is_primary": is_primary,
            }
            for suffix, letter, sort_order, is_primary in reversed(image_specs)
        ] if product == first else [],
    } for product in (first, last, service, digital)]

    def assert_identities(description, status, products):
        for actor in (None, outsider, operator_request.user):
            headers = {"HTTP_HOST": "localhost"}
            if actor is not None:
                headers["HTTP_AUTHORIZATION"] = f"Bearer {AccessToken.for_user(actor)}"
            for (path, expected_status, expected) in (
                (DESCRIPTION, 200, description), (PRODUCTS, status, products),
            ):
                response = client.generic(
                    "GET", f"{path}?organization_id={foreign.pk}&format=html",
                    data=f'{{"organization_id":{foreign.pk}}}', content_type="application/json",
                    **headers,
                )
                assert_public(response, expected_status, expected)
                head = client.head(path, **headers)
                assert head.status_code == expected_status
                assert head.content == b""
                assert_no_store(head)

    assert_identities(VISIBLE, 200, expected_products)
    assert ProductCommerceConfiguration.objects.filter(organization=shop).delete()[0] == 1
    assert_identities(EMPTY, 404, SECTION_UNAVAILABLE)


@pytest.mark.django_db(transaction=True)
def test_public_reads_follow_committed_management_transitions_and_retain_catalog(client, settings, tmp_path):
    shop, request = operator("public-transition-owner")
    associate_primary_organization(shop)
    settings.MEDIA_PUBLIC_BASE_URL = "https://media.example"
    operator_client = authenticated_client(request.user)
    product = make_product(shop, "Public")
    make_product(shop, "Inactive", is_active=False)
    make_product(shop, "Service", product_type="service")
    storage = LocalMediaStorageAdapter(tmp_path)
    media = storage.put_if_absent(b"fixture image", "image/png")
    ProductImage.objects.create(product=product, storage_key=media.storage_key, is_primary=True)
    ProductImage.objects.create(product=product, storage_key="sha256/" + "b" * 64, sort_order=9)
    CatalogOperationReceipt.objects.create(
        organization=shop, operation_id=uuid4(), operation_type="import", input_fingerprint="a" * 64,
    )
    models = (Product, ProductImage, CatalogOperationReceipt)
    snapshot = [list(model.objects.order_by("pk").values()) for model in models]
    proof_response = operator_client.post("/api/auth/reauthenticate/", {
        "organization_id": shop.pk,
        "purpose": RECENT_AUTHENTICATION_PURPOSE,
        "password": "password-for-tests",
    }, format="json")
    assert proof_response.status_code == 200
    proof = proof_response.json()["proof"]

    original_products = None
    events = []
    for transition in (None, "enable", "show", "hide", "show", "disable"):
        if transition:
            operation = uuid4()
            response = post(operator_client, shop, transition, operation=operation, proof=proof)
            assert response.status_code == 200
            events.append(operation)
        description = client.get(DESCRIPTION, **CONDITIONAL_HEADERS)
        public_products = client.get(PRODUCTS, **CONDITIONAL_HEADERS)
        if transition == "show":
            assert_public(description, 200, VISIBLE)
            if original_products is None:
                assert {item["name"] for item in public_products.json()} == {product.name, "Service"}
                original_products = public_products.json()
            assert_public(public_products, 200, original_products)
        else:
            assert_public(description, 200, EMPTY)
            assert_public(public_products, 404, SECTION_UNAVAILABLE)
        assert [list(model.objects.order_by("pk").values()) for model in models] == snapshot
        assert storage.read_verified(media.storage_key, max_bytes=1024).content == b"fixture image"
        assert set(OrganizationAuditEvent.objects.values_list("operation_id", flat=True)) == set(events)
