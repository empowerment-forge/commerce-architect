import json
from dataclasses import asdict, replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from catalog import capabilities
from catalog.models import Product, ProductCommerceConfiguration
from catalog.services import CatalogBusyError
from organizations.installation import associate_primary_organization
from organizations.models import (
    InstallationConfiguration, Organization, OrganizationAuditEvent, OrganizationMembership,
)
from organizations.permissions import ORGANIZATION_CAPABILITIES_VIEW, ORGANIZATION_CAPABILITIES_MANAGE
from organizations.reauthentication import RECENT_AUTHENTICATION_PURPOSE

from tests.test_operator_reauthentication import access_token, authenticated_client, request_with_claims
from tests.test_organization_membership import current_membership_schema, membership, verified_user
from tests.test_product_commerce_capability import (
    ABSENT, DISABLED, ENABLED, SHOWN, operator, proof_for, run_in_parallel, seed_state,
)


pytestmark = pytest.mark.django_db
BLOCKER = "This organization has no configured public storefront route."


def capabilities_url(organization):
    return f"/api/operator/organizations/{getattr(organization, 'pk', organization)}/capabilities/"


def transition_url(organization):
    return capabilities_url(organization) + "product_commerce/transitions/"


def post(client, organization, action="enable", *, operation=None, proof=None):
    headers = {"HTTP_X_RECENT_AUTHENTICATION": proof} if proof is not None else {}
    return client.post(
        transition_url(organization),
        {"transition": action, "operation_id": str(operation or uuid4())},
        format="json", HTTP_ACCEPT="application/json", **headers,
    )


def assert_private(response):
    assert set(response["Cache-Control"].split(", ")) == {"private", "no-store"}
    assert response["Content-Type"] == "application/json"


def assert_error(response, status, code, detail=None):
    assert_private(response)
    assert response.status_code == status
    body = response.json()
    assert body.keys() == {"code", "detail"}
    assert body["code"] == code
    assert body["detail"]
    if detail is not None:
        assert body["detail"] == detail


@pytest.fixture
def unassociated_owner_context():
    organization, request = operator("api-owner")
    return organization, request, authenticated_client(request.user)


@pytest.fixture
def owner_context(unassociated_owner_context):
    organization, _, _ = unassociated_owner_context
    associate_primary_organization(organization)
    return unassociated_owner_context


@pytest.mark.parametrize("state,labels", [
    (ABSENT, ["Enable", "Keep disabled"]), (DISABLED, ["Enable"]),
    (ENABLED, ["Show", "Disable"]), (SHOWN, ["Hide", "Disable"]),
])
def test_read_exact_schema_and_action_order(owner_context, state, labels):
    organization, _, client = owner_context
    seed_state(organization, state)
    response = client.get(capabilities_url(organization), HTTP_ACCEPT="application/json")
    assert_private(response)
    assert response.status_code == 200
    payload = response.json()
    assert payload["organization_id"] == organization.pk
    assert {entry["key"] for entry in payload["capabilities"]} == {"product_commerce", "ciam"}
    assert payload["capabilities"][0] == {
        "key": "product_commerce", "name": "Product Commerce", "installed": True,
        "state": asdict(state), "is_configured_storefront": True, "has_products": False,
        "actions": [{
            "transition": "disable" if label == "Keep disabled" else label.lower(),
            "label": label,
            "consequence": {
                "Enable": "Records Product Commerce as enabled with public presentation hidden.",
                "Keep disabled": "Records Product Commerce as disabled with public presentation hidden. "
                                 "Existing catalog data is retained.",
                "Show": "Shows the public Products section on the next public entry or refresh.",
                "Hide": "Hides the public Products section on the next public entry or refresh. "
                        "Product Commerce stays enabled.",
                "Disable": "Disables Product Commerce and clears its configured public presentation. "
                           "Existing catalog data is retained.",
            }[label],
            "blockers": [],
        } for label in labels],
    }
    assert ProductCommerceConfiguration.objects.count() == int(state.configured)
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.parametrize("target", ["unset", "other"])
def test_show_blocker_and_product_existence_are_independent(unassociated_owner_context, target):
    organization, request, client = unassociated_owner_context
    other = Organization.objects.create(name="Other store")
    if target == "other":
        associate_primary_organization(other)
    seed_state(organization, ENABLED)
    Product.objects.create(
        organization=other, name="Other Product", product_type="physical",
        price="12.00", sku="OTHER", stock_quantity=0,
    )
    before = client.get(capabilities_url(organization)).json()["capabilities"][0]
    assert before["is_configured_storefront"] is False
    assert before["has_products"] is False
    assert before["actions"][0]["blockers"] == [{"code": "storefront_not_configured", "detail": BLOCKER}]
    assert before["actions"][1]["blockers"] == []
    Product.objects.create(
        organization=organization, name="Inactive Product", product_type="service",
        price="12.00", sku="INACTIVE", stock_quantity=0, is_active=False,
    )
    assert client.get(capabilities_url(organization)).json()["capabilities"][0] == {**before, "has_products": True}
    proof = proof_for(request, organization)
    assert_error(post(client, organization, "show", proof=proof), 409, "storefront_not_configured", BLOCKER)
    assert not OrganizationAuditEvent.objects.exists()


