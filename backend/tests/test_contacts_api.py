from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from contacts.models import Contact, ContactAddress, ContactEmail, ContactPhone
from organizations.models import Organization, OrganizationAuditEvent
from tests.test_operator_reauthentication import authenticated_client
from tests.test_organization_membership import membership, verified_user
from tests.test_product_commerce_capability import operator, run_in_parallel


pytestmark = pytest.mark.django_db
DENIED = {"code": "operator_not_authorized", "detail": "Operator authorization failed."}
MISSING = {"code": "contact_not_found", "detail": "Contact was not found."}


def route(org):
    return f"/api/operator/organizations/{org.pk}/contacts/"


@pytest.fixture
def scope():
    org, request = operator("contacts-owner")
    return org, authenticated_client(request.user)


def assert_private(response, status):
    assert response.status_code == status, response.content
    assert set(response["Cache-Control"].split(", ")) == {"private", "no-store"}


@pytest.mark.parametrize("role", ["owner", "administrator", "manager", "staff"])
def test_role_crud_and_redacted_audit(role):
    org, request = operator("contacts-role", role=role)
    if role != "owner":
        membership(org, verified_user("contacts-role-owner"), "owner")
    client = authenticated_client(request.user)
    root = route(org)
    result = client.post(root, {
        "first_name": "  Önna  ", "last_name": " Smith ", "company_name": " Private business ",
        "phone_numbers": [{"label": "mobile", "value": " +1 (234) 555-6789 "}, {"value": "456"}],
        "email_addresses": [{"value": " private@example.com "}, {"label": "work", "value": "work@example.com"}],
        "postal_addresses": [{"line1": " Apartment A "}, {"label": "work", "line1": " Main Street ", "country": "France"}],
        "notes": " secret\nmultiline ",
        "preferred_contact_method": "text",
    }, format="json")
    assert_private(result, 201)
    created = result.json()
    assert created["display_name"] == "Önna Smith"
    assert created["notes"] == " secret\nmultiline "
    assert created["company_name"] == "Private business"
    assert created["phone_numbers"] == [{"label": "mobile", "value": "+1 (234) 555-6789"}, {"label": "other", "value": "456"}]
    assert [entry["value"] for entry in created["email_addresses"]] == ["private@example.com", "work@example.com"]
    assert [entry["line1"] for entry in created["postal_addresses"]] == ["Apartment A", "Main Street"]
    assert created["created_at"].endswith("Z")
    assert ContactPhone.objects.first().digits == "12345556789"
    detail = root + created["id"] + "/"
    assert client.get(detail).json() == created
    result = client.patch(detail, {
        "first_name": "", "last_name": "", "phone_numbers": [],
        "preferred_contact_method": "email", "notes": "",
        "postal_addresses": [{"line1": " Main Street ", "country": "France"}, {"line1": "Apartment A"}],
    }, format="json")
    assert_private(result, 200)
    assert result.json()["display_name"] == "Private business"
    assert result.json()["email_addresses"] == created["email_addresses"]
    assert [entry["line1"] for entry in result.json()["postal_addresses"]] == ["Main Street", "Apartment A"]
    assert client.patch(detail, {"notes": ""}, format="json").status_code == 200
    assert OrganizationAuditEvent.objects.filter(target_type="contact").count() == 2

    response = client.delete(detail)
    if role == "staff":
        assert_private(response, 403)
        assert response.json() == DENIED
        assert client.get(detail).status_code == 200
        assert OrganizationAuditEvent.objects.filter(action="contacts.contact.deleted").count() == 0
    else:
        assert_private(response, 204)
        assert response.content == b""
        assert client.get(root).json()["results"] == []
        assert client.post(root + "search/", {"query": "private"}, format="json").json()["results"] == []
        for method in (client.get, client.delete):
            missing = method(detail)
            assert_private(missing, 404)
            assert missing.json() == MISSING
        assert not ContactEmail.objects.exists()
        assert not ContactPhone.objects.exists()
        assert not ContactAddress.objects.exists()
        assert OrganizationAuditEvent.objects.filter(action="contacts.contact.deleted").count() == 1

    for event in OrganizationAuditEvent.objects.filter(target_type="contact"):
        assert event.before_state == event.after_state == {}
        assert event.reason == ""
        assert event.actor_id == request.user.pk
        assert event.organization_id == org.pk
        assert event.target_identifier == created["id"]


