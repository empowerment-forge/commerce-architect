"""Product Commerce configuration and authorized state transitions."""

from contextlib import contextmanager
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError

from accounts.models import AccountSecurityState
from catalog.models import Product, ProductCommerceConfiguration
from catalog.services import (
    CatalogBusyError,
    CatalogNotConfigured,
    catalog_write_transaction,
    get_storefront_organization,
)
from organizations.audit import append_audit_event
from organizations.authorization import OperatorAuthorizationDenied, resolve_operator_authorization
from organizations.models import Organization, OrganizationAuditEvent, OrganizationMembership
from organizations.permissions import (
    ORGANIZATION_CAPABILITIES_MANAGE,
    ORGANIZATION_CAPABILITIES_VIEW,
    PRESENTATION_MANAGE,
    PRODUCTS_VIEW,
)
from organizations.reauthentication import (
    RECENT_AUTHENTICATION_PURPOSE,
    verify_recent_authentication,
)

_AUDIT_ACTION = "product_commerce.configuration.updated"
_AUDIT_TARGET = "product_commerce_configuration"
_AUDIT_OPERATION_CONSTRAINT = "organizations_organizationauditevent_operation_id_key"


class ProductCommerceError(ValueError):
    """A configuration request that the Product Commerce service cannot apply."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class _AuditOperationCollision(Exception):
    """The transition transaction must unwind before looking up the winner."""


@dataclass(frozen=True)
class ProductCommerceDescriptor:
    key: str
    name: str
    installed: bool
    read_permission: str
    transition_permissions: Mapping[str, tuple[str, ...]]


PRODUCT_COMMERCE = ProductCommerceDescriptor(
    key="product_commerce",
    name="Product Commerce",
    installed=True,
    read_permission=ORGANIZATION_CAPABILITIES_VIEW,
    transition_permissions=MappingProxyType({
        "enable": (ORGANIZATION_CAPABILITIES_MANAGE,),
        "show": (ORGANIZATION_CAPABILITIES_MANAGE, PRESENTATION_MANAGE),
        "hide": (ORGANIZATION_CAPABILITIES_MANAGE, PRESENTATION_MANAGE),
        "disable": (ORGANIZATION_CAPABILITIES_MANAGE,),
    }),
)


@dataclass(frozen=True)
class ProductCommerceState:
    configured: bool
    is_enabled: bool
    is_publicly_shown: bool


_ABSENT = ProductCommerceState(False, False, False)
_DISABLED = ProductCommerceState(True, False, False)
_ENABLED_HIDDEN = ProductCommerceState(True, True, False)
_ENABLED_SHOWN = ProductCommerceState(True, True, True)
_TRANSITIONS = {
    "enable": (frozenset({_ABSENT, _DISABLED}), _ENABLED_HIDDEN),
    "show": (frozenset({_ENABLED_HIDDEN}), _ENABLED_SHOWN),
    "hide": (frozenset({_ENABLED_SHOWN}), _ENABLED_HIDDEN),
    "disable": (frozenset({_ABSENT, _ENABLED_HIDDEN, _ENABLED_SHOWN}), _DISABLED),
}
STOREFRONT_BLOCKER_DETAIL = "This organization has no configured public storefront route."
_ACTION_COPY = {
    "enable": ("Enable", "Records Product Commerce as enabled with public presentation hidden."),
    "show": (
        "Show", "Shows the public Products section on the next public entry or refresh.",
    ),
    "hide": (
        "Hide",
        "Hides the public Products section on the next public entry or refresh. "
        "Product Commerce stays enabled.",
    ),
    "disable": (
        "Disable", "Disables Product Commerce and clears its configured public presentation. "
        "Existing catalog data is retained.",
    ),
}
_KEEP_DISABLED_COPY = (
    "Keep disabled", "Records Product Commerce as disabled with public presentation hidden. "
    "Existing catalog data is retained.",
)


def _require_product_commerce(capability_key):
    if capability_key != PRODUCT_COMMERCE.key:
        raise ProductCommerceError("unknown_capability", "Unknown capability.")
    if not PRODUCT_COMMERCE.installed:
        raise ProductCommerceError("capability_unavailable", "Product Commerce is unavailable.")


def _configuration_state(configuration):
    if configuration is None:
        return _ABSENT
    return ProductCommerceState(
        configured=True,
        is_enabled=configuration.is_enabled,
        is_publicly_shown=configuration.is_publicly_shown,
    )


def read_product_commerce_state(*, request, organization_id) -> ProductCommerceState:
    """Read effective state for an authorized operator without creating a row."""
    resolve_operator_authorization(request, organization_id, PRODUCT_COMMERCE.read_permission)
    _require_product_commerce(PRODUCT_COMMERCE.key)
    return get_product_commerce_state(organization_id)


def get_product_commerce_state(organization_id) -> ProductCommerceState:
    """Read persisted flags or the unconfigured default without writing."""
    configuration = ProductCommerceConfiguration.objects.filter(
        organization_id=organization_id,
    ).first()
    return _configuration_state(configuration)


def _is_configured_storefront(organization_id):
    try:
        return get_storefront_organization().pk == organization_id
    except CatalogNotConfigured:
        return False


def read_product_commerce_capability(*, request, organization_id):
    """Describe the selected Organization's state and authorized transitions."""
    state = read_product_commerce_state(request=request, organization_id=organization_id)
    context = resolve_operator_authorization(request, organization_id, PRODUCT_COMMERCE.read_permission)
    is_storefront = _is_configured_storefront(organization_id)
    actions = []
    for transition, (predecessors, _) in _TRANSITIONS.items():
        if state not in predecessors or not context.permissions.issuperset(
            PRODUCT_COMMERCE.transition_permissions[transition],
        ):
            continue
        label, consequence = (
            _KEEP_DISABLED_COPY if state == _ABSENT and transition == "disable" else _ACTION_COPY[transition]
        )
        blockers = []
        if transition == "show" and not is_storefront:
            blockers.append({"code": "storefront_not_configured", "detail": STOREFRONT_BLOCKER_DETAIL})
        actions.append({
            "transition": transition, "label": label, "consequence": consequence, "blockers": blockers,
        })

    capability = {
        "key": PRODUCT_COMMERCE.key,
        "name": PRODUCT_COMMERCE.name,
        "installed": PRODUCT_COMMERCE.installed,
        "state": state,
        "is_configured_storefront": is_storefront,
        "actions": actions,
    }
    if PRODUCTS_VIEW in context.permissions:
        capability["has_products"] = Product.objects.filter(organization_id=organization_id).exists()
    return capability


