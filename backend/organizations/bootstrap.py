"""Installation bootstrap and first-Owner invitation transactions."""

import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, mailers
from django.core.mail.backends.console import EmailBackend as ConsoleBackend
from django.core.mail.backends.dummy import EmailBackend as DummyBackend
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import ValidationError as APIValidationError

from accounts.models import AccountSecurityState
from accounts.serializers import FirstOwnerRegistrationSerializer
from accounts.services import normalize_email, token_digest

from .audit import append_audit_event
from .authorization import OperatorAuthorizationDenied, require_current_operator_identity
from .installation import InstallationAssociationConflict, associate_primary_organization
from .models import (
    FirstOwnerInvitation,
    InstallationBootstrap,
    InstallationConfiguration,
    Organization,
    OrganizationMembership,
)

INVITATION_LIFETIME = timedelta(days=7)
REISSUE_COOLDOWN = timedelta(seconds=60)
ACCEPTANCE_PATH = "/accept-organization-ownership"


class BootstrapConflict(Exception):
    """The requested bootstrap operation cannot change this installation."""


class BootstrapInputError(Exception):
    """A bootstrap input is missing or invalid."""


class BootstrapPrerequisiteError(Exception):
    """A bootstrap prerequisite could not be established."""


@dataclass(frozen=True)
class BootstrapInputs:
    organization_name: str
    technical_username: str
    recipient: str = field(repr=False)

    @classmethod
    def validated(cls, organization_name, technical_username, recipient):
        name = organization_name.strip()
        username = User.normalize_username(technical_username.strip())
        email = validate_recipient(recipient)
        try:
            Organization._meta.get_field("name").clean(name, None)
            User._meta.get_field("username").clean(username, None)
        except ValidationError:
            raise BootstrapInputError("Enter a valid Organization name and technical username.") from None
        if normalize_email(username) == email:
            raise BootstrapInputError("The technical username must differ from the Owner email.")
        return cls(name, username, email)


@dataclass(frozen=True)
class IssuedInvitation:
    invitation_id: UUID
    recipient: str = field(repr=False)
    token: str = field(repr=False)


def validate_recipient(value):
    email = normalize_email(value)
    try:
        validate_email(email)
    except ValidationError:
        raise BootstrapInputError("Enter a valid Owner email address.") from None
    if len(email) > InstallationBootstrap._meta.get_field("recipient").max_length:
        raise BootstrapInputError("Enter a valid Owner email address.")
    return email


def mail_connection():
    try:
        base = urlsplit(settings.AUTH_FRONTEND_BASE_URL)
        if (
            base.scheme not in {"http", "https"} or not base.hostname
            or base.username is not None or base.password is not None
            or base.query or base.fragment
        ):
            raise ValueError
        connection = mailers.create_connection("default")

        if isinstance(connection, (ConsoleBackend, DummyBackend)):
            raise ValueError
    except Exception:
        raise BootstrapPrerequisiteError(
            "Configure a valid frontend URL and private invitation mail delivery."
        ) from None
    return connection


def _technical_authority(user):
    return user.is_active and user.is_staff and user.is_superuser


def _bootstrap_record():
    return InstallationBootstrap.objects.select_related(
        "installation__primary_organization", "technical_user"
    ).filter(installation_id=InstallationConfiguration.SINGLETON_ID).first()


def _require_fresh_installation():
    if InstallationConfiguration.objects.exists() or Organization.objects.exists() or User.objects.exists():
        raise BootstrapConflict("Initialization requires a fresh migrated application database.")


def _require_same_inputs(record, inputs):
    if inputs != BootstrapInputs(
        record.original_organization_name,
        User.normalize_username(record.original_technical_username),
        record.original_recipient,
    ):
        raise BootstrapConflict("Inputs differ from the recorded installation bootstrap.")


def needs_initialization(inputs):
    record = _bootstrap_record()
    if record:
        _require_same_inputs(record, inputs)
        return False
    try:
        _require_fresh_installation()
    except BootstrapConflict:
        # Another initializer may have committed between the reads.
        record = _bootstrap_record()
        if record is None:
            raise
        _require_same_inputs(record, inputs)
        return False
    return True


