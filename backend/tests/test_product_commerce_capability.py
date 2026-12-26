from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from catalog import capabilities
from catalog.capabilities import (
    PRODUCT_COMMERCE,
    ProductCommerceError,
    ProductCommerceState,
    read_product_commerce_state,
    transition_product_commerce,
)
from catalog.models import CatalogOperationReceipt, Product, ProductCommerceConfiguration, ProductImage
from catalog.services import CatalogBusyError
from organizations.authorization import OperatorAuthorizationDenied
from organizations.models import Organization, OrganizationAuditEvent, OrganizationMembership
from organizations.permissions import (
    ORGANIZATION_CAPABILITIES_MANAGE,
    ORGANIZATION_CAPABILITIES_VIEW,
    PRESENTATION_MANAGE,
)
from organizations.reauthentication import RECENT_AUTHENTICATION_PURPOSE, issue_recent_authentication
from organizations.services import transition_membership
from tests.test_operator_reauthentication import authenticated_client, request_with_claims
from tests.test_organization_membership import membership, verified_user

pytestmark = pytest.mark.django_db

ABSENT = ProductCommerceState(False, False, False)
DISABLED = ProductCommerceState(True, False, False)
ENABLED = ProductCommerceState(True, True, False)
SHOWN = ProductCommerceState(True, True, True)


def operator(name, *, organization=None, role="owner"):
    if organization is None:
        organization = Organization.objects.create(name=name)
    user = verified_user(name)
    membership(organization, user, role)
    return organization, request_with_claims(user)


@pytest.fixture
def owner():
    return operator("commerce-owner")


def proof_for(request, organization, purpose=RECENT_AUTHENTICATION_PURPOSE):
    return issue_recent_authentication(
        request=request, organization_id=organization.pk, purpose=purpose,
    )


def transition_input(organization, request, action, *, operation_id=None):
    return {
        "organization_id": organization.pk,
        "request": request,
        "capability_key": PRODUCT_COMMERCE.key,
        "transition": action,
        "operation_id": operation_id if operation_id is not None else uuid4(),
        "recent_auth_proof": proof_for(request, organization),
    }


def read(organization, request):
    return read_product_commerce_state(request=request, organization_id=organization.pk)


def seed_state(organization, state):
    if state.configured:
        ProductCommerceConfiguration.objects.create(
            organization=organization,
            is_enabled=state.is_enabled,
            is_publicly_shown=state.is_publicly_shown,
        )


def test_descriptor_uses_existing_capability_and_permission_identifiers():
    assert (PRODUCT_COMMERCE.key, PRODUCT_COMMERCE.name, PRODUCT_COMMERCE.installed) == (
        "product_commerce", "Product Commerce", True,
    )
    assert PRODUCT_COMMERCE.read_permission == ORGANIZATION_CAPABILITIES_VIEW
    assert PRODUCT_COMMERCE.transition_permissions == {
        "enable": (ORGANIZATION_CAPABILITIES_MANAGE,),
        "disable": (ORGANIZATION_CAPABILITIES_MANAGE,),
        "show": (ORGANIZATION_CAPABILITIES_MANAGE, PRESENTATION_MANAGE),
        "hide": (ORGANIZATION_CAPABILITIES_MANAGE, PRESENTATION_MANAGE),
    }


def test_absent_reads_are_side_effect_free_and_distinct_from_explicitly_disabled(owner):
    organization, request = owner
    assert read(organization, request) == ABSENT
    assert read(organization, request) == ABSENT
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()

    configuration = ProductCommerceConfiguration.objects.create(organization=organization)
    assert read(organization, request) == DISABLED
    assert organization.product_commerce_configuration == configuration
    assert configuration.created_at <= configuration.updated_at


def test_configuration_constraints_apply_to_database_writes(owner):
    organization, _ = owner
    configuration = ProductCommerceConfiguration.objects.create(organization=organization)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductCommerceConfiguration.objects.create(organization=organization)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductCommerceConfiguration.objects.filter(pk=configuration.pk).update(is_publicly_shown=True)
    with pytest.raises(ProtectedError) as protected:
        organization.delete()
    assert configuration in protected.value.protected_objects