def test_scope_for_every_action_and_foreign_uuid(scope):
    org, client = scope
    other, request = operator("contacts-private-org")
    other_client = authenticated_client(request.user)
    foreign = other_client.post(route(other), {"company_name": "Private company"}, format="json").json()
    root = route(org)
    detail = root + foreign["id"] + "/"
    random_detail = root + str(uuid4()) + "/"
    assert client.get(root).json() == {"results": [], "page": 1, "has_more": False}
    assert client.post(root + "search/", {"query": "Private"}, format="json").json()["results"] == []
    for method, kwargs in [(client.get, {}), (client.delete, {}),
                           (client.patch, {"data": {"notes": "new"}, "format": "json"})]:
        for url in (detail, random_detail):
            response = method(url, **kwargs)
            assert_private(response, 404)
            assert response.json() == MISSING
        response = method(route(other) + foreign["id"] + "/", **kwargs)
        assert_private(response, 403)
        assert response.json() == DENIED
    for suffix in ("", "search/"):
        result = client.post(route(other) + suffix, {"unknown": "private"}, format="json")
        assert_private(result, 403)
    assert client.post(root, {"first_name": "Name", "organization": other.pk}, format="json").status_code == 400
    assert other_client.get(route(other) + foreign["id"] + "/").json() == foreign
    assert OrganizationAuditEvent.objects.filter(target_type="contact").count() == 1


@pytest.mark.parametrize("case", [
    "absent", "suspended", "revoked", "ownerless", "inactive_owner", "inactive_org",
    "unverified", "stale_generation", "privilege_flags", "inactive_user",
])
def test_live_policy_precedes_contact_or_payload_access(case):
    org = Organization.objects.create(name="Contacts policy", status="inactive" if case == "inactive_org" else "active")
    user = verified_user("contacts-policy-user", active=case != "inactive_user", superuser=case == "privilege_flags")
    if case == "privilege_flags":
        user.is_staff = True
        user.save(update_fields=["is_staff"])
    if case != "ownerless":
        membership(org, verified_user("policy-owner", active=case != "inactive_owner"), "owner")
    if case not in {"absent", "privilege_flags"}:
        membership(org, user, "manager", case if case in {"suspended", "revoked"} else "active")
    client = authenticated_client(user, generation=1 if case == "stale_generation" else None)
    if case == "unverified":
        user.email = "current-unverified@example.com"
        user.save(update_fields=["email"])
    contact = Contact.objects.create(organization=org, first_name="Hidden")
    root = route(org)
    detail = root + f"{contact.pk}/"
    responses = [
        client.get(root), client.post(root + "search/", {"query": []}, format="json"),
        client.post(root, {"first_name": []}, format="json"), client.get(detail),
        client.patch(detail, {"notes": []}, format="json"), client.delete(detail),
    ]
    for response in responses:
        assert_private(response, 401 if case == "inactive_user" else 403)
        if case != "inactive_user":
            assert response.json() == DENIED
    assert Contact.objects.filter(pk=contact.pk, notes="").exists()
    assert not OrganizationAuditEvent.objects.filter(target_type="contact").exists()


@pytest.mark.parametrize("credential", ["missing", "invalid", "expired"])
def test_private_jwt_errors(scope, credential):
    org, _ = scope
    client = APIClient()
    if credential != "missing":
        token = "invalid"
        if credential == "expired":
            token = AccessToken.for_user(verified_user("expired-contact"))
            token.set_exp(lifetime=timedelta(seconds=-1))
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = client.get(route(org))
    assert_private(response, 401)
    assert response["WWW-Authenticate"].startswith("Bearer ")