def _audit(organization, actor, action, target_type, target_identifier, **state):
    append_audit_event(
        organization=organization,
        actor=actor,
        action=action,
        target_type=target_type,
        target_identifier=str(target_identifier),
        after_state={"origin": "installation_bootstrap", **state},
    )


@sensitive_variables()
def _issue(record):
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    invitation = FirstOwnerInvitation.objects.create(
        bootstrap=record, token_digest=token_digest(token),
        issued_at=now, expires_at=now + INVITATION_LIFETIME,
    )
    return IssuedInvitation(invitation.pk, record.recipient, token)


def _is_username_collision(error):
    cause = error.__cause__
    constraint = getattr(getattr(cause, "diag", None), "constraint_name", None)
    return getattr(cause, "pgcode", None) == "23505" and constraint == "auth_user_username_key"


@sensitive_variables()
def initialize(inputs, password):
    """Return a new invitation only for the transaction that creates the installation."""
    if not needs_initialization(inputs):
        return None
    if not password:
        raise BootstrapInputError("Supply a password for the new technical account.")
    try:
        validate_password(password, user=User(username=inputs.technical_username))
    except ValidationError:
        raise BootstrapInputError("The technical password fails the configured password validators.") from None

    try:
        with transaction.atomic(durable=True):
            _require_fresh_installation()
            technical = User.objects.create_superuser(username=inputs.technical_username, password=password)
            organization = Organization.objects.create(name=inputs.organization_name)
            associate_primary_organization(organization)
            record = InstallationBootstrap.objects.create(
                installation_id=InstallationConfiguration.SINGLETON_ID,
                technical_user=technical,
                original_organization_name=inputs.organization_name,
                original_technical_username=inputs.technical_username,
                original_recipient=inputs.recipient,
                recipient=inputs.recipient,
            )
            issued = _issue(record)
            _audit(organization, technical, "organization.bootstrap.created", "installation_bootstrap", record.pk)
            _audit(organization, technical, "organization.first_owner_invitation.issued", "first_owner_invitation", issued.invitation_id)
            return issued
    except (BootstrapConflict, InstallationAssociationConflict, IntegrityError) as exc:
        if isinstance(exc, IntegrityError) and not _is_username_collision(exc):
            raise
        record = _bootstrap_record()
        if record is None:
            if isinstance(exc, InstallationAssociationConflict):
                raise BootstrapConflict("An existing installation was initialized concurrently.") from None
            raise
        _require_same_inputs(record, inputs)
        return None


def _current_invitation(record):
    return record.invitations.filter(superseded_at__isnull=True)


def first_owner_pending(organization):
    record = InstallationBootstrap.objects.filter(installation__primary_organization=organization).first()
    if record is None:
        # Existing installations can predate permanent bootstrap.
        return False
    # Expiry and delivery failures still await ownership. An inconsistent
    # invitation history should surface as a server error.
    return _current_invitation(record).get().consumed_at is None


def bootstrap_status(*, include_contacts=False):
    record = _bootstrap_record()
    if record is None:
        associated = InstallationConfiguration.objects.exists()
        partial = not associated and (Organization.objects.exists() or User.objects.exists())
        if associated or partial:
            if _bootstrap_record() is not None:
                return bootstrap_status(include_contacts=include_contacts)
            return {"state": "existing_installation" if associated or not include_contacts else "inconsistent"}
        return {"state": "uninitialized"}

    try:
        invitation = _current_invitation(record).select_related(
            "bootstrap__installation__primary_organization", "bootstrap__technical_user"
        ).get()
    except (FirstOwnerInvitation.DoesNotExist, FirstOwnerInvitation.MultipleObjectsReturned):
        return {"state": "inconsistent"}
    record = invitation.bootstrap
    organization = record.installation.primary_organization
    if invitation.consumed_at:
        state = "accepted"
    elif not _technical_authority(record.technical_user) or organization.status != Organization.STATUS_ACTIVE:
        state = "ineligible"
    elif invitation.expires_at <= timezone.now():
        state = "expired"
    else:
        state = "pending"

    result = {
        "state": state,
        "invitation_version": str(invitation.pk),
        "delivery": invitation.delivery,
        "expires_at": invitation.expires_at.isoformat(),
    }
    if include_contacts:
        result.update(organization_name=organization.name, technical_username=record.technical_user.username)
        if state == "accepted":
            result["owners"] = list(organization.memberships.filter(
                role=OrganizationMembership.ROLE_OWNER, status=OrganizationMembership.STATUS_ACTIVE,
                user__is_active=True,
            ).order_by("user__username").values_list("user__username", "user__email"))
        else:
            result["recipient"] = record.recipient
            if organization.memberships.exists():
                # A redemption may have committed since the invitation read.
                if FirstOwnerInvitation.objects.filter(pk=invitation.pk, consumed_at__isnull=False).exists():
                    return bootstrap_status(include_contacts=True)
                result["state"] = "inconsistent"
    return result


