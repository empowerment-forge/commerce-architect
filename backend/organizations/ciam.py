"""Organization-scoped CIAM configuration and public customer eligibility."""

from dataclasses import asdict, dataclass

from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError, transaction

from accounts.models import AccountSecurityState

from .audit import append_audit_event
from .authorization import OperatorAuthorizationDenied, resolve_operator_authorization
from .bootstrap import first_owner_pending
from .installation import InstallationUninitialized, get_primary_organization
from .models import CIAMConfiguration, Organization, OrganizationAuditEvent, OrganizationMembership
from .permissions import ORGANIZATION_CAPABILITIES_MANAGE, ORGANIZATION_CAPABILITIES_VIEW
from .reauthentication import CIAM_CONFIGURATION_PURPOSE, verify_recent_authentication

KEY = "ciam"
TRANSITIONS = {"enable": True, "disable": False}
_AUDIT_ACTION = "ciam.configuration.updated"
_AUDIT_TARGET = "ciam_configuration"


class CIAMError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class CIAMState:
    configured: bool
    is_enabled: bool


def _state(configuration):
    if configuration is None:
        return CIAMState(configured=False, is_enabled=False)
    return CIAMState(configured=True, is_enabled=configuration.is_enabled)


def _get_configuration(organization_id):
    return CIAMConfiguration.objects.filter(organization_id=organization_id).first()


def public_customer_identity_enabled():
    try:
        organization = get_primary_organization()
    except InstallationUninitialized:
        return False
    return (
        organization.status == Organization.STATUS_ACTIVE
        and not first_owner_pending(organization)
        and _state(_get_configuration(organization.pk)).is_enabled
    )


def read_capability(*, request, organization_id):
    context = resolve_operator_authorization(request, organization_id, ORGANIZATION_CAPABILITIES_VIEW)
    state = _state(_get_configuration(organization_id))
    actions = []
    if ORGANIZATION_CAPABILITIES_MANAGE in context.permissions:
        if not state.is_enabled:
            actions.append({
                "transition": "enable", "label": "Enable CIAM", "blockers": [],
                "consequence": "Makes customer sign-in, registration and account controls available on the public site.",
            })
        else:
            actions.append({
                "transition": "disable", "label": "Disable CIAM", "blockers": [],
                "consequence": "Removes public customer account controls and pauses self-registration. Existing accounts are retained.",
            })
    return {
        "key": KEY, "name": "Customer Identity and Access Management (CIAM)",
        "installed": True, "state": asdict(state), "actions": actions,
    }


def _apply_transition(request, organization_id, transition, operation_id, recent_auth_proof):
    # Match the Product Commerce authorization lock order. The Organization
    # lock also serializes first writes when there is no CIAM row yet.
    actor = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
    if actor is None:
        raise OperatorAuthorizationDenied
    AccountSecurityState.objects.select_for_update().filter(user=actor).first()
    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    if organization is None:
        raise OperatorAuthorizationDenied
    OrganizationMembership.objects.select_for_update().filter(organization=organization, user=actor).first()
    resolve_operator_authorization(request, organization_id, ORGANIZATION_CAPABILITIES_MANAGE)
    if not verify_recent_authentication(
        request=request, organization_id=organization_id,
        purpose=CIAM_CONFIGURATION_PURPOSE, proof=recent_auth_proof,
    ):
        raise CIAMError("recent_authentication_required")

    event = OrganizationAuditEvent.objects.filter(operation_id=operation_id).first()
    if event is not None:
        if (
            event.actor_id == actor.pk and event.organization_id == organization_id
            and event.action == _AUDIT_ACTION and event.target_type == _AUDIT_TARGET
            and event.target_identifier == str(organization_id)
            and event.after_state.get("transition") == transition
        ):
            return CIAMState(configured=True, is_enabled=event.after_state["is_enabled"])
        raise CIAMError("operation_id_conflict")

    configuration = _get_configuration(organization_id)
    before = _state(configuration)
    enabled = TRANSITIONS[transition]
    if enabled == before.is_enabled:
        raise CIAMError("invalid_transition")
    after = CIAMState(configured=True, is_enabled=enabled)
    if configuration is None:
        CIAMConfiguration.objects.create(organization=organization, is_enabled=enabled)
    else:
        configuration.is_enabled = enabled
        configuration.save(update_fields=["is_enabled", "updated_at"])
    append_audit_event(
        organization=organization, actor=actor, action=_AUDIT_ACTION, target_type=_AUDIT_TARGET,
        target_identifier=str(organization_id), operation_id=operation_id,
        before_state=asdict(before), after_state={**asdict(after), "transition": transition},
    )
    return after


def transition_capability(*, request, organization_id, transition, operation_id, recent_auth_proof):
    if not request.user.is_authenticated:
        raise OperatorAuthorizationDenied
    if transition not in TRANSITIONS:
        raise CIAMError("invalid_transition")
    try:
        with transaction.atomic():
            return _apply_transition(request, organization_id, transition, operation_id, recent_auth_proof)
    except IntegrityError as exc:
        # The Organization lock serializes replays. A concurrent operation in
        # a different Organization can still claim the globally unique UUID.
        cause = exc.__cause__
        if (
            getattr(cause, "pgcode", None) == "23505"
            and getattr(getattr(cause, "diag", None), "constraint_name", None)
            == "organizations_organizationauditevent_operation_id_key"
        ):
            raise CIAMError("operation_id_conflict") from exc
        raise
    except OperationalError as exc:
        if getattr(exc.__cause__, "pgcode", None) == "40P01":
            raise CIAMError("capability_busy") from exc
        raise
