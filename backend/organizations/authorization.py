"""Reusable request-scoped operator authorization policy."""

from dataclasses import dataclass

from accounts.models import AccountSecurityState
from accounts.services import is_verified
from django.contrib.auth import get_user_model

from .models import Organization, OrganizationMembership
from .permissions import ORGANIZATION_VIEW, permissions_for_role


class OperatorAuthorizationDenied(PermissionError):
    """Raised for every failed operator authorization decision."""

    code = "OPERATOR_NOT_AUTHORIZED"


@dataclass(frozen=True)
class OperatorAuthorizationContext:
    organization: Organization
    membership: OrganizationMembership
    role: str
    permissions: frozenset[str]


def _deny():
    raise OperatorAuthorizationDenied


def _explicit_organization_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        _deny()
    return value


def _token_generation(request, user):
    auth = getattr(request, "auth", None)
    if auth is None or not hasattr(auth, "get"):
        _deny()
    if auth.get("token_type") != "access":
        _deny()
    token_user_id = auth.get("user_id")
    if token_user_id is not None and str(token_user_id) != str(user.pk):
        _deny()
    generation = auth.get("session_generation", 0)
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
        _deny()
    current_generation = (
        AccountSecurityState.objects.filter(user_id=user.pk)
        .values_list("session_generation", flat=True)
        .first()
    )
    if current_generation is None:
        current_generation = 0
    if generation != current_generation:
        _deny()


def _eligible_user(request):
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        _deny()
    user = get_user_model().objects.filter(pk=user.pk).first()
    if user is None:
        _deny()
    require_current_operator_identity(request, user)
    return user


def require_current_operator_identity(request, user):
    """Check live identity and JWT generation before evaluating membership."""
    _require_active_verified_user(user)
    _token_generation(request, user)


def _require_active_verified_user(user):
    if not user.is_active or not is_verified(user):
        _deny()


def _resolve_membership(user, organization_id, permission):
    organization_id = _explicit_organization_id(organization_id)
    try:
        organization = Organization.objects.get(
            pk=organization_id,
            status=Organization.STATUS_ACTIVE,
        )
    except Organization.DoesNotExist:
        _deny()

    membership = (
        OrganizationMembership.objects.select_related("organization", "user")
        .filter(
            organization_id=organization.pk,
            user_id=user.pk,
            status=OrganizationMembership.STATUS_ACTIVE,
        )
        .first()
    )
    if membership is None:
        _deny()

    if not OrganizationMembership.objects.filter(
        organization_id=organization.pk,
        role=OrganizationMembership.ROLE_OWNER,
        status=OrganizationMembership.STATUS_ACTIVE,
        user__is_active=True,
    ).exists():
        _deny()

    permissions = permissions_for_role(membership.role)
    if not isinstance(permission, str) or permission not in permissions:
        _deny()
    return OperatorAuthorizationContext(
        organization=organization,
        membership=membership,
        role=membership.role,
        permissions=permissions,
    )


def resolve_operator_authorization(request, organization_id, permission):
    """Resolve one exact permission for an explicitly selected Organization.

    The request must carry a validated access token. The public storefront
    configuration does not participate in this policy.
    """
    return _resolve_membership(_eligible_user(request), organization_id, permission)


def list_operator_contexts(request):
    """Return the current User's accessible Organizations in ID order."""
    return list(_operator_contexts_for_user(_eligible_user(request)))


def require_management_sign_in(user):
    """Check operator eligibility for a password-authenticated User before JWT issuance."""
    _require_active_verified_user(user)
    if next(_operator_contexts_for_user(user), None) is None:
        _deny()


def _operator_contexts_for_user(user):
    candidates = OrganizationMembership.objects.filter(
        user_id=user.pk,
        status=OrganizationMembership.STATUS_ACTIVE,
    ).order_by("organization_id").values_list("organization_id", flat=True)

    for organization_id in candidates:
        try:
            yield _resolve_membership(user, organization_id, ORGANIZATION_VIEW)
        except OperatorAuthorizationDenied:
            continue


def lock_operator_write(request, organization_id):
    """Acquire the operator identity and scope locks inside a write transaction."""
    actor = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
    if actor is None:
        _deny()
    AccountSecurityState.objects.select_for_update().filter(user=actor).first()
    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    if organization is None:
        _deny()
    OrganizationMembership.objects.select_for_update().filter(organization=organization, user=actor).first()
    return actor, organization