@sensitive_variables()
def submit_invitation(issued, connection):
    """Submit only after commit. A process interruption leaves delivery unknown."""
    fragment = urlencode({"invitation": issued.invitation_id, "token": issued.token})
    url = f"{settings.AUTH_FRONTEND_BASE_URL.rstrip('/')}{ACCEPTANCE_PATH}#{fragment}"
    try:
        message = EmailMessage(
            "Commerce Architect Organization ownership invitation",
            "You were invited to become the first Owner. Open this link to set up "
            "your account or sign in, then explicitly accept ownership:\n\n"
            f"{url}\n\nThis invitation expires in seven days.",
            settings.DEFAULT_FROM_EMAIL,
            [issued.recipient],
        )
        sent = connection.send_messages([message])
    except Exception:
        # Delivery transports can include addresses or credentials in exceptions.
        sent = 0
    delivery = FirstOwnerInvitation.Delivery.SUBMITTED if sent == 1 else FirstOwnerInvitation.Delivery.FAILED
    FirstOwnerInvitation.objects.filter(pk=issued.invitation_id, superseded_at__isnull=True).update(
        delivery=delivery
    )


@transaction.atomic(durable=True)
def replace_invitation(version, *, recipient=None):
    record = _bootstrap_record()
    if record is None:
        raise BootstrapConflict("No first-Owner invitation can be changed.")
    technical = User.objects.select_for_update().get(pk=record.technical_user_id)
    organization = Organization.objects.select_for_update().get(pk=record.installation.primary_organization_id)
    record.refresh_from_db(fields=["recipient"])
    try:
        invitation = _current_invitation(record).select_for_update().get()
    except (FirstOwnerInvitation.DoesNotExist, FirstOwnerInvitation.MultipleObjectsReturned):
        raise BootstrapConflict("The invitation state is inconsistent. Check bootstrap status.") from None
    if (
        not _technical_authority(technical)
        or organization.status != Organization.STATUS_ACTIVE
        or organization.memberships.exists()
        or invitation.consumed_at is not None
        or invitation.pk != version
    ):
        raise BootstrapConflict("The invitation cannot be changed. Check bootstrap status.")

    now = timezone.now()
    if recipient is None:
        if now < invitation.issued_at + REISSUE_COOLDOWN:
            raise BootstrapConflict("Wait 60 seconds after issuance before reissuing.")
        action = "organization.first_owner_invitation.reissued"
    else:
        recipient = validate_recipient(recipient)
        if recipient in {record.recipient, normalize_email(technical.username)}:
            raise BootstrapInputError("Enter a different Owner email address.")
        record.recipient = recipient
        record.save(update_fields=["recipient"])
        action = "organization.first_owner_invitation.recipient_corrected"

    invitation.superseded_at = now
    invitation.token_digest = ""
    invitation.save(update_fields=["superseded_at", "token_digest"])
    issued = _issue(record)
    _audit(organization, technical, action, "first_owner_invitation", issued.invitation_id)
    return issued