@pytest.mark.parametrize(
    "before,action,after",
    [
        (ABSENT, "enable", ENABLED),
        (ABSENT, "disable", DISABLED),
        (DISABLED, "enable", ENABLED),
        (ENABLED, "show", SHOWN),
        (ENABLED, "disable", DISABLED),
        (SHOWN, "hide", ENABLED),
        (SHOWN, "disable", DISABLED),
    ],
)
def test_valid_transitions_store_state_and_one_audit(owner, settings, before, action, after):
    organization, request = owner
    settings.STOREFRONT_ORGANIZATION_ID = organization.pk
    seed_state(organization, before)
    inputs = transition_input(organization, request, action)

    assert transition_product_commerce(**inputs) == after
    assert read(organization, request) == after
    assert ProductCommerceConfiguration.objects.count() == 1
    event = OrganizationAuditEvent.objects.get(operation_id=inputs["operation_id"])
    assert event.actor == request.user
    assert event.organization == organization
    assert (event.action, event.target_type, event.target_identifier) == (
        "product_commerce.configuration.updated",
        "product_commerce_configuration",
        str(organization.pk),
    )
    assert event.before_state == {
        "configured": before.configured,
        "is_enabled": before.is_enabled,
        "is_publicly_shown": before.is_publicly_shown,
    }
    assert event.after_state == {
        "is_enabled": after.is_enabled,
        "is_publicly_shown": after.is_publicly_shown,
        "transition": action,
    }
    assert event.reason == ""
    assert not CatalogOperationReceipt.objects.exists()


@pytest.mark.parametrize(
    "before,action",
    [
        (ABSENT, "show"), (ABSENT, "hide"),
        (DISABLED, "disable"), (DISABLED, "show"), (DISABLED, "hide"),
        (ENABLED, "enable"), (ENABLED, "hide"),
        (SHOWN, "enable"), (SHOWN, "show"),
    ],
)
def test_invalid_predecessor_never_writes(owner, before, action):
    organization, request = owner
    seed_state(organization, before)
    saved = list(ProductCommerceConfiguration.objects.values())

    with pytest.raises(ProductCommerceError) as error:
        transition_product_commerce(**transition_input(organization, request, action))
    assert error.value.code == "invalid_transition"
    assert list(ProductCommerceConfiguration.objects.values()) == saved
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.parametrize("role,first_action,expected", [
    ("owner", "enable", ENABLED),
    ("administrator", "disable", DISABLED),
])
def test_first_write_on_non_storefront_uses_actual_reauthentication_endpoint(
    owner, settings, role, first_action, expected,
):
    storefront, _ = owner
    settings.STOREFRONT_ORGANIZATION_ID = storefront.pk
    organization, request = operator("other-owner")
    if role == "administrator":
        organization, request = operator("other-admin", organization=organization, role=role)
    response = authenticated_client(request.user).post(
        "/api/auth/reauthenticate/",
        {
            "organization_id": organization.pk,
            "purpose": RECENT_AUTHENTICATION_PURPOSE,
            "password": "password-for-tests",
        },
        format="json",
    )
    assert response.status_code == 200
    inputs = transition_input(organization, request, first_action)
    inputs["recent_auth_proof"] = response.json()["proof"]
    assert transition_product_commerce(**inputs) == expected
    assert not ProductCommerceConfiguration.objects.filter(organization=storefront).exists()


@pytest.mark.parametrize(
    "case",
    [
        "other_organization", "manager", "staff", "superuser", "suspended", "revoked",
        "inactive_organization", "inactive_user", "unverified", "ownerless", "inactive_owner",
    ],
)
def test_live_policy_denies_ineligible_operators_for_reads_and_writes(owner, case):
    organization, request = owner
    if case in {"manager", "staff"}:
        _, request = operator("limited-operator", organization=organization, role=case)
    elif case == "superuser":
        request = request_with_claims(verified_user("platform-superuser", superuser=True))
    elif case == "other_organization":
        _, request = operator("foreign-operator")
    elif case in {"suspended", "revoked"}:
        _, request = operator("blocked-operator", organization=organization, role="administrator")
        transition_membership(OrganizationMembership.objects.get(user=request.user), status=case)
    elif case == "inactive_organization":
        organization.status = Organization.STATUS_INACTIVE
        organization.save(update_fields=["status"])
    elif case == "unverified":
        # The request keeps the original verified User object.
        type(request.user).objects.filter(pk=request.user.pk).update(email="changed@example.com")
    else:
        if case == "ownerless":
            organization = Organization.objects.create(name="Ownerless")
        else:
            type(request.user).objects.filter(pk=request.user.pk).update(is_active=False)
        if case != "inactive_user":
            _, request = operator("admin-without-owner", organization=organization, role="administrator")

    with pytest.raises(OperatorAuthorizationDenied):
        read(organization, request)
    with pytest.raises(OperatorAuthorizationDenied):
        transition_product_commerce(**transition_input(organization, request, "disable"))

    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.parametrize("field,value,code", [
    ("capability_key", "unknown", "unknown_capability"),
    ("transition", "initialize", "invalid_transition"),
    ("operation_id", "not-a-uuid", "invalid_operation_id"),
])
def test_invalid_command_is_side_effect_free(owner, field, value, code):
    organization, request = owner
    inputs = transition_input(organization, request, "enable")
    inputs[field] = value

    with pytest.raises(ProductCommerceError) as error:
        transition_product_commerce(**inputs)
    assert error.value.code == code
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


