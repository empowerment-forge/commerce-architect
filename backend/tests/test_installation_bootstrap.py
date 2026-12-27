import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import User, UserManager
from django.core import mail
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import AccountSecurityState, EmailVerification
from accounts.services import issue_verification, verify_email
from catalog.models import ProductCommerceConfiguration
from organizations import bootstrap
from organizations.installation import associate_primary_organization, get_primary_organization
from organizations.models import (
    FirstOwnerInvitation,
    InstallationBootstrap,
    Organization,
    OrganizationAuditEvent,
    OrganizationMembership,
)

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "Disposable-test-credential-18$"
RECIPIENT = "first@example.test"
URL = "/api/operator/first-owner-invitations/accept/"
ARGS = [
    "--no-input", "--organization-name", "Test Shop", "--technical-username",
    "technical-op", "--owner-email", RECIPIENT,
]


def inputs(**overrides):
    return bootstrap.BootstrapInputs.validated(**{
        "organization_name": "Test Shop",
        "technical_username": "technical-op",
        "recipient": RECIPIENT,
        **overrides,
    })


@pytest.fixture
def issued():
    return bootstrap.initialize(inputs(), PASSWORD)


def owner(email=RECIPIENT, *, verified=True, active=True, username="first"):
    user = User.objects.create_user(username, email, PASSWORD, is_active=active)
    verification = EmailVerification.objects.create(user=user, normalized_email=email)
    if verified:
        issued = issue_verification(verification)
        verify_email(verification.pk, issued.token)
    return user


def client_for(user, generation=0):
    client = APIClient()
    token = AccessToken.for_user(user)
    token["session_generation"] = generation
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def post(client, issued, **fields):
    return client.post(URL, {
        "invitation": str(issued.invitation_id), "token": issued.token, "confirmed": True, **fields,
    }, format="json")


def status():
    out = io.StringIO()
    call_command("bootstrap_installation", "--status", stdout=out)
    return json.loads(out.getvalue())


def concurrent(operation, values):
    barrier = Barrier(len(values))

    def worker(value):
        try:
            barrier.wait(timeout=10)
            return operation(value)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(values)) as pool:
        jobs = [pool.submit(worker, value) for value in values]
        return [job.result(timeout=20) for job in jobs]