@pytest.mark.parametrize("data,field", [
    ({}, "first_name"), ({"first_name": " \u00a0 "}, "first_name"),
    ({"first_name": "x" * 256}, "first_name"), ({"notes": "x" * 2001}, "notes"),
    ({"first_name": None}, "first_name"), ({"company_name": 128}, "company_name"),
    ({"id": "PII"}, "non_field_errors"), ({"phone_numbers": [{}]}, "phone_numbers"),
    ({"phone_numbers": [{"value": 123}]}, "phone_numbers"), ({"phone_numbers": [{"value": "1+23"}]}, "phone_numbers"),
    ({"phone_numbers": [{"value": "123", "label": ["PII"]}]}, "phone_numbers"),
    ({"email_addresses": [{"value": "PII", "label": "mobile"}]}, "email_addresses"),
    ({"email_addresses": [{"value": "PII"}]}, "email_addresses"), ({"postal_addresses": [{}]}, "postal_addresses"),
    ({"postal_addresses": [{"line1": "  "}]}, "postal_addresses"),
    ({"phone_numbers": [{"value": "123"}] * 21}, "phone_numbers"),
    ({"first_name": "Valid", "preferred_contact_method": "voice"}, "preferred_contact_method"),
])
def test_validation_redacts_input(scope, data, field):
    org, client = scope
    if not {"first_name", "company_name"}.intersection(data) and field != "first_name":
        data = {"first_name": "Valid", **data}
    response = client.post(route(org), data, format="json")
    assert_private(response, 400)
    assert response.json()["code"] == "invalid_request"
    assert field in response.json()["errors"]
    assert b"PII" not in response.content
    assert not Contact.objects.exists()
    assert not OrganizationAuditEvent.objects.filter(target_type="contact").exists()


def test_preference_and_invalid_patch_leave_contact_intact(scope):
    org, client = scope
    root = route(org)
    created = client.post(root, {
        "company_name": "Example", "preferred_contact_method": "email", "email_addresses": [{"value": "user@example.com"}],
    }, format="json").json()
    detail = root + created["id"] + "/"
    for payload in ({}, {"company_name": ""}, {"email_addresses": []},
                    {"organization_id": org.pk}, {"phone_numbers": [{"position": 9}]}):
        response = client.patch(detail, payload, format="json")
        assert_private(response, 400)
    assert client.get(detail).json() == created
    cleared = client.patch(detail, {"preferred_contact_method": "unspecified", "email_addresses": []}, format="json")
    assert cleared.json()["email_addresses"] == []


def test_search_pagination_contract_and_literal_matches(scope):
    org, client = scope
    root = route(org)
    Contact.objects.bulk_create([Contact(organization=org, first_name=f"Customer {i:02}") for i in range(50)])
    created = client.post(root, {
        "first_name": " aLIce ", "last_name": "Zed", "company_name": "Boat_%",
        "phone_numbers": [{"value": "+1 (234) 567-8901"}, {"value": "234.567"}],
        "email_addresses": [{"value": "Dispatch@example.com"}],
    }, format="json").json()
    for query in (" aLiCE Ze ", "BOAT_", "%", "(234) 567", "DISPATCH@"):
        result = client.post(root + "search/", {"query": query}, format="json")
        assert_private(result, 200)
        assert [row["id"] for row in result.json()["results"]] == [created["id"]]
        assert set(result.json()["results"][0]) == {"id", "display_name", "first_name", "last_name", "company_name"}
    for query in ("B_AT", "BoatZ", "234x567", "no match"):
        assert client.post(root + "search/", {"query": query}, format="json").json()["results"] == []
    first = client.get(root).json()
    assert first["results"][0]["display_name"] == "aLIce Zed"
    assert first["has_more"] and len(first["results"]) == 50
    second = client.post(root + "search/", {"query": " ", "page": 2}, format="json").json()
    assert second == client.get(root + "?page=2").json()
    assert second["results"][0]["display_name"] == "Customer 49"
    assert client.get(root + "?page=2147483647").json() == {"results": [], "page": 2147483647, "has_more": False}


def test_error_semantics(scope):
    org, client = scope
    root = route(org)
    for query in ("?q=private", "?page=1&page=2", "?page=0", "?page=1.0", "?page=2147483648"):
        assert_private(client.get(root + query), 400)
    for body in ({}, {"query": "x", "page": True}, {"query": "x", "page": "1"}, {"query": "x" * 256}, {"query": None}):
        assert_private(client.post(root + "search/", body, format="json"), 400)
    assert_private(client.generic("POST", root, b"{bad", content_type="application/json"), 400)
    assert_private(client.post(root, {"company_name": "Test"}), 415)
    assert_private(client.put(root, {}, format="json"), 405)
    created = client.post(root, {"company_name": "Test"}, format="json").json()
    url = root + created["id"] + "/"
    assert_private(client.delete(url, {"body": "bad"}, format="json"), 400)
    assert_private(client.delete(url + "?page=1"), 400)
    assert client.get(url).status_code == 200