def test_uninstalled_capability_fails_closed(owner, monkeypatch):
    organization, request = owner
    monkeypatch.setattr(capabilities, "PRODUCT_COMMERCE", replace(PRODUCT_COMMERCE, installed=False))

    with pytest.raises(ProductCommerceError) as error:
        read(organization, request)
    assert error.value.code == "capability_unavailable"
    with pytest.raises(ProductCommerceError) as error:
        transition_product_commerce(**transition_input(organization, request, "enable"))
    assert error.value.code == "capability_unavailable"
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


def test_presentation_requires_both_existing_grants(owner, monkeypatch):
    organization, request = owner
    seed_state(organization, ENABLED)
    real_authorize = capabilities.resolve_operator_authorization

    def without_presentation(*args):
        context = real_authorize(*args)
        return replace(context, permissions=context.permissions - {PRESENTATION_MANAGE})

    monkeypatch.setattr(capabilities, "resolve_operator_authorization", without_presentation)
    with pytest.raises(OperatorAuthorizationDenied):
        transition_product_commerce(**transition_input(organization, request, "show"))
    assert read(organization, request) == ENABLED
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_live_authorization_and_proof_are_checked_inside_the_write_transaction(owner, monkeypatch):
    organization, request = owner
    real_authorize = capabilities.resolve_operator_authorization
    real_verify = capabilities.verify_recent_authentication
    checks = []

    def authorize(*args):
        assert connection.in_atomic_block
        checks.append("membership")
        return real_authorize(*args)

    def verify(**kwargs):
        assert connection.in_atomic_block
        checks.append("recent_authentication")
        return real_verify(**kwargs)

    monkeypatch.setattr(capabilities, "resolve_operator_authorization", authorize)
    monkeypatch.setattr(capabilities, "verify_recent_authentication", verify)
    assert transition_product_commerce(**transition_input(organization, request, "enable")) == ENABLED
    assert checks == ["membership", "recent_authentication"]


@pytest.mark.parametrize("case", ["missing", "invalid", "actor", "organization", "purpose", "family", "expired"])
def test_recent_auth_is_required_even_for_first_write(owner, monkeypatch, case):
    organization, request = owner
    inputs = transition_input(organization, request, "disable")

    if case in {"missing", "invalid"}:
        inputs["recent_auth_proof"] = None if case == "missing" else "invalid"
    elif case == "actor":
        _, other = operator("other-proof-actor", organization=organization, role="administrator")
        inputs["recent_auth_proof"] = proof_for(other, organization)
    elif case == "organization":
        inputs["recent_auth_proof"] = proof_for(request, Organization.objects.create(name="Other"))
    elif case == "purpose":
        inputs["recent_auth_proof"] = proof_for(request, organization, purpose="other")
    elif case == "family":
        inputs["request"] = request_with_claims(request.user, session_id="other-family")
    else:
        expired = timezone.now().timestamp() + 301
        monkeypatch.setattr("django.core.signing.time.time", lambda: expired)

    with pytest.raises(ProductCommerceError) as error:
        transition_product_commerce(**inputs)
    assert error.value.code == "recent_authentication_required"
    assert read(organization, request) == ABSENT
    assert not OrganizationAuditEvent.objects.exists()