def test_schema_migration_preserves_existing_association_security_and_membership():
    previous = [("organizations", "0004_installationconfiguration"),
                ("accounts", "0004_accountsecuritystate_operator_reauthentication_attempts")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate(previous)
    try:
        old_apps = executor.loader.project_state(previous).apps
        user = User.objects.create_user("existing")
        organization = Organization.objects.create(name="Existing")
        associate_primary_organization(organization)
        OrganizationMembership.objects.create(user=user, organization=organization, role="owner", status="active")
        old_apps.get_model("accounts", "AccountSecurityState").objects.create(
            user_id=user.pk, session_generation=3, operator_reauthentication_attempts=[1.0]
        )
        MigrationExecutor(connection).migrate(latest)
        assert get_primary_organization() == organization
        assert organization.memberships.get().user_id == user.pk
        assert user.security_state.session_generation == 3
        assert user.security_state.operator_reauthentication_attempts == [1.0]
        assert user.security_state.first_owner_acceptance_attempts == []
        assert not InstallationBootstrap.objects.exists()
        assert status()["state"] == "existing_installation"
    finally:
        MigrationExecutor(connection).migrate(latest)


def test_unattended_command_delivers_private_link_and_matching_rerun_reads_no_password(monkeypatch):
    assert status() == {"state": "uninitialized"}
    out = io.StringIO()
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    call_command("bootstrap_installation", *ARGS, stdout=out)
    technical = User.objects.get()
    record = InstallationBootstrap.objects.get()
    assert technical.is_active and technical.is_staff and technical.is_superuser
    assert technical.check_password(PASSWORD) and technical.email == ""
    assert record.technical_user == technical
    assert get_primary_organization().name == "Test Shop"
    assert not OrganizationMembership.objects.exists()
    assert not ProductCommerceConfiguration.objects.exists()
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [RECIPIENT]
    link = urlsplit(next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http")))
    assert not link.query and link.path == bootstrap.ACCEPTANCE_PATH
    token = parse_qs(link.fragment)["token"][0]
    assert FirstOwnerInvitation.objects.get().token_digest == bootstrap.token_digest(token)

    class NoRead(io.StringIO):
        def readline(self, *args):
            pytest.fail("the retry must not consume stdin")

    monkeypatch.setattr("sys.stdin", NoRead())
    call_command("bootstrap_installation", *ARGS, stdout=out)
    assert len(mail.outbox) == 1
    assert all(value not in out.getvalue() for value in [PASSWORD, token, RECIPIENT, "technical-op"])
    assert OrganizationAuditEvent.objects.count() == 2
    assert status()["delivery"] == "submitted"

    with pytest.raises(CommandError) as conflict:
        call_command("bootstrap_installation", *ARGS, owner_email="different@example.test")
    assert conflict.value.returncode == 3
    assert User.objects.get().password == technical.password


def test_interactive_command_uses_hidden_confirmation(monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["Interactive", "technical-interactive", RECIPIENT])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    replies = iter([PASSWORD, PASSWORD])
    prompts = []

    def hidden(prompt):
        prompts.append(prompt)
        return next(replies)

    monkeypatch.setattr("getpass.getpass", hidden)
    call_command("bootstrap_installation", stdout=io.StringIO())
    assert prompts == ["Technical password: ", "Confirm technical password: "]
    assert User.objects.get().check_password(PASSWORD)
    assert get_primary_organization().name == "Interactive"


@pytest.mark.parametrize("existing", ["user", "organization", "associated"])
def test_refuses_existing_state(existing):
    if existing == "user":
        User.objects.create_user("existing")
    else:
        organization = Organization.objects.create(name="Existing")
        if existing == "associated":
            associate_primary_organization(organization)
    with pytest.raises(bootstrap.BootstrapConflict):
        bootstrap.initialize(inputs(), PASSWORD)
    assert not InstallationBootstrap.objects.exists()
    assert not FirstOwnerInvitation.objects.exists()


def test_invalid_password_and_console_mail_stop_before_writes(settings, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("12345678\n"))
    with pytest.raises(CommandError, match="password validators"):
        call_command("bootstrap_installation", *ARGS)
    settings.MAILERS = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}
    with pytest.raises(CommandError, match="private invitation mail"):
        call_command("bootstrap_installation", *ARGS)
    assert not User.objects.exists()


def test_missing_migrations_stop_before_writes(monkeypatch):
    monkeypatch.setattr(MigrationExecutor, "migration_plan", lambda self, targets: [object()])
    with pytest.raises(CommandError, match="Apply all"):
        call_command("bootstrap_installation", "--status")


def test_initialization_rolls_back_everything_when_audit_fails(monkeypatch):
    def failure(**kwargs):
        raise IntegrityError("internal diagnostic")

    with monkeypatch.context() as patch:
        patch.setattr(bootstrap, "append_audit_event", failure)
        with pytest.raises(IntegrityError):
            bootstrap.initialize(inputs(), PASSWORD)
    assert not User.objects.exists()
    assert not Organization.objects.exists()
    assert status()["state"] == "uninitialized"
    assert bootstrap.initialize(inputs(), PASSWORD) is not None


@pytest.mark.parametrize("different", [False, True])
def test_concurrent_initializers_converge_on_one_installation(different, monkeypatch):
    plans = [inputs(), inputs(technical_username="other" if different else "technical-op")]
    both_validated_freshness = Barrier(2)
    original_create = UserManager.create_superuser

    def create_after_both_workers_enter(manager, *args, **kwargs):
        both_validated_freshness.wait(timeout=10)
        return original_create(manager, *args, **kwargs)

    monkeypatch.setattr(UserManager, "create_superuser", create_after_both_workers_enter)

    def start(plan):
        try:
            return "created" if bootstrap.initialize(plan, PASSWORD) else "retry"
        except bootstrap.BootstrapConflict:
            return "conflict"

    expected = ["conflict", "created"] if different else ["created", "retry"]
    assert sorted(concurrent(start, plans)) == expected
    for model in (User, Organization, InstallationBootstrap, FirstOwnerInvitation):
        assert model.objects.count() == 1


def test_mail_failure_and_interruption_require_explicit_versioned_reissue(issued, monkeypatch):
    assert status()["delivery"] == "unknown"
    assert bootstrap.initialize(inputs(), PASSWORD) is None

    def mail_failed(*args, **kwargs):
        raise OSError("sensitive transport detail")

    with monkeypatch.context() as patch:
        mailer = bootstrap.mail_connection()
        patch.setattr(mailer, "send_messages", mail_failed)
        bootstrap.submit_invitation(issued, mailer)
    assert status()["delivery"] == "failed"
    with pytest.raises(bootstrap.BootstrapConflict, match="60 seconds"):
        bootstrap.replace_invitation(issued.invitation_id)
    FirstOwnerInvitation.objects.update(issued_at=timezone.now() - timedelta(seconds=61))

    def reissue(version):
        try:
            return bootstrap.replace_invitation(version)
        except bootstrap.BootstrapConflict:
            return None

    winners = [result for result in concurrent(reissue, [issued.invitation_id] * 2) if result]
    assert len(winners) == 1
    new = winners[0]
    bootstrap.submit_invitation(new, bootstrap.mail_connection())
    assert status()["delivery"] == "submitted"
    assert status()["invitation_version"] == str(new.invitation_id)
    assert len(mail.outbox) == 1
    candidate = client_for(owner())
    assert post(candidate, issued).status_code == 403
    assert post(candidate, new).status_code == 204


def test_receipt_write_interruption_can_leave_usable_submitted_link(issued, monkeypatch):
    from django.db.models.query import QuerySet

    with monkeypatch.context() as patch:
        def failed_update(*args, **kwargs):
            raise IntegrityError("simulated interrupted delivery receipt")

        patch.setattr(QuerySet, "update", failed_update)
        with pytest.raises(IntegrityError):
            bootstrap.submit_invitation(issued, bootstrap.mail_connection())
    assert len(mail.outbox) == 1
    assert status()["delivery"] == "unknown"
    assert post(client_for(owner()), issued).status_code == 204


def test_correction_invalidates_previous_recipient_and_keeps_original_retry(issued):
    new_email = "corrected@example.test"
    call_command("bootstrap_installation", "--correct-recipient", "--owner-email", new_email,
                 "--invitation-version", str(issued.invitation_id), stdout=io.StringIO())
    assert bootstrap.initialize(inputs(), PASSWORD) is None
    record = InstallationBootstrap.objects.get()
    assert (record.original_recipient, record.recipient) == (RECIPIENT, new_email)
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [new_email]
    fragment = parse_qs(urlsplit(next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http"))).fragment)
    assert post(client_for(owner()), issued).status_code == 403
    corrected = owner(new_email, username="corrected")
    assert post(client_for(corrected), issued, invitation=fragment["invitation"][0],
                token=fragment["token"][0]).status_code == 204
    with pytest.raises(bootstrap.BootstrapConflict):
        bootstrap.replace_invitation(status()["invitation_version"], recipient="again@example.test")
    event = OrganizationAuditEvent.objects.get(action="organization.first_owner_invitation.recipient_corrected")
    assert event.actor == record.technical_user
    assert event.after_state == {"origin": "installation_bootstrap"}


@pytest.mark.parametrize("failure", [
    "wrong_email", "unverified", "inactive", "stale", "issuer_inactive", "issuer_demoted",
    "organization_inactive", "existing_membership", "changed_email", "expired", "tampered",
    "explicit_confirmation", "staff",
])
def test_acceptance_denials_preserve_invitation_and_audit(issued, failure):
    user = owner(
        "another@example.test" if failure == "wrong_email" else RECIPIENT,
        verified=failure != "unverified", active=failure != "inactive",
    )
    organization = get_primary_organization()
    technical = InstallationBootstrap.objects.get().technical_user
    if failure == "stale":
        AccountSecurityState.objects.create(user=user, session_generation=1)
    if failure in {"issuer_inactive", "issuer_demoted"}:
        User.objects.filter(pk=technical.pk).update(
            **({"is_active": False} if failure == "issuer_inactive" else {"is_superuser": False})
        )
    if failure == "organization_inactive":
        Organization.objects.filter(pk=organization.pk).update(status="inactive")
    if failure == "existing_membership":
        OrganizationMembership.objects.create(user=user, organization=organization, role="staff", status="revoked")
    if failure == "changed_email":
        User.objects.filter(pk=user.pk).update(email="changed@example.test")
    if failure == "expired":
        FirstOwnerInvitation.objects.update(expires_at=timezone.now())
    if failure == "staff":
        User.objects.filter(pk=user.pk).update(is_staff=True)
    fields = {"token": "z" * 43} if failure == "tampered" else {}
    if failure == "explicit_confirmation":
        fields["confirmed"] = False
    response = post(client_for(user), issued, **fields)
    assert response.status_code in {400, 401, 403}
    assert "no-store" in response["Cache-Control"]
    assert FirstOwnerInvitation.objects.get().consumed_at is None
    assert OrganizationAuditEvent.objects.count() == 2
    assert not OrganizationMembership.objects.filter(role="owner").exists()


def test_acceptance_is_transactional_and_management_requires_no_capabilities(issued, monkeypatch):
    user = owner()
    client = client_for(user)
    access_url = "/api/operator/access-context/"
    assert client.get(access_url).status_code == 403
    with monkeypatch.context() as patch:
        def audit_failure(*args, **kwargs):
            raise IntegrityError("audit unavailable")

        patch.setattr(bootstrap, "append_audit_event", audit_failure)
        with pytest.raises(IntegrityError):
            post(client, issued)
    assert not OrganizationMembership.objects.exists()
    assert FirstOwnerInvitation.objects.get().consumed_at is None

    assert post(client, issued).status_code == 204
    assert post(client, issued).status_code == 403
    assert FirstOwnerInvitation.objects.get().token_digest == ""
    assert OrganizationMembership.objects.get().user == user
    organization = get_primary_organization()
    assert client.get(access_url).json()["organizations"][0]["areas"] == ["organization", "capabilities"]
    assert client.get(f"/api/operator/organizations/{organization.pk}/capabilities/").json()["capabilities"][0]["state"] == {
        "configured": False, "is_enabled": False, "is_publicly_shown": False,
    }
    technical = InstallationBootstrap.objects.get().technical_user
    assert client_for(technical).get(access_url).status_code == 403
    assert client.get("/api/storefront/description/").json() == {"sections": []}
    assert client.get("/api/products/").status_code == 404
    assert set(OrganizationAuditEvent.objects.filter(actor=user).values_list("action", flat=True)) == {
        "organization.first_owner_invitation.accepted", "organization.membership.created",
    }


def test_acceptance_throttle_and_concurrent_double_submission(issued):
    user = owner()
    assert sorted(concurrent(lambda _: post(client_for(user), issued).status_code, [0, 1])) == [204, 403]
    assert OrganizationMembership.objects.count() == 1
    client = client_for(user)
    for _ in range(3):
        assert post(client, issued).status_code == 403
    assert post(client, issued).status_code == 429
    assert len(AccountSecurityState.objects.get(user=user).first_owner_acceptance_attempts) == 5


def test_concurrent_acceptance_and_correction_never_grants_superseded_link(issued):
    user = owner()

    def race(operation):
        if operation == "accept":
            return post(client_for(user), issued).status_code
        try:
            bootstrap.replace_invitation(issued.invitation_id, recipient="new@example.test")
            return "corrected"
        except bootstrap.BootstrapConflict:
            return "conflict"

    result = concurrent(race, ["accept", "correct"])
    assert result in ([204, "conflict"], [403, "corrected"])
    assert OrganizationMembership.objects.count() == (result[0] == 204)