def test_db_constraints_and_contact_ownership(scope):
    org, _ = scope
    other = Organization.objects.create(name="Other")
    for fields in ({"first_name": " \u00a0 "}, {"first_name": "Valid", "preferred_contact_method": "fax"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Contact.objects.create(organization=org, **fields)
    row = Contact.objects.create(organization=org, first_name="Valid")
    ContactPhone.objects.create(contact=row, label="work", value="123", digits="123", position=0)
    for invalid in ({"organization_id": other.pk}, {"id": uuid4()}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Contact.objects.filter(pk=row.pk).update(**invalid)
    with pytest.raises(ProtectedError):
        org.delete()
    for position, label, digits in ((0, "work", "123"), (-1, "work", "123"), (1, "fax", "123"), (1, "work", "12-3")):
        with pytest.raises(IntegrityError), transaction.atomic():
            ContactPhone.objects.create(contact=row, value="123", digits=digits, label=label, position=position)
    with pytest.raises(IntegrityError), transaction.atomic():
        ContactEmail.objects.create(contact=row, value="a@example.com", label="mobile", position=0)
    with pytest.raises(IntegrityError), transaction.atomic():
        ContactAddress.objects.create(contact=row, line1="  ", position=0)


@pytest.mark.parametrize("failure", ["child", "audit_update", "audit_delete", "delete"])
def test_transaction_rolls_back_on_write_failure(scope, monkeypatch, failure):
    org, client = scope
    created = client.post(route(org), {"first_name": "Original", "phone_numbers": [{"value": "123"}]}, format="json").json()
    url = route(org) + created["id"] + "/"

    def fail(*args, **kwargs):
        raise IntegrityError("private contact values")

    if failure == "child":
        # The existing child is removed before the replacement insert fails.
        monkeypatch.setattr("django.db.models.query.QuerySet.bulk_create", fail)
    elif failure == "delete":
        delete = Contact.delete

        def fail_after_delete(instance):
            delete(instance)
            fail()

        monkeypatch.setattr(Contact, "delete", fail_after_delete)
    else:
        monkeypatch.setattr("contacts.services.append_audit_event", fail)

    response = client.delete(url) if failure.endswith("delete") else client.patch(
        url, {"first_name": "Changed", "phone_numbers": [{"value": "456"}]}, format="json",
    )
    assert_private(response, 500)
    assert b"private contact values" not in response.content
    assert client.get(url).json() == created
    assert OrganizationAuditEvent.objects.filter(target_type="contact").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_disjoint_patches_preserve_both_changes():
    org, owner = operator("contacts-concurrent-owner")
    _, manager = operator("contacts-concurrent-manager", organization=org, role="manager")
    first = authenticated_client(owner.user)
    second = authenticated_client(manager.user)
    created = first.post(route(org), {"first_name": "Original"}, format="json").json()
    url = route(org) + created["id"] + "/"
    responses = run_in_parallel(
        lambda: first.patch(url, {"first_name": "Updated"}, format="json"),
        lambda: second.patch(url, {"notes": "Concurrent note"}, format="json"),
    )
    assert [response.status_code for response in responses] == [200, 200]
    saved = first.get(url).json()
    assert saved["first_name"] == "Updated"
    assert saved["notes"] == "Concurrent note"


@pytest.mark.parametrize("permission", ["contacts.view", "contacts.edit", "contacts.delete"])
def test_each_action_requires_exact_grants(scope, monkeypatch, permission):
    org, client = scope
    root = route(org)
    created = client.post(root, {"company_name": "Contact"}, format="json").json()
    detail = root + created["id"] + "/"
    grants = {"organization.view", "contacts.view", "contacts.edit", "contacts.delete"} - {permission}
    monkeypatch.setattr("organizations.authorization.permissions_for_role", lambda _: grants)
    if permission in {"contacts.view", "contacts.edit"}:
        assert client.post(root, {}, format="json").json() == DENIED
        assert client.patch(detail, {}, format="json").json() == DENIED
    if permission in {"contacts.view", "contacts.delete"}:
        assert client.delete(detail).json() == DENIED
    if permission == "contacts.view":
        assert client.get(root).json() == DENIED
        assert client.get(detail).json() == DENIED
        assert client.post(root + "search/", {}, format="json").json() == DENIED
        assert "contacts" not in client.get("/api/operator/access-context/").json()["organizations"][0]["areas"]
    assert OrganizationAuditEvent.objects.filter(target_type="contact").count() == 1