def test_exact_replay_preserves_historical_result_and_does_not_write(owner, settings):
    organization, request = owner
    settings.STOREFRONT_ORGANIZATION_ID = organization.pk
    first = transition_input(organization, request, "enable")
    assert transition_product_commerce(**first) == ENABLED
    assert transition_product_commerce(**transition_input(organization, request, "show")) == SHOWN
    saved = ProductCommerceConfiguration.objects.values().get()

    assert transition_product_commerce(**first) == ENABLED
    assert ProductCommerceConfiguration.objects.values().get() == saved
    assert OrganizationAuditEvent.objects.count() == 2


@pytest.mark.parametrize("route", ["unset", "invalid", "inactive", "different"])
def test_show_requires_the_resolver_to_select_this_organization(owner, settings, route):
    organization, request = owner
    other = Organization.objects.create(
        name="Other storefront",
        status="inactive" if route == "inactive" else "active",
    )
    routes = {"unset": None, "invalid": "invalid", "inactive": other.pk, "different": other.pk}
    settings.STOREFRONT_ORGANIZATION_ID = routes[route]
    seed_state(organization, ENABLED)
    show = transition_input(organization, request, "show")
    saved = ProductCommerceConfiguration.objects.values().get()

    with pytest.raises(ProductCommerceError) as error:
        transition_product_commerce(**show)
    assert error.value.code == "storefront_not_configured"
    assert ProductCommerceConfiguration.objects.values().get() == saved
    assert not OrganizationAuditEvent.objects.exists()

    settings.STOREFRONT_ORGANIZATION_ID = organization.pk
    assert transition_product_commerce(**show) == SHOWN
    settings.STOREFRONT_ORGANIZATION_ID = routes[route]
    assert transition_product_commerce(**transition_input(organization, request, "hide")) == ENABLED
    saved = ProductCommerceConfiguration.objects.values().get()
    assert transition_product_commerce(**show) == SHOWN
    assert ProductCommerceConfiguration.objects.values().get() == saved
    assert OrganizationAuditEvent.objects.count() == 2


@pytest.mark.parametrize("case", ["action", "actor", "organization", "audit_target"])
def test_replay_mismatch_is_generic_and_never_applies_transition(owner, case):
    organization, request = owner
    initial = transition_input(organization, request, "enable")
    if case == "audit_target":
        from organizations.audit import append_audit_event
        append_audit_event(
            organization=organization, actor=request.user,
            action="organization.settings.updated", target_type="organization_settings",
            target_identifier=str(organization.pk), operation_id=initial["operation_id"],
        )
    else:
        transition_product_commerce(**initial)

    target, actor, action = organization, request, "enable"
    if case == "action":
        action = "show"
    elif case == "actor":
        _, actor = operator("different-actor", organization=organization, role="administrator")
    elif case == "organization":
        target = Organization.objects.create(name="Different target")
        membership(target, request.user, "owner")
    with pytest.raises(ProductCommerceError, match="^The operation ID is already in use.$") as error:
        transition_product_commerce(
            **transition_input(target, actor, action, operation_id=initial["operation_id"])
        )
    assert error.value.code == "operation_id_conflict"
    assert read(target, actor) == (ENABLED if case in {"action", "actor"} else ABSENT)
    assert OrganizationAuditEvent.objects.count() == 1


@pytest.mark.parametrize("case", ["revoked", "generation", "expired_proof"])
def test_replay_rechecks_live_authority_before_returning_state(owner, monkeypatch, case):
    organization, _ = owner
    _, request = operator("replay-admin", organization=organization, role="administrator")
    inputs = transition_input(organization, request, "enable")
    transition_product_commerce(**inputs)

    if case == "revoked":
        transition_membership(OrganizationMembership.objects.get(user=request.user), status="revoked")
    elif case == "generation":
        request.user.security_state.session_generation += 1
        request.user.security_state.save(update_fields=["session_generation"])
    else:
        expired = timezone.now().timestamp() + 301
        monkeypatch.setattr("django.core.signing.time.time", lambda: expired)

    expected = ProductCommerceError if case == "expired_proof" else OperatorAuthorizationDenied
    with pytest.raises(expected):
        transition_product_commerce(**inputs)
    assert OrganizationAuditEvent.objects.count() == 1