@transaction.atomic
@sensitive_variables()
def accept_invitation(request, invitation_id, token):
    record = _bootstrap_record()
    if record is None or request.user.pk == record.technical_user_id:
        raise OperatorAuthorizationDenied

    # Lock both identities in stable order before locking security or Organization rows.
    users = {
        user.pk: user for user in User.objects.select_for_update().filter(
            pk__in=[request.user.pk, record.technical_user_id]
        ).order_by("pk")
    }
    user = users.get(request.user.pk)
    if user is None or not _technical_authority(users[record.technical_user_id]):
        raise OperatorAuthorizationDenied
    AccountSecurityState.objects.select_for_update().get_or_create(user=user)
    # Email changes commit the User and verification record together. Holding the
    # User lock gives a stable current address without locking verification first.
    require_current_operator_identity(request, user)
    if user.is_staff or user.is_superuser:
        raise OperatorAuthorizationDenied

    organization, invitation = _lock_redeemable_invitation(record, invitation_id, token)
    if normalize_email(user.email) != record.recipient:
        raise OperatorAuthorizationDenied
    _grant_first_ownership(organization, invitation, user)


@sensitive_variables()
def _require_valid_invitation(invitation, token):
    if (
        invitation is None or invitation.superseded_at is not None
        or invitation.consumed_at is not None or invitation.expires_at <= timezone.now()
        or not secrets.compare_digest(invitation.token_digest, token_digest(token))
    ):
        raise OperatorAuthorizationDenied


@sensitive_variables()
def preview_invitation(invitation_id, token):
    invitation = FirstOwnerInvitation.objects.select_related(
        "bootstrap__installation__primary_organization", "bootstrap__technical_user"
    ).filter(pk=invitation_id, bootstrap_id=InstallationConfiguration.SINGLETON_ID).first()
    _require_valid_invitation(invitation, token)
    record = invitation.bootstrap
    organization = record.installation.primary_organization
    if (
        organization.status != Organization.STATUS_ACTIVE
        or not _technical_authority(record.technical_user)
        or organization.memberships.exists()
    ):
        raise OperatorAuthorizationDenied
    return {"organization_name": organization.name, "email": record.recipient}


@sensitive_variables()
def _lock_redeemable_invitation(record, invitation_id, token):
    organization = Organization.objects.select_for_update().get(pk=record.installation.primary_organization_id)
    record.refresh_from_db(fields=["recipient"])
    if (
        organization.status != Organization.STATUS_ACTIVE
        or not InstallationConfiguration.objects.filter(pk=record.pk, primary_organization=organization).exists()
        or organization.memberships.exists()
    ):
        raise OperatorAuthorizationDenied
    invitation = _current_invitation(record).select_for_update().filter(pk=invitation_id).first()
    _require_valid_invitation(invitation, token)
    return organization, invitation


@sensitive_variables()
def register_first_owner(invitation_id, token, credentials):
    try:
        with transaction.atomic(durable=True):
            record = _bootstrap_record()
            if record is None:
                raise OperatorAuthorizationDenied
            technical = User.objects.select_for_update().get(pk=record.technical_user_id)
            if not _technical_authority(technical):
                raise OperatorAuthorizationDenied
            organization, invitation = _lock_redeemable_invitation(record, invitation_id, token)
            serializer = FirstOwnerRegistrationSerializer(data={
                **credentials,
                "username": User.normalize_username(credentials["username"]),
                "email": record.recipient,
            })
            serializer.is_valid(raise_exception=True)
            user = serializer.save()
            _grant_first_ownership(organization, invitation, user)
            return user
    except IntegrityError as exc:
        cause = exc.__cause__
        constraint = getattr(getattr(cause, "diag", None), "constraint_name", None)
        if getattr(cause, "pgcode", None) == "23505" and constraint in {
            "auth_user_username_key", "accounts_emailverification_normalized_email_key",
        }:
            raise APIValidationError({
                "detail": "An account already uses this identity. Sign in or choose a different username."
            }) from None
        raise


def _grant_first_ownership(organization, invitation, user):
    membership = OrganizationMembership.objects.create(
        organization=organization, user=user, role=OrganizationMembership.ROLE_OWNER,
        status=OrganizationMembership.STATUS_ACTIVE,
    )
    invitation.consumed_at = timezone.now()
    invitation.token_digest = ""
    invitation.save(update_fields=["consumed_at", "token_digest"])
    _audit(organization, user, "organization.first_owner_invitation.accepted", "first_owner_invitation", invitation.pk)
    _audit(
        organization, user, "organization.membership.created", "organization_membership",
        membership.pk, role=membership.role, status=membership.status,
    )
