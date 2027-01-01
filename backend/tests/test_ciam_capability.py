from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, connection
from django.db.migrations.executor import MigrationExecutor
from rest_framework.test import APIClient

from catalog.models import ProductCommerceConfiguration
from organizations import ciam
from organizations.bootstrap import initialize
from organizations.installation import associate_primary_organization
from organizations.models import CIAMConfiguration, Organization, OrganizationAuditEvent, OrganizationMembership
from organizations.reauthentication import CIAM_CONFIGURATION_PURPOSE, RECENT_AUTHENTICATION_PURPOSE
from tests.test_auth_api import registration_payload
from tests.test_installation_bootstrap import PASSWORD as OWNER_PASSWORD, inputs
from tests.test_operator_capabilities_api import assert_private, capabilities_url
from tests.test_operator_reauthentication import authenticated_client
from tests.test_organization_membership import membership, verified_user
from tests.test_product_commerce_capability import DISABLED, ENABLED, SHOWN, seed_state

pytestmark = pytest.mark.django_db
PUBLIC = "/api/installation/customer-identity/"
REGISTER = "/api/auth/register/"
ACCESS = "/api/operator/access-context/"
OPERATOR_PASSWORD = "password-for-tests"


@pytest.fixture
def operator_context():
    organization = Organization.objects.create(name="Shop")
    associate_primary_organization(organization)
    user = verified_user("ciam-owner")
    membership(organization, user, OrganizationMembership.ROLE_OWNER)
    return organization, user, authenticated_client(user)


def detail(organization):
    return capabilities_url(organization) + "ciam/"


def recent_authentication(client, organization, purpose=CIAM_CONFIGURATION_PURPOSE):
    response = client.post(
        "/api/auth/reauthenticate/",
        {"organization_id": organization.pk, "password": OPERATOR_PASSWORD, "purpose": purpose},
        format="json",
    )
    assert response.status_code == 200
    return response.json()["proof"]


def transition(client, organization, action, proof="", operation=None):
    return client.post(
        detail(organization) + "transitions/",
        {"transition": action, "operation_id": str(operation or uuid4())},
        format="json", HTTP_X_RECENT_AUTHENTICATION=proof,
    )


def test_default_scope_and_precedence():
    client = APIClient()
    response = client.get(PUBLIC)
    assert_private(response)
    assert response.json() == {"is_enabled": False}
    assert client.post(REGISTER, {}, format="json").status_code == 403

    primary = Organization.objects.create(name="Primary")
    foreign = Organization.objects.create(name="Another Organization")
    CIAMConfiguration.objects.create(organization=foreign, is_enabled=True)
    associate_primary_organization(primary)
    assert client.get(PUBLIC).json() == {"is_enabled": False}
    assert not CIAMConfiguration.objects.filter(organization=primary).exists()
    CIAMConfiguration.objects.create(organization=primary, is_enabled=True)
    assert client.get(PUBLIC).json() == {"is_enabled": True}

    primary.status = Organization.STATUS_INACTIVE
    primary.save(update_fields=["status"])
    assert client.get(PUBLIC).json() == {"is_enabled": False}
    assert client.post(REGISTER, {}, format="json").status_code == 403


def test_pending_installation_cannot_expose_customer_identity():
    initialize(inputs(), OWNER_PASSWORD)
    CIAMConfiguration.objects.create(organization=Organization.objects.get(), is_enabled=True)
    client = APIClient()
    assert client.get(PUBLIC).json() == {"is_enabled": False}
    assert client.post(REGISTER, {}, format="json").status_code == 403


@pytest.mark.parametrize("commerce_state", [DISABLED, ENABLED, SHOWN])
def test_persists_and_audits_transitions_independent_of_commerce(operator_context, commerce_state):
    organization, user, client = operator_context
    seed_state(organization, commerce_state)
    commerce = ProductCommerceConfiguration.objects.get(organization=organization)
    original_public = client.get("/api/installation/description/").json()
    original_products_status = client.get("/api/products/").status_code

    response = client.get(detail(organization))
    assert_private(response)
    assert response.json()["state"] == {"configured": False, "is_enabled": False}
    assert [action["transition"] for action in response.json()["actions"]] == ["enable"]
    assert client.get(capabilities_url(organization)).json()["capabilities"][1] == {
        key: value for key, value in response.json().items() if key != "organization_id"
    }
    assert not CIAMConfiguration.objects.exists()
    proof = recent_authentication(client, organization)
    operation = uuid4()
    enabled = transition(client, organization, "enable", proof, operation)
    assert enabled.status_code == 200
    assert enabled.json()["resulting_state"] == {"configured": True, "is_enabled": True}
    assert CIAMConfiguration.objects.get(organization=organization).is_enabled
    assert client.get(PUBLIC).json() == {"is_enabled": True}
    assert transition(client, organization, "enable", proof).status_code == 409
    assert transition(client, organization, "disable", proof, operation).json()["code"] == "operation_id_conflict"

    disabled = transition(client, organization, "disable", proof)
    assert disabled.status_code == 200
    assert disabled.json()["resulting_state"] == {"configured": True, "is_enabled": False}
    assert not CIAMConfiguration.objects.get(organization=organization).is_enabled
    assert client.get(PUBLIC).json() == {"is_enabled": False}
    assert transition(client, organization, "enable", proof, operation).json() == enabled.json()
    assert not CIAMConfiguration.objects.get(organization=organization).is_enabled

    events = OrganizationAuditEvent.objects.order_by("created_at")
    assert len(events) == 2
    assert events[0].actor == user
    assert events[0].organization == organization
    assert events[0].action == "ciam.configuration.updated"
    assert events[0].target_type == "ciam_configuration"
    assert events[0].operation_id == operation
    assert events[0].before_state == {"configured": False, "is_enabled": False}
    assert events[0].after_state == {"transition": "enable", "configured": True, "is_enabled": True}
    assert events[1].before_state == {"configured": True, "is_enabled": True}
    assert events[1].after_state == {"transition": "disable", "configured": True, "is_enabled": False}
    commerce.refresh_from_db()
    assert (commerce.is_enabled, commerce.is_publicly_shown) == (
        commerce_state.is_enabled, commerce_state.is_publicly_shown,
    )
    assert client.get("/api/installation/description/").json() == original_public
    assert client.get("/api/products/").status_code == original_products_status