def test_product_query_and_presentation_depend_on_independent_grants(owner_context, monkeypatch):
    organization, request, client = owner_context
    seed_state(organization, ENABLED)
    grants = {ORGANIZATION_CAPABILITIES_VIEW, ORGANIZATION_CAPABILITIES_MANAGE}
    monkeypatch.setattr("organizations.authorization.permissions_for_role", lambda _: frozenset(grants))
    with CaptureQueriesContext(connection) as queries:
        result = client.get(capabilities_url(organization)).json()["capabilities"][0]
    assert all('"catalog_product"' not in query["sql"] for query in queries)
    assert "has_products" not in result
    assert [action["label"] for action in result["actions"]] == ["Disable"]
    assert_error(post(client, organization, "show", proof=proof_for(request, organization)), 403, "operator_not_authorized")
    grants.remove(ORGANIZATION_CAPABILITIES_MANAGE)
    assert client.get(capabilities_url(organization)).json()["capabilities"][0]["actions"] == []


@pytest.mark.parametrize("before,action,after", [
    (ABSENT, "enable", ENABLED), (ABSENT, "disable", DISABLED), (DISABLED, "enable", ENABLED),
    (ENABLED, "show", SHOWN), (SHOWN, "hide", ENABLED),
    (ENABLED, "disable", DISABLED), (SHOWN, "disable", DISABLED),
])
@pytest.mark.parametrize("role", ["owner", "administrator"])
def test_transition_response_and_audit(unassociated_owner_context, role, before, action, after):
    organization, request, client = unassociated_owner_context
    if action == "show":
        associate_primary_organization(organization)
    if role == "administrator":
        _, request = operator("api-admin", organization=organization, role=role)
        client = authenticated_client(request.user)
    seed_state(organization, before)
    proof_response = client.post("/api/auth/reauthenticate/", {
        "organization_id": organization.pk, "purpose": RECENT_AUTHENTICATION_PURPOSE,
        "password": "password-for-tests",
    }, format="json")
    assert_private(proof_response)
    operation = uuid4()
    response = post(client, organization, action, operation=str(operation).upper(), proof=proof_response.json()["proof"])
    assert_private(response)
    assert response.status_code == 200
    assert response.json() == {
        "organization_id": organization.pk, "capability": "product_commerce",
        "transition": action, "operation_id": str(operation), "resulting_state": asdict(after),
    }
    saved = ProductCommerceConfiguration.objects.get(organization=organization)
    assert (saved.is_enabled, saved.is_publicly_shown) == (after.is_enabled, after.is_publicly_shown)
    audit = OrganizationAuditEvent.objects.get(operation_id=operation)
    assert OrganizationAuditEvent.objects.count() == 1
    assert (audit.actor, audit.organization, audit.action, audit.target_type, audit.target_identifier) == (
        request.user, organization, "product_commerce.configuration.updated",
        "product_commerce_configuration", str(organization.pk),
    )
    assert audit.before_state == asdict(before)
    assert audit.after_state == {
        "transition": action, "is_enabled": after.is_enabled, "is_publicly_shown": after.is_publicly_shown,
    }


