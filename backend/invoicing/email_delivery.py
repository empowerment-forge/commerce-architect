"""Reserve first, hand off outside the write transaction, then record the outcome."""

import logging
import os
import smtplib
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMessage, mailers
from django.core.mail.backends.locmem import EmailBackend as MemoryBackend
from django.core.mail.backends.smtp import EmailBackend as SMTPBackend
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from organizations.authorization import lock_operator_write
from organizations.permissions import INVOICES_SEND

from . import services
from .errors import InvoiceError
from .models import AttemptStatus, EmailAttempt, Status
from .presentation import display_number


logger = logging.getLogger(__name__)


def latest_attempt(invoice):
    return invoice.email_attempts.defer("recipient").order_by("-requested_at", "operation_id").first()


def expires_at(attempt):
    # Allow at least the worker timeout and configured SMTP socket timeout, plus recovery margin.
    smtp_timeout = settings.MAILERS["default"].get("OPTIONS", {}).get("timeout", 10)
    worker_timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
    return attempt.requested_at + timedelta(seconds=2 * max(30, worker_timeout, smtp_timeout or 0))


def effective_status(attempt):
    if attempt.status == AttemptStatus.PENDING and timezone.now() >= expires_at(attempt):
        return AttemptStatus.UNKNOWN
    return attempt.status


def timestamp(value):
    return value.isoformat().replace("+00:00", "Z") if value else None


def summary(attempt):
    if attempt is None:
        return None
    status = effective_status(attempt)
    resolved_at = attempt.resolved_at
    if status != attempt.status:
        resolved_at = expires_at(attempt)
    return {
        "operation_id": str(attempt.operation_id),
        "status": status,
        "requested_at": timestamp(attempt.requested_at),
        "resolved_at": timestamp(resolved_at),
    }


def resolve(context, attempt, status, resolved_at):
    attempt.status = status
    attempt.resolved_at = resolved_at
    attempt.save(update_fields=["status", "resolved_at"])
    services.audit(context, "email.resolved", attempt.invoice_id,
                   after={"attempt_id": str(attempt.operation_id), "status": status})


def clear_expired_pending(context, invoice):
    attempt = invoice.email_attempts.filter(status=AttemptStatus.PENDING).defer("recipient").first()
    if attempt:
        if effective_status(attempt) == AttemptStatus.PENDING:
            raise InvoiceError("invoice_email_in_progress")
        resolve(context, attempt, AttemptStatus.UNKNOWN, expires_at(attempt))


@sensitive_variables()
def delivery_connection():
    try:
        connection = mailers.create_connection("default")
        if isinstance(connection, SMTPBackend) and connection.timeout and not connection.fail_silently:
            return connection
        if isinstance(connection, MemoryBackend):
            return connection
    except Exception:
        pass
    raise InvoiceError("invoice_email_unavailable")


@sensitive_variables()
def verify_replay(attempt, context, recipient):
    if attempt.actor_id != context.membership.user_id or attempt.recipient != recipient:
        raise InvoiceError("operation_id_conflict")
    return attempt


@sensitive_variables()
@transaction.atomic
def reserve(request, organization_id, invoice_id, operation_id, recipient):
    context = services.authorize_write(request, organization_id, INVOICES_SEND)
    invoice = services.get_invoice(context, invoice_id, lock=True)
    existing = invoice.email_attempts.filter(pk=operation_id).first()
    if existing:
        return verify_replay(existing, context, recipient), None
    if EmailAttempt.objects.filter(pk=operation_id).exists():
        raise InvoiceError("operation_id_conflict")
    services.require_state(invoice, Status.ISSUED)
    clear_expired_pending(context, invoice)
    connection = delivery_connection()
    # The unique key also handles concurrent reuse across independent Organizations.
    try:
        with transaction.atomic():
            attempt = invoice.email_attempts.create(
                operation_id=operation_id, actor=context.membership.user, recipient=recipient,
            )
    except IntegrityError:
        if EmailAttempt.objects.filter(pk=operation_id).exists():
            raise InvoiceError("operation_id_conflict") from None
        raise
    services.audit(context, "email.requested", invoice.pk,
                   after={"attempt_id": str(operation_id), "status": AttemptStatus.PENDING})
    return attempt, (connection, context, invoice.number)


@sensitive_variables()
def handoff(connection, attempt, number):
    try:
        if isinstance(connection, SMTPBackend):
            connection.open()
        invoice = attempt.invoice
        content = services.official_bytes(invoice)
        identifier = f"Invoice {display_number(number)}"
        business = " ".join(invoice.letterhead["business_name"].split())
        message = EmailMessage(
            subject=f"{identifier} — {business}",
            body=f"Thank you for your business. Please find {identifier} attached.\n\n{business}",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[attempt.recipient],
        )
        message.attach(f"invoice-{display_number(number)}.pdf", content, "application/pdf")
        try:
            accepted = connection.send_messages([message])
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
            return AttemptStatus.FAILED
        except Exception:
            return AttemptStatus.UNKNOWN
        return AttemptStatus.SUBMITTED if accepted == 1 else AttemptStatus.FAILED
    except Exception:
        # Construction or retrieval failed before invoking transport.
        return AttemptStatus.FAILED
    finally:
        try:
            connection.close()
        except Exception:
            # Closing the connection cannot change an accepted submission.
            logger.warning("Invoice mail connection cleanup failed.")


@transaction.atomic
def record_outcome(request, context, attempt, status):
    # Persist the authorized handoff even if access changed during transport.
    # Acquire identity and scope locks before the invoice and outcome audit.
    lock_operator_write(request, context.organization.pk)
    invoice = services.get_invoice(context, attempt.invoice_id, lock=True)
    current = invoice.email_attempts.defer("recipient").get(pk=attempt.pk)
    if current.status == AttemptStatus.PENDING:
        resolve(context, current, status, timezone.now())
    return current


@sensitive_variables()
def submit(request, organization_id, invoice_id, operation_id, recipient):
    attempt, delivery = reserve(request, organization_id, invoice_id, operation_id, recipient)
    if delivery is None:
        return summary(attempt), False
    connection, context, number = delivery
    outcome = handoff(connection, attempt, number)
    try:
        result = record_outcome(request, context, attempt, outcome)
    except Exception:
        # The reservation stays durable. Another handoff remains blocked through expiry.
        logger.error("Invoice mail outcome could not be recorded.")
        raise InvoiceError("invoicing_unavailable") from None
    return summary(result), True