@pytest.mark.parametrize("existing", [False, True])
def test_audit_failure_rolls_back_configuration_and_event(owner, monkeypatch, existing):
    organization, request = owner
    if existing:
        seed_state(organization, ENABLED)
    before = list(ProductCommerceConfiguration.objects.values())
    real_append = capabilities.append_audit_event

    def append_and_fail(**kwargs):
        real_append(**kwargs)
        raise IntegrityError("unrelated audit write failure")

    monkeypatch.setattr(capabilities, "append_audit_event", append_and_fail)
    with pytest.raises(IntegrityError, match="unrelated audit write failure"):
        transition_product_commerce(**transition_input(organization, request, "disable"))
    assert list(ProductCommerceConfiguration.objects.values()) == before
    assert not OrganizationAuditEvent.objects.exists()


def test_public_catalog_response_and_rows_are_unchanged_across_states(owner, client, settings):
    organization, request = owner
    settings.STOREFRONT_ORGANIZATION_ID = organization.pk
    settings.MEDIA_PUBLIC_BASE_URL = "https://media.example"
    product = Product.objects.create(
        organization=organization, name="Existing physical product", product_type="physical",
        price="15.00", sku="PUBLIC-01", stock_quantity=3,
    )
    ProductImage.objects.create(product=product, storage_key="sha256/" + "b" * 64, sort_order=0)
    ProductImage.objects.create(
        product=product, storage_key="sha256/" + "a" * 64, is_primary=True, sort_order=1,
    )
    second = Product.objects.create(
        organization=organization, name="Second physical product", product_type="physical",
        price="23.00", sku="PUBLIC-02", stock_quantity=8,
    )
    CatalogOperationReceipt.objects.create(
        organization=organization, operation_id=uuid4(), operation_type="import",
        input_fingerprint="a" * 64,
    )
    models = (Organization, Product, ProductImage, CatalogOperationReceipt)
    before = [list(model.objects.values()) for model in models]
    baseline = client.get("/api/products/")
    assert baseline.status_code == 200
    assert {entry["name"] for entry in baseline.json()} == {product.name, second.name}
    entry = next(entry for entry in baseline.json() if entry["name"] == product.name)
    assert [image["is_primary"] for image in entry["images"]] == [True, False]

    for action in ("disable", "enable", "show", "hide", "disable"):
        transition_product_commerce(**transition_input(organization, request, action))
        response = client.get("/api/products/")
        assert (response.status_code, response.content) == (baseline.status_code, baseline.content)
    assert [list(model.objects.values()) for model in models] == before


def run_in_parallel(*commands):
    start = Barrier(len(commands))

    def execute(command):
        try:
            start.wait(timeout=5)
            return command()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        futures = [pool.submit(execute, command) for command in commands]
        return [future.result(timeout=15) for future in futures]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("first_write", [True, False])
def test_concurrent_disable_serializes_with_enable_or_show(owner, settings, first_write):
    organization, request = owner
    settings.STOREFRONT_ORGANIZATION_ID = organization.pk
    if not first_write:
        seed_state(organization, ENABLED)
    competing_action = "enable" if first_write else "show"
    competing = transition_input(organization, request, competing_action)
    disabling = transition_input(organization, request, "disable")

    def try_competing():
        try:
            return transition_product_commerce(**competing)
        except ProductCommerceError as error:
            assert error.code == "invalid_transition"
            return None

    result, disabled = run_in_parallel(try_competing, lambda: transition_product_commerce(**disabling))
    assert disabled == DISABLED
    events = list(OrganizationAuditEvent.objects.order_by("created_at"))
    assert ProductCommerceConfiguration.objects.count() == 1
    if first_write:
        assert result == ENABLED
        assert len(events) == 2
        assert events[0].before_state["configured"] is False
        assert events[1].before_state["configured"] is True
        final = ENABLED if events[-1].after_state["transition"] == "enable" else DISABLED
        assert read(organization, request) == final
    else:
        assert result in (None, SHOWN)
        assert len(events) == (1 if result is None else 2)
        assert read(organization, request) == DISABLED