@contextmanager
def _authorized_write(request, organization_id, capability_key, permissions, recent_auth_proof):
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        raise OperatorAuthorizationDenied

    try:
        with catalog_write_transaction(organization_id):
            # Lock in the shared order. Avoid joining User to the membership lock.
            actor_id = (
                get_user_model().objects.select_for_update().filter(pk=user.pk)
                .values_list("pk", flat=True).first()
            )
            if actor_id is None:
                raise OperatorAuthorizationDenied
            AccountSecurityState.objects.select_for_update().filter(user_id=actor_id).first()
            organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
            if organization is None:
                raise OperatorAuthorizationDenied
            OrganizationMembership.objects.select_for_update().filter(
                organization_id=organization_id, user_id=actor_id,
            ).first()

            context = resolve_operator_authorization(request, organization_id, permissions[0])
            if not context.permissions.issuperset(permissions):
                raise OperatorAuthorizationDenied
            if not verify_recent_authentication(
                request=request,
                organization_id=organization_id,
                purpose=RECENT_AUTHENTICATION_PURPOSE,
                proof=recent_auth_proof,
            ):
                raise ProductCommerceError(
                    "recent_authentication_required", "Recent authentication is required.",
                )
            _require_product_commerce(capability_key)
            yield context
    except OperationalError as exc:
        # The membership service can already hold the Organization while locking
        # a joined User. PostgreSQL breaks an opposing wait by aborting one writer.
        if getattr(exc.__cause__, "pgcode", None) == "40P01":
            raise CatalogBusyError("Product Commerce configuration is busy.") from exc
        raise