def test_configuration_permissions_proof_scope_and_audit_rollback(operator_context, monkeypatch):
    organization, _, client = operator_context
    staff = verified_user("ciam-staff")
    membership(organization, staff, OrganizationMembership.ROLE_STAFF)
    staff_client = authenticated_client(staff)
    assert APIClient().get(detail(organization)).status_code == 401
    assert staff_client.get(detail(organization)).status_code == 403
    assert transition(staff_client, organization, "enable").status_code == 403
    product_proof = recent_authentication(client, organization, RECENT_AUTHENTICATION_PURPOSE)
    assert transition(client, organization, "enable", product_proof).json()["code"] == "recent_authentication_required"
    assert transition(client, organization, "enable").json()["code"] == "recent_authentication_required"

    def fail_audit(**kwargs):
        raise IntegrityError("audit unavailable")

    monkeypatch.setattr(ciam, "append_audit_event", fail_audit)
    proof = recent_authentication(client, organization)
    assert transition(client, organization, "enable", proof).status_code == 500
    assert not CIAMConfiguration.objects.exists()


def test_disabling_pauses_self_registration_and_preserves_operator_and_customer_sessions(operator_context):
    organization, _, operator = operator_context
    anonymous = APIClient()
    payload = registration_payload()
    response = anonymous.post(REGISTER, payload, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "customer_registration_unavailable"
    assert not get_user_model().objects.filter(username=payload["username"]).exists()
    assert not mail.outbox

    proof = recent_authentication(operator, organization)
    assert transition(operator, organization, "enable", proof).status_code == 200
    assert anonymous.post(REGISTER, payload, format="json").status_code == 201
    assert len(mail.outbox) == 1

    def login(client, username, password):
        response = client.post("/api/auth/token/", {"username": username, "password": password}, format="json")
        assert response.status_code == 200
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")

    customer = APIClient()
    login(customer, payload["username"], payload["password"])
    assert transition(operator, organization, "disable", proof).status_code == 200
    assert anonymous.post(REGISTER, registration_payload(username="another"), format="json").status_code == 403
    assert len(mail.outbox) == 1
    assert get_user_model().objects.get(username=payload["username"]).check_password(payload["password"])
    assert customer.get("/api/auth/me/").status_code == 200
    assert customer.get(ACCESS).status_code == 403

    management = APIClient()
    login(management, "ciam-owner", OPERATOR_PASSWORD)
    assert management.get(ACCESS).json()["organizations"][0]["role"] == "owner"
    assert management.get(detail(organization)).json()["state"]["is_enabled"] is False
    assert management.post("/api/auth/refresh/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_upgrade_enables_existing_organizations_only():
    previous = ("organizations", "0005_installationbootstrap_firstownerinvitation")
    current = ("organizations", "0006_ciam_configuration")
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate([previous])
    try:
        old_apps = executor.loader.project_state([previous]).apps
        existing = old_apps.get_model("organizations", "Organization").objects.create(name="Existing storefront")
        old_apps.get_model("organizations", "InstallationConfiguration").objects.create(primary_organization=existing)

        MigrationExecutor(connection).migrate([current])
        assert CIAMConfiguration.objects.get(organization_id=existing.pk).is_enabled
        MigrationExecutor(connection).migrate(latest)
        assert APIClient().get(PUBLIC).json() == {"is_enabled": True}
        fresh = Organization.objects.create(name="New Organization")
        assert not CIAMConfiguration.objects.filter(organization=fresh).exists()
        assert not OrganizationAuditEvent.objects.exists()
    finally:
        MigrationExecutor(connection).migrate(latest)
