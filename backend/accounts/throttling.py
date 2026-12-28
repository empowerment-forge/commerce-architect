"""Account-wide, durable throttling for sensitive authenticated endpoints."""

from django.db import transaction
from rest_framework.throttling import UserRateThrottle

from .models import AccountSecurityState


class AccountSecurityThrottle(UserRateThrottle):
    """Preserve the configured rolling rate across Gunicorn workers and replicas.

    Serialize each reservation on the account's existing security-state row.
    Keep only the bounded history required by DRF's rolling-window calculation.
    As before, every authenticated request to this endpoint consumes an attempt.
    """

    history_field: str

    def allow_request(self, request, view):
        if self.rate is None:
            return True
        if not request.user.is_authenticated:
            self.history = []
            self.now = self.timer()
            return False

        with transaction.atomic():
            security, _ = AccountSecurityState.objects.select_for_update().get_or_create(
                user_id=request.user.pk
            )
            self.now = self.timer()
            cutoff = self.now - self.duration
            self.history = sorted(
                (
                    attempt
                    for attempt in getattr(security, self.history_field)
                    if attempt > cutoff
                ),
                reverse=True,
            )
            if len(self.history) >= self.num_requests:
                return False

            self.history.insert(0, self.now)
            setattr(security, self.history_field, self.history)
            security.save(update_fields=[self.history_field])
            return True


class OperatorReauthenticationThrottle(AccountSecurityThrottle):
    scope = "operator_reauthentication"
    history_field = "operator_reauthentication_attempts"


class FirstOwnerAcceptanceThrottle(AccountSecurityThrottle):
    scope = "first_owner_acceptance"
    history_field = "first_owner_acceptance_attempts"
