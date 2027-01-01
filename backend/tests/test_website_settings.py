import pytest
from rest_framework.test import APIClient

from organizations.installation import associate_primary_organization
from organizations.models import OrganizationAuditEvent, OrganizationMembership
from tests.test_invoicing_api import add_operator, create
from tests.test_operator_reauthentication import authenticated_client
from tests.test_product_commerce_capability import operator
from tests.test_storefront_api import DEFAULT_HEADER, DESCRIPTION


pytestmark = pytest.mark.django_db


def settings_path(organization):
    return f"/api/operator/organizations/{organization.pk}/website-settings/"


def test_primary_website_settings_persist_and_keep_organization_identity():
    organization, request = operator("website-owner")
    associate_primary_organization(organization)
    owner = authenticated_client(request.user)
    administrator = add_operator(organization, "website-administrator", "administrator")
    public = APIClient()
    path = settings_path(organization)
    assert owner.get(path).json() == DEFAULT_HEADER
    assert owner.get("/api/operator/access-context/").json()["organizations"][0]["website_settings_available"]
    assert public.get(DESCRIPTION).json() == {"sections": [], **DEFAULT_HEADER}
    custom = {"website_title": "<Harbor> & Sons", "website_description": "Supplies & service"}
    saved = administrator.put(path, {key: f" {value} " for key, value in custom.items()}, format="json")
    assert saved.status_code == 200
    assert saved.json() == custom
    assert owner.get(path).json() == custom
    assert public.get(DESCRIPTION).json() == {"sections": [], **custom}
    assert public.get("/api/storefront/description/").json() == {"sections": []}
    assert public.get("/api/installation/customer-identity/").json() == {"is_enabled": False}
    assert owner.get("/api/operator/access-context/").json()["organizations"][0]["name"] == organization.name
    _, draft = create(owner, organization, {})
    assert draft["letterhead"]["business_name"] == organization.name

    for update, field in [
        ({"website_title": " "}, "website_title"),
        ({"website_title": "x" * 121}, "website_title"),
        ({"website_title": 123}, "website_title"),
        ({**custom, "website_description": "x" * 301}, "website_description"),
    ]:
        invalid = owner.put(path, update, format="json")
        assert invalid.status_code == 400 and field in invalid.json()
        assert owner.get(path).json() == custom

    event = OrganizationAuditEvent.objects.get(action="organization.settings.updated")
    assert event.before_state == DEFAULT_HEADER and event.after_state == custom
    assert str(event.actor) == "website-administrator"

    cleared = owner.put(path, {**custom, "website_description": "  "}, format="json")
    assert cleared.json() == {**custom, "website_description": ""}
    assert public.get(DESCRIPTION).json()["website_description"] == ""


def test_website_settings_enforce_live_policy_and_primary_scope():
    organization, request = operator("website-owner")
    foreign, foreign_request = operator("website-other-owner")
    associate_primary_organization(organization)
    owner = authenticated_client(request.user)
    foreign_owner = authenticated_client(foreign_request.user)
    staff = add_operator(organization, "website-staff", "staff")
    manager = add_operator(organization, "website-manager", "manager")
    administrator = add_operator(organization, "website-revoked", "administrator")
    OrganizationMembership.objects.filter(organization=organization, user__username="website-revoked").update(
        status=OrganizationMembership.STATUS_REVOKED,
    )
    path = settings_path(organization)
    for client, target, status in [
        (APIClient(), path, 401), (staff, path, 403), (manager, path, 403),
        (administrator, path, 403), (foreign_owner, path, 403),
        (foreign_owner, settings_path(foreign), 403), (owner, settings_path(foreign), 403),
    ]:
        assert client.get(target).status_code == status
        assert client.put(target, {"website_title": "Denied"}, format="json").status_code == status
    assert owner.get(path).json() == DEFAULT_HEADER
    assert not OrganizationAuditEvent.objects.filter(action="organization.settings.updated").exists()