@pytest.mark.parametrize("role", ["manager", "staff", "ordinary", "superuser"])
def test_ineligible_roles_are_denied_before_proof(owner_context, role):
    organization, _, _ = owner_context
    user = verified_user(f"api-{role}")
    if role in {"manager", "staff"}:
        membership(organization, user, role)
    if role == "superuser":
        user.is_superuser = user.is_staff = True
        user.save(update_fields=["is_superuser", "is_staff"])
    client = authenticated_client(user)
    for response in (client.get(capabilities_url(organization)), post(client, organization)):
        assert_error(response, 403, "operator_not_authorized", "Operator authorization failed.")
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


def test_scope_uses_route_and_live_membership_for_reads_and_writes(owner_context):
    organization, request, client = owner_context
    other, _ = operator("other-shop")
    inactive, _ = operator("inactive-shop")
    membership(inactive, request.user, "administrator")
    Organization.objects.filter(pk=inactive.pk).update(status="inactive")
    proof = proof_for(request, organization)

    for target in (other, inactive, 999999):
        assert_error(client.get(capabilities_url(target)), 403, "operator_not_authorized")
        assert_error(post(client, target, proof=proof), 403, "operator_not_authorized")
    membership(other, request.user, "administrator")
    assert_error(post(client, other, proof=proof), 403, "recent_authentication_required")
    assert post(client, other, "disable", proof=proof_for(request, other)).status_code == 200
    assert post(client, organization, proof=proof).status_code == 200
    assert client.get(capabilities_url(other)).json()["capabilities"][0]["state"] == asdict(DISABLED)
    assert client.get(capabilities_url(organization)).json()["capabilities"][0]["state"] == asdict(ENABLED)


def test_request_shape_and_value_validation(owner_context):
    organization, request, client = owner_context
    url = transition_url(organization)
    operation = str(uuid4())
    payload = {"transition": "enable", "operation_id": operation}
    for suffix in ("?organization_id=2", "?format=xml", "?privilege=owner"):
        assert_error(client.get(capabilities_url(organization) + suffix), 400, "invalid_request")
        assert_error(client.post(url + suffix, payload, format="json"), 400, "invalid_request")
    assert_error(client.generic("GET", capabilities_url(organization), b"{}", "application/json"), 400, "invalid_request")
    for field in ("organization_id", "capability", "state", "proof", "permissions", "is_enabled"):
        assert_error(client.post(url, {**payload, field: "override"}, format="json"), 400, "invalid_request")
    for raw in ("", "{", "null", "[]", json.dumps({"operation_id": operation}), '{"transition":"enable"}'):
        assert_error(client.post(url, raw, content_type="application/json"), 400, "invalid_request")
    duplicate = '{"transition":"show","transition":"enable","operation_id":"' + operation + '"}'
    assert_error(client.post(url, duplicate, content_type="application/json"), 400, "invalid_request")
    for value in ("Enable", "unknown", False, None, []):
        assert_error(client.post(url, {**payload, "transition": value}, format="json"), 400, "invalid_transition")
    for value in (uuid4().hex, "{" + operation + "}", operation + "\n", 1, []):
        assert_error(client.post(url, {**payload, "operation_id": value}, format="json"), 400, "invalid_operation_id")
    assert_error(client.post(url, payload), 415, "unsupported_media_type")
    assert_error(client.post(url, json.dumps(payload), content_type="text/plain"), 415, "unsupported_media_type")
    assert_error(client.post(url, payload, format="json", HTTP_RECENT_AUTHENTICATION=proof_for(request, organization)),
                 403, "recent_authentication_required")
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


