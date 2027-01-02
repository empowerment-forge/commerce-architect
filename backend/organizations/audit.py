"""Allowlisted append-only Organization audit events."""

import re
from uuid import UUID, uuid4

from django.db import transaction

from .models import OrganizationAuditEvent


ALLOWED_AUDIT_ACTIONS = frozenset(
    {
        "organization.bootstrap.created",
        "organization.first_owner_invitation.issued",
        "organization.first_owner_invitation.reissued",
        "organization.first_owner_invitation.recipient_corrected",
        "organization.first_owner_invitation.accepted",
        "organization.membership.created",
        "organization.membership.updated",
        "organization.membership.revoked",
        "organization.settings.updated",
        "product_commerce.configuration.updated",
        "product_commerce.product.created",
        "product_commerce.product.updated",
        "ciam.configuration.updated",
        "contacts.contact.created",
        "contacts.contact.updated",
        "contacts.contact.deleted",
        "invoicing.settings.updated",
        "invoicing.tax_profile.created",
        "invoicing.tax_profile.updated",
        "invoicing.tax_profile.archived",
        "invoicing.invoice.created",
        "invoicing.invoice.updated",
        "invoicing.invoice.deleted",
        "invoicing.invoice.duplicated",
        "invoicing.invoice.issued",
        "invoicing.invoice.voided",
        "invoicing.email.requested",
        "invoicing.email.resolved",
    }
)
ALLOWED_AUDIT_TARGET_TYPES = frozenset(
    {
        "installation_bootstrap",
        "first_owner_invitation",
        "organization_membership",
        "organization_settings",
        "product_commerce_configuration",
        "product",
        "ciam_configuration",
        "contact",
        "invoice",
        "invoice_settings",
        "invoice_tax_profile",
    }
)
_FORBIDDEN_STATE_KEY_PARTS = frozenset(
    {
        "auth",
        "card",
        "credential",
        "cvv",
        "password",
        "payment",
        "pin",
        "secret",
        "session",
        "token",
    }
)


def _assert_safe_state(value):
    if isinstance(value, dict):
        for key, child in value.items():
            # Split acronym and camelCase boundaries before case-folding.
            normalized = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", str(key))
            normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", normalized)
            key_parts = re.split(r"[^a-z0-9]+", normalized.casefold())
            if _FORBIDDEN_STATE_KEY_PARTS.intersection(key_parts):
                raise ValueError("Audit state contains a credential-like key.")
            _assert_safe_state(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_safe_state(child)


def append_audit_event(
    *,
    organization,
    actor,
    action,
    target_type,
    target_identifier,
    before_state=None,
    after_state=None,
    reason="",
    operation_id=None,
):
    """Append one successful event inside the caller's transaction."""
    if transaction.get_autocommit():
        raise RuntimeError("Audit events require the caller's surrounding transaction.")
    if action not in ALLOWED_AUDIT_ACTIONS:
        raise ValueError("Unsupported audit action.")
    if target_type not in ALLOWED_AUDIT_TARGET_TYPES:
        raise ValueError("Unsupported audit target type.")
    if not isinstance(target_identifier, str) or not target_identifier.strip():
        raise ValueError("Audit target identifier is required.")
    if len(target_identifier) > 255:
        raise ValueError("Audit target identifier is too long.")
    if not isinstance(reason, str) or len(reason) > 255:
        raise ValueError("Audit reason is invalid.")
    before_state = {} if before_state is None else before_state
    after_state = {} if after_state is None else after_state
    if not isinstance(before_state, dict) or not isinstance(after_state, dict):
        raise ValueError("Audit state must be an object.")
    if target_type == "contact" and (before_state or after_state or reason):
        raise ValueError("Contact audit events cannot contain state or a reason.")
    if target_type == "product" and (
        reason or any(key != "is_active" or type(value) is not bool
                      for state in (before_state, after_state) for key, value in state.items())
    ):
        raise ValueError("Product audit events can contain only active status metadata.")
    if target_type in {"invoice", "invoice_settings", "invoice_tax_profile"}:
        safe_keys = {"status", "revision", "number", "source_id", "attempt_id"} if target_type == "invoice" else set()
        if reason or before_state.keys() - safe_keys or after_state.keys() - safe_keys:
            raise ValueError("Invoicing audit events require allowlisted metadata.")
    _assert_safe_state(before_state)
    _assert_safe_state(after_state)
    if operation_id is None:
        operation_id = uuid4()
    if not isinstance(operation_id, UUID):
        raise ValueError("operation_id must be a UUID.")
    return OrganizationAuditEvent.objects.create(
        organization=organization,
        actor=actor,
        operation_id=operation_id,
        action=action,
        target_type=target_type,
        target_identifier=target_identifier,
        outcome=OrganizationAuditEvent.OUTCOME_SUCCEEDED,
        before_state=before_state,
        after_state=after_state,
        reason=reason,
    )