@pytest.mark.django_db(transaction=True)
def test_concurrent_exact_first_write_replays_one_result(owner):
    organization, request = owner
    inputs = transition_input(organization, request, "disable")

    def write():
        return transition_product_commerce(**inputs)

    assert run_in_parallel(write, write) == [DISABLED, DISABLED]
    assert ProductCommerceConfiguration.objects.count() == 1
    assert OrganizationAuditEvent.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_cross_organization_uuid_collision_rolls_back_losing_first_write(owner, monkeypatch):
    first, first_actor = owner
    second, second_actor = operator("other-owner")
    operation_id = uuid4()
    first_inputs = transition_input(first, first_actor, "enable", operation_id=operation_id)
    second_inputs = transition_input(second, second_actor, "disable", operation_id=operation_id)
    before_audit = Barrier(2)
    real_append = capabilities.append_audit_event

    def synchronized_append(**kwargs):
        before_audit.wait(timeout=5)
        return real_append(**kwargs)

    monkeypatch.setattr(capabilities, "append_audit_event", synchronized_append)

    def attempt(inputs):
        try:
            return transition_product_commerce(**inputs)
        except ProductCommerceError as error:
            assert error.code == "operation_id_conflict"
            return None

    outcomes = run_in_parallel(lambda: attempt(first_inputs), lambda: attempt(second_inputs))
    assert outcomes.count(None) == 1
    event = OrganizationAuditEvent.objects.get(operation_id=operation_id)
    configuration = ProductCommerceConfiguration.objects.get()
    assert event.organization_id == configuration.organization_id
    if outcomes[0] is None:
        assert (outcomes[1], configuration.organization_id) == (DISABLED, second.pk)
    else:
        assert (outcomes[0], configuration.organization_id) == (ENABLED, first.pk)


@pytest.mark.django_db(transaction=True)
def test_competing_membership_change_bounds_wait_and_denies_after_revocation(owner, monkeypatch):
    organization, _ = owner
    _, request = operator("contended-admin", organization=organization, role="administrator")
    actor_membership = OrganizationMembership.objects.get(user=request.user)
    inputs = transition_input(organization, request, "enable")
    membership_locked = Event()
    capability_finished = Event()
    monkeypatch.setattr("catalog.services.LOCK_TIMEOUT_SECONDS", 0.1)

    def revoke():
        with transaction.atomic():
            transition_membership(actor_membership, status="revoked")
            membership_locked.set()
            assert capability_finished.wait(timeout=5)

    def attempt():
        try:
            assert membership_locked.wait(timeout=5)
            with pytest.raises(CatalogBusyError):
                transition_product_commerce(**inputs)
        finally:
            capability_finished.set()

    run_in_parallel(revoke, attempt)
    with pytest.raises(OperatorAuthorizationDenied):
        transition_product_commerce(**inputs)
    assert not ProductCommerceConfiguration.objects.exists()
    assert not OrganizationAuditEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_capability_migration_leaves_existing_catalog_and_audit_untouched():
    previous = ("catalog", "0005_catalog_operation_receipt")
    current = ("catalog", "0006_product_commerce_configuration")
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate([previous])
    before_apps = executor.loader.project_state([previous, ("organizations", "0003_organizationauditevent")]).apps

    try:
        shop = before_apps.get_model("organizations", "Organization").objects.create(name="Existing shop")
        product = before_apps.get_model("catalog", "Product").objects.create(
            organization_id=shop.pk, name="Existing product", product_type="physical",
            price="20.00", sku="EXISTING-1", stock_quantity=12,
        )
        before_apps.get_model("catalog", "ProductImage").objects.create(
            product_id=product.pk, storage_key="sha256/" + "b" * 64, is_primary=True,
        )
        before_apps.get_model("catalog", "CatalogOperationReceipt").objects.create(
            organization_id=shop.pk, operation_id=uuid4(), operation_type="import",
            input_fingerprint="b" * 64, result_counts={"products": 1},
        )
        snapshot_models = (
            ("organizations", "Organization"),
            ("catalog", "Product"),
            ("catalog", "ProductImage"),
            ("catalog", "CatalogOperationReceipt"),
            ("organizations", "OrganizationAuditEvent"),
        )
        before = [
            list(before_apps.get_model(*name).objects.order_by("pk").values())
            for name in snapshot_models
        ]

        executor = MigrationExecutor(connection)
        executor.migrate([current])
        after_apps = executor.loader.project_state([current]).apps
        assert [
            list(after_apps.get_model(*name).objects.order_by("pk").values())
            for name in snapshot_models
        ] == before
        assert not after_apps.get_model("catalog", "ProductCommerceConfiguration").objects.exists()
    finally:
        MigrationExecutor(connection).migrate(latest)
