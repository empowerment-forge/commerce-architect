import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from accounts.models import AccountSecurityState
from organizations.installation import associate_primary_organization
from organizations.models import CIAMConfiguration, Organization, OrganizationMembership
from tests.test_organization_membership import membership, verified_user

pytestmark = pytest.mark.django_db
MANAGEMENT = "/api/operator/sign-in/"
PUBLIC = "/api/auth/token/"
CONTEXT = "/api/operator/access-context/"
REFRESH = "/api/auth/refresh/"
LOGOUT = "/api/auth/logout/"
PASSWORD = "password-for-tests"
DENIAL = {
    "code": "management_sign_in_denied",
    "detail": "Unable to sign in to Management with these credentials.",
}


def sign_in(client, username, password=PASSWORD, path=MANAGEMENT):
    return client.post(path, {"username": username, "password": password}, format="json")


def assert_denied(response):
    assert response.status_code == 403
    assert response.json() == DENIAL
    assert "no-store" in response["Cache-Control"]
    assert not response.cookies


@pytest.fixture
def shop():
    organization = Organization.objects.create(name="Management sign-in")
    associate_primary_organization(organization)
    owner = verified_user("owner")
    membership(organization, owner, OrganizationMembership.ROLE_OWNER)
    return organization, owner


@pytest.mark.parametrize("enabled", [False, True])
def test_management_denial_and_retry_preserve_public_sign_in(shop, enabled):
    organization, owner = shop
    CIAMConfiguration.objects.create(organization=organization, is_enabled=enabled)
    customer = verified_user("ordinary-customer")
    client = APIClient()

    assert_denied(sign_in(client, customer.email))
    assert_denied(sign_in(client, owner.username, "incorrect"))
    assert "refresh_token" not in client.cookies
    assert not OutstandingToken.objects.exists()
    assert not AccountSecurityState.objects.exists()
    assert client.post(REFRESH).status_code == 401

    response = sign_in(client, owner.email)
    assert response.status_code == 200
    assert set(response.json()) == {"access"}
    assert response.cookies["refresh_token"]["httponly"]
    access = response.json()["access"]
    assert client.get(CONTEXT, HTTP_AUTHORIZATION=f"Bearer {access}").status_code == 200

    public = APIClient()
    customer_access = sign_in(public, customer.username, path=PUBLIC)
    assert customer_access.status_code == 200
    assert customer_access.cookies["refresh_token"]["httponly"]
    assert public.get(
        CONTEXT, HTTP_AUTHORIZATION=f"Bearer {customer_access.json()['access']}",
    ).status_code == 403
    assert public.post(REFRESH).status_code == 200
    assert public.post(LOGOUT).cookies["refresh_token"]["max-age"] == 0
    assert public.post(REFRESH).status_code == 401
    assert sign_in(public, owner.username).status_code == 200


@pytest.mark.parametrize("scenario", ["inactive", "unverified", "suspended", "inactive_org", "no_active_owner", "superuser"])
def test_ineligible_accounts_share_the_management_denial(shop, scenario):
    organization, owner = shop
    if scenario == "unverified":
        user = get_user_model().objects.create_user("unverified", password=PASSWORD)
    else:
        user = verified_user("candidate", active=scenario != "inactive", superuser=scenario == "superuser")
    if scenario != "superuser":
        record = membership(organization, user, OrganizationMembership.ROLE_STAFF)
        if scenario == "suspended":
            OrganizationMembership.objects.filter(pk=record.pk).update(status=OrganizationMembership.STATUS_SUSPENDED)
    if scenario == "inactive_org":
        Organization.objects.filter(pk=organization.pk).update(status=Organization.STATUS_INACTIVE)
    if scenario == "no_active_owner":
        get_user_model().objects.filter(pk=owner.pk).update(is_active=False)

    client = APIClient()
    assert_denied(sign_in(client, user.username))
    assert_denied(sign_in(client, "unknown"))
    assert not OutstandingToken.objects.exists()
