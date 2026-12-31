from datetime import timedelta

import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from organizations.installation import associate_primary_organization
from organizations.models import Organization, OrganizationMembership
from organizations.permissions import permissions_for_role
from tests.test_organization_membership import membership, verified_user
from tests.test_operator_reauthentication import authenticated_client

pytestmark = pytest.mark.django_db
ENDPOINT = "/api/operator/access-context/"
DENIAL = {
    "code": "operator_not_authorized",
    "detail": "Operator authorization failed.",
}


def test_access_context_only_returns_authorized_organizations_in_order():
    owner = verified_user("operator-owner")
    first = Organization.objects.create(name="Zeta")
    second = Organization.objects.create(name="Alpha")
    private = Organization.objects.create(name="Private storefront")
    inactive = Organization.objects.create(name="Inactive", status=Organization.STATUS_INACTIVE)
    other_owner = verified_user("other-owner")
    membership(second, other_owner, OrganizationMembership.ROLE_OWNER)
    membership(private, other_owner, OrganizationMembership.ROLE_OWNER)
    membership(inactive, owner, OrganizationMembership.ROLE_OWNER)
    membership(second, owner, OrganizationMembership.ROLE_ADMINISTRATOR)
    membership(first, owner, OrganizationMembership.ROLE_OWNER)

    client = APIClient()
    login = client.post(
        "/api/auth/token/", {"username": owner.email, "password": "password-for-tests"}, format="json"
    )
    assert login.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}")

    for storefront in (None, private):
        if storefront is not None:
            associate_primary_organization(storefront)
        result = client.get(ENDPOINT)
        assert result.status_code == 200
        assert {"no-store", "private"} <= set(result["Cache-Control"].split(", "))
        assert result.json() == {
            "organizations": [
                {
                    "id": org.pk,
                    "name": org.name,
                    "status": "active",
                    "role": role,
                    "permissions": sorted(permissions_for_role(role)),
                    "areas": ["contacts", "invoicing", "capabilities", "organization"],
                }
                for org, role in ((first, "owner"), (second, "administrator"))
            ]
        }

    assert set(client.get("/api/auth/me/").json()) == {
        "id", "username", "email", "first_name", "last_name", "phone",
        "email_verified", "email_verified_at",
    }


@pytest.mark.parametrize("role", ["manager", "staff"])
def test_manager_and_staff_receive_contacts_and_organization_areas(role):
    org = Organization.objects.create(name="Managed")
    owner = verified_user("area-owner")
    user = verified_user("area-member")
    membership(org, owner, OrganizationMembership.ROLE_OWNER)
    membership(org, user, role)

    result = authenticated_client(user).get(ENDPOINT)

    assert result.status_code == 200
    assert result.json()["organizations"][0]["areas"] == ["contacts", "invoicing", "organization"]
    assert result.json()["organizations"][0]["permissions"] == sorted(permissions_for_role(role))


@pytest.mark.parametrize("credential", ["missing", "invalid", "expired", "inactive"])
def test_unauthenticated_requests_return_jwt_401(credential):
    client = APIClient()
    if credential == "invalid":
        client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
    elif credential in {"expired", "inactive"}:
        user = verified_user("jwt-operator")
        token = AccessToken.for_user(user)
        if credential == "expired":
            token.set_exp(lifetime=timedelta(seconds=-1))
        else:
            user.is_active = False
            user.save(update_fields=["is_active"])
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    response = client.get(ENDPOINT)
    assert response.status_code == 401
    assert response["WWW-Authenticate"].startswith("Bearer ")


@pytest.mark.parametrize(
    "case",
    ["absent", "staff_flag", "superuser", "suspended", "revoked", "ownerless",
     "inactive_owner", "inactive_org", "unverified", "stale_generation"],
)
def test_denied_operator_policy_does_not_expose_organization_details(case):
    user = verified_user("denied-operator", superuser=case == "superuser")
    user.is_staff = case == "staff_flag"
    user.save(update_fields=["is_staff"])
    org = Organization.objects.create(
        name="Do not disclose",
        status=Organization.STATUS_INACTIVE if case == "inactive_org" else Organization.STATUS_ACTIVE,
    )
    if case != "ownerless":
        owner = verified_user("denial-org-owner", active=case != "inactive_owner")
        membership(org, owner, OrganizationMembership.ROLE_OWNER)
    if case not in {"absent", "staff_flag", "superuser"}:
        membership(org, user, status=case if case in {"suspended", "revoked"} else "active")
    if case == "unverified":
        user.email = "changed@example.com"
        user.save(update_fields=["email"])

    client = authenticated_client(user, generation=1 if case == "stale_generation" else None)
    assert client.get("/api/auth/me/").status_code == 200
    response = client.get(ENDPOINT)
    assert response.status_code == 403
    assert response.json() == DENIAL