def test_routing_and_framework_errors(owner_context):
    organization, request, client = owner_context
    url = capabilities_url(organization)
    for bad_path in (capabilities_url("abc"), capabilities_url("-1"), capabilities_url("0")):
        assert client.get(bad_path).status_code == 404
    assert client.post(url + "other/transitions/", {}, format="json").status_code == 404
    for header in ("text/html", "application/json;q=0, */*;q=1"):
        assert_error(client.get(url, HTTP_ACCEPT=header), 406, "not_acceptable")
    for route in (url, transition_url(organization)):
        response = client.patch(route, {}, format="json")
        assert_error(response, 405, "method_not_allowed")
        assert "PATCH" not in response["Allow"]
    expired = AccessToken(access_token(request.user))
    expired.set_exp(from_time=timezone.now() - timedelta(hours=1))
    for auth in ({}, {"HTTP_AUTHORIZATION": "Bearer invalid"}, {"HTTP_AUTHORIZATION": f"Bearer {expired}"}):
        response = APIClient().get(url, **auth)
        assert_error(response, 401, "not_authenticated")
        assert response["WWW-Authenticate"].startswith("Bearer")
        response = APIClient().post(transition_url(organization), "malformed", content_type="application/json", **auth)
        assert_error(response, 401, "not_authenticated")
        assert response["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize("case", ["missing", "invalid", "expired", "actor", "organization", "purpose", "family", "generation"])
def test_proof_must_match_current_authority(owner_context, monkeypatch, case):
    organization, request, client = owner_context
    target, signer, purpose = organization, request, RECENT_AUTHENTICATION_PURPOSE
    expected = "recent_authentication_required"
    if case == "actor":
        _, signer = operator("other-proof-actor", organization=organization, role="administrator")
    if case == "organization":
        target = Organization.objects.create(name="Other proof organization")
    if case == "purpose":
        purpose = "different.purpose"
    if case == "family":
        signer = request_with_claims(request.user, session_id="different-family")
    proof = proof_for(signer, target, purpose=purpose)
    if case == "invalid":
        proof += "invalid"
    if case == "missing":
        proof = None
    if case == "expired":
        future = timezone.now().timestamp() + 301
        monkeypatch.setattr("django.core.signing.time.time", lambda: future)
    if case == "generation":
        security = request.user.security_state
        security.session_generation += 1
        security.save(update_fields=["session_generation"])
        expected = "operator_not_authorized"
        assert_error(client.get(capabilities_url(organization)), 403, expected)
    assert_error(post(client, organization, proof=proof), 403, expected)
    assert not OrganizationAuditEvent.objects.exists()


def test_replay_uses_current_permission_and_proof_but_returns_the_recorded_state(owner_context):
    organization, owner, owner_client = owner_context
    _, admin = operator("replaying-administrator", organization=organization, role="administrator")
    client = authenticated_client(admin.user)
    proof = proof_for(admin, organization)
    assert_error(post(client, organization, "show", proof=proof), 409, "invalid_transition")
    assert post(client, organization, proof=proof).status_code == 200
    operation = uuid4()
    shown = post(client, organization, "show", operation=operation, proof=proof)
    assert shown.status_code == 200
    InstallationConfiguration.objects.all().delete()
    assert post(client, organization, "hide", proof=proof).status_code == 200
    saved = ProductCommerceConfiguration.objects.values().get()
    assert post(client, organization, "show", operation=operation, proof=proof).json() == shown.json()
    assert client.get(capabilities_url(organization)).json()["capabilities"][0]["state"] == asdict(ENABLED)
    assert_error(post(client, organization, "disable", operation=operation, proof=proof), 409, "operation_id_conflict")
    assert_error(post(owner_client, organization, "show", operation=operation, proof=proof_for(owner, organization)),
                 409, "operation_id_conflict")
    other = Organization.objects.create(name="Cross-Organization replay")
    membership(other, admin.user, "owner")
    assert_error(post(client, other, "show", operation=operation, proof=proof_for(admin, other)),
                 409, "operation_id_conflict")
    assert_error(post(client, organization, "show", operation=operation), 403, "recent_authentication_required")
    OrganizationMembership.objects.filter(organization=organization, user=admin.user).update(status="revoked")
    assert_error(post(client, organization, "show", operation=operation, proof=proof), 403, "operator_not_authorized")
    assert ProductCommerceConfiguration.objects.values().get() == saved
    assert OrganizationAuditEvent.objects.count() == 3


def test_error_redaction_rollback_and_unavailable_descriptor(owner_context, monkeypatch, caplog):
    organization, request, client = owner_context
    proof = proof_for(request, organization)
    operation = uuid4()

    def failed_audit(**kwargs):
        raise IntegrityError(f"Private exception details containing {proof}")

    monkeypatch.setattr(capabilities, "append_audit_event", failed_audit)
    assert_error(post(client, organization, proof=proof, operation=operation), 500, "configuration_error")
    assert proof not in caplog.text
    assert "Private exception details" not in caplog.text
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()

    monkeypatch.setattr(capabilities, "PRODUCT_COMMERCE", replace(capabilities.PRODUCT_COMMERCE, installed=False))
    assert_error(client.get(capabilities_url(organization)), 503, "capability_unavailable")
    assert_error(post(client, organization, proof=proof), 503, "capability_unavailable")
    assert_error(post(client, organization), 403, "recent_authentication_required")


def test_busy_write_returns_safe_conflict(owner_context, monkeypatch):
    organization, request, client = owner_context

    def busy(**kwargs):
        raise CatalogBusyError("private contention details")

    monkeypatch.setattr(capabilities, "transition_product_commerce", busy)
    assert_error(post(client, organization, proof=proof_for(request, organization)), 409, "catalog_busy",
                 "Product Commerce configuration is busy. Refresh and try again.")


def test_reauthentication_errors_are_private(owner_context):
    organization, _, client = owner_context
    endpoint = "/api/auth/reauthenticate/"
    payload = {"organization_id": organization.pk, "purpose": RECENT_AUTHENTICATION_PURPOSE,
               "password": "wrong-password"}
    unauthorized = APIClient().post(endpoint, payload, format="json")
    assert_private(unauthorized)
    assert unauthorized.status_code == 401
    for _ in range(5):
        assert_error(client.post(endpoint, payload, format="json"), 400, "invalid_password")
    throttled = client.post(endpoint, payload, format="json")
    assert_private(throttled)
    assert throttled.status_code == 429
    assert throttled["Retry-After"].isdigit()


@pytest.mark.django_db(transaction=True)
def test_concurrent_disable_and_show_through_http(current_membership_schema, owner_context):
    organization, request, _ = owner_context
    seed_state(organization, ENABLED)
    proof = proof_for(request, organization)

    def attempt(action):
        return post(authenticated_client(request.user), organization, action, proof=proof)

    shown, disabled = run_in_parallel(lambda: attempt("show"), lambda: attempt("disable"))
    assert_private(disabled)
    assert disabled.status_code == 200
    if shown.status_code == 409:
        assert shown.json()["code"] in {"invalid_transition", "catalog_busy"}
    else:
        assert_private(shown)
        assert shown.status_code == 200
    assert OrganizationAuditEvent.objects.count() == (2 if shown.status_code == 200 else 1)
    state = ProductCommerceConfiguration.objects.get(organization=organization)
    assert (state.is_enabled, state.is_publicly_shown) == (False, False)