def _recorded_result(operation_id, actor_id, organization_id, transition):
    event = OrganizationAuditEvent.objects.filter(operation_id=operation_id).first()
    if event is None:
        return None
    if (
        event.actor_id != actor_id
        or event.organization_id != organization_id
        or event.action != _AUDIT_ACTION
        or event.target_type != _AUDIT_TARGET
        or event.target_identifier != str(organization_id)
        or not isinstance(event.after_state, dict)
        or event.after_state.get("transition") != transition
    ):
        raise ProductCommerceError("operation_id_conflict", "The operation ID is already in use.")
    return ProductCommerceState(
        configured=True,
        is_enabled=event.after_state["is_enabled"],
        is_publicly_shown=event.after_state["is_publicly_shown"],
    )


def _apply_transition(organization, actor, transition, operation_id):
    configuration = ProductCommerceConfiguration.objects.select_for_update().filter(
        organization_id=organization.pk,
    ).first()
    before = _configuration_state(configuration)
    allowed, after = _TRANSITIONS[transition]
    if before not in allowed:
        raise ProductCommerceError("invalid_transition", "This transition is unavailable in the current state.")
    if transition == "show" and not _is_configured_storefront(organization.pk):
        raise ProductCommerceError("storefront_not_configured", STOREFRONT_BLOCKER_DETAIL)

    if configuration is None:
        configuration = ProductCommerceConfiguration(organization=organization)
    configuration.is_enabled = after.is_enabled
    configuration.is_publicly_shown = after.is_publicly_shown
    if before.configured:
        configuration.save(update_fields=["is_enabled", "is_publicly_shown", "updated_at"])
    else:
        configuration.save(force_insert=True)

    try:
        append_audit_event(
            organization=organization,
            actor=actor,
            action=_AUDIT_ACTION,
            target_type=_AUDIT_TARGET,
            target_identifier=str(organization.pk),
            operation_id=operation_id,
            before_state={
                "configured": before.configured,
                "is_enabled": before.is_enabled,
                "is_publicly_shown": before.is_publicly_shown,
            },
            after_state={
                "is_enabled": after.is_enabled,
                "is_publicly_shown": after.is_publicly_shown,
                "transition": transition,
            },
        )
    except IntegrityError as exc:
        cause = exc.__cause__
        if (
            getattr(cause, "pgcode", None) == "23505"
            and getattr(getattr(cause, "diag", None), "constraint_name", None) == _AUDIT_OPERATION_CONSTRAINT
        ):
            raise _AuditOperationCollision from exc
        raise
    return after


def transition_product_commerce(
    *, request, organization_id, capability_key, transition, operation_id: UUID,
    recent_auth_proof,
) -> ProductCommerceState:
    """Record one authorized transition or return its immutable replay result."""
    if isinstance(organization_id, bool) or not isinstance(organization_id, int) or organization_id <= 0:
        raise OperatorAuthorizationDenied
    if not isinstance(transition, str) or transition not in PRODUCT_COMMERCE.transition_permissions:
        raise ProductCommerceError("invalid_transition", "Unknown Product Commerce transition.")
    if not isinstance(operation_id, UUID):
        raise ProductCommerceError("invalid_operation_id", "An operation UUID is required.")

    permissions = PRODUCT_COMMERCE.transition_permissions[transition]
    try:
        with _authorized_write(
            request, organization_id, capability_key, permissions, recent_auth_proof,
        ) as context:
            recorded = _recorded_result(operation_id, context.membership.user_id, organization_id, transition)
            if recorded is not None:
                return recorded
            return _apply_transition(context.organization, request.user, transition, operation_id)
    except _AuditOperationCollision as collision:
        # The losing configuration write has rolled back. Reauthorize and look
        # up the committed operation. Never retry the write on this path.
        with _authorized_write(
            request, organization_id, capability_key, permissions, recent_auth_proof,
        ) as context:
            recorded = _recorded_result(operation_id, context.membership.user_id, organization_id, transition)
            if recorded is not None:
                return recorded
        raise collision.__cause__ from None
