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
from django.db import IntegrityError, connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import AccountSecurityState, EmailVerification
from accounts.services import issue_verification, verify_email
from catalog.models import ProductCommerceConfiguration
from organizations import bootstrap
from organizations.installation import (
    associate_primary_organization,
    get_primary_organization,
)
from organizations.models import (
    FirstOwnerInvitation,
    InstallationBootstrap,
    InstallationConfiguration,
    Organization,
    OrganizationAuditEvent,
    OrganizationMembership,
)

from tests.test_storefront_api import DEFAULT_HEADER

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
        organization = old_apps.get_model("organizations", "Organization").objects.create(name="Existing")
        old_apps.get_model("organizations", "InstallationConfiguration").objects.create(
            primary_organization_id=organization.pk,
        )
        old_apps.get_model("organizations", "OrganizationMembership").objects.create(
            user_id=user.pk, organization_id=organization.pk, role="owner", status="active",
        )
        old_apps.get_model("accounts", "AccountSecurityState").objects.create(
            user_id=user.pk, session_generation=3, operator_reauthentication_attempts=[1.0]
        )
        MigrationExecutor(connection).migrate(latest)
        primary = get_primary_organization()
        assert primary.pk == organization.pk
        assert primary.memberships.get().user_id == user.pk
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


def test_read_only_bootstrap_check_validates_inputs_and_delivery_without_consuming_stdin(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("bootstrap check must not read a password, create records or submit mail")

    client = APIClient()
    canonical = client.get("/api/installation/description/")
    alias = client.get("/api/storefront/description/")
    assert canonical.status_code == alias.status_code == 503
    assert canonical.json() == alias.json()

    with monkeypatch.context() as mock:
        mock.setattr("sys.stdin", None)
        mock.setattr("organizations.management.commands.bootstrap_installation.initialize", fail)
        mock.setattr("organizations.management.commands.bootstrap_installation.submit_invitation", fail)
        out = io.StringIO()
        call_command("bootstrap_installation", "--check", *ARGS[1:], stdout=out)
        assert json.loads(out.getvalue()) == {"state": "uninitialized"}
        assert not User.objects.exists()
        assert not Organization.objects.exists()

    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    call_command("bootstrap_installation", *ARGS, stdout=io.StringIO())
    monkeypatch.setattr("sys.stdin", None)
    monkeypatch.setattr("organizations.management.commands.bootstrap_installation.mail_connection", fail)
    invitation = FirstOwnerInvitation.objects.get()
    for expected in ("pending", "accepted"):
        out = io.StringIO()
        call_command("bootstrap_installation", "--check", *ARGS[1:], stdout=out)
        assert json.loads(out.getvalue())["state"] == expected
        assert RECIPIENT not in out.getvalue()
        with pytest.raises(CommandError) as conflict:
            call_command("bootstrap_installation", "--check", *ARGS[1:], owner_email="different@example.test")
        assert conflict.value.returncode == 3
        if expected == "pending":
            FirstOwnerInvitation.objects.filter(pk=invitation.pk).update(delivery="failed")
            with pytest.raises(CommandError) as needs_attention:
                call_command("bootstrap_installation", "--check", *ARGS[1:], stdout=io.StringIO())
            assert needs_attention.value.returncode == 4
            link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http"))
            token = parse_qs(urlsplit(link).fragment)["token"][0]
            response = client_for(owner()).post(URL, {
                "invitation": str(invitation.pk), "token": token, "confirmed": True,
            }, format="json")
            assert response.status_code == 204
    assert len(mail.outbox) == 1
    assert User.objects.count() == 2
    assert Organization.objects.count() == FirstOwnerInvitation.objects.count() == OrganizationMembership.objects.count() == 1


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


@pytest.mark.parametrize("username", ["ｏｗｎｅｒ@example.test", "ＯＷＮＥＲ@example.test"])
def test_normalized_username_cannot_collide_with_owner_email(username, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    with pytest.raises(CommandError, match="technical username must differ from the Owner email"):
        call_command("bootstrap_installation", *ARGS, technical_username=username,
                     owner_email="owner@example.test", stdout=io.StringIO())

    for model in (User, Organization, InstallationConfiguration, InstallationBootstrap,
                  FirstOwnerInvitation, OrganizationAuditEvent, OrganizationMembership,
                  AccountSecurityState, EmailVerification):
        assert not model.objects.exists()
    assert not getattr(mail, "outbox", [])


def test_normalized_username_is_validated_stored_and_compared():
    with pytest.raises(bootstrap.BootstrapInputError, match="valid Organization name and technical username"):
        inputs(technical_username="ﬃ" * 51)  # Normalizes to more than 150 characters.

    compatibility = inputs(technical_username="ｔｅｃｈｎｉｃａｌ-op")
    assert bootstrap.initialize(compatibility, PASSWORD) is not None
    record = InstallationBootstrap.objects.get()
    assert record.technical_user.username == record.original_technical_username == "technical-op"
    assert bootstrap.initialize(inputs(), None) is None
    assert bootstrap.initialize(compatibility, None) is None

    # Older installations recorded the input spelling even though Django stored NFKC.
    InstallationBootstrap.objects.update(original_technical_username="ｔｅｃｈｎｉｃａｌ-op")
    assert bootstrap.initialize(inputs(), None) is None
    assert User.objects.count() == FirstOwnerInvitation.objects.count() == 1
    assert OrganizationAuditEvent.objects.count() == 2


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
    assert client.get(access_url).json()["organizations"][0]["areas"] == ["contacts", "invoicing", "capabilities", "organization"]
    assert client.get(f"/api/operator/organizations/{organization.pk}/capabilities/").json()["capabilities"][0]["state"] == {
        "configured": False, "is_enabled": False, "is_publicly_shown": False,
    }
    technical = InstallationBootstrap.objects.get().technical_user
    assert client_for(technical).get(access_url).status_code == 403
    assert client.get("/api/installation/description/").json() == {"sections": [], **DEFAULT_HEADER}
    assert client.get("/api/products/").status_code == 404
    assert client.get("/api/installation/customer-identity/").json() == {"is_enabled": False}
    assert client.get(f"/api/operator/organizations/{organization.pk}/capabilities/ciam/").json()["state"] == {
        "configured": False, "is_enabled": False,
    }
    assert set(OrganizationAuditEvent.objects.filter(actor=user).values_list("action", flat=True)) == {
        "organization.first_owner_invitation.accepted", "organization.membership.created",
    }


@pytest.mark.parametrize("delivery,expired", [("submitted", False), ("failed", False), ("submitted", True)])
def test_public_description_reports_setup_until_ownership_is_accepted(issued, delivery, expired):
    invitation = FirstOwnerInvitation.objects.get(pk=issued.invitation_id)
    invitation.delivery = delivery
    if expired:
        invitation.expires_at = timezone.now() - timedelta(seconds=1)
    invitation.save()
    client = APIClient()
    for path in ("/api/installation/description/", "/api/storefront/description/"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json() == {"sections": [], "setup_pending": True}
        assert response["Cache-Control"] == "private, no-store"
    assert client.get("/api/products/").status_code == 404
    assert not OrganizationMembership.objects.exists()
    if not expired:
        assert post(client_for(owner()), issued).status_code == 204
        assert client.get("/api/installation/description/").json() == {"sections": [], **DEFAULT_HEADER}
        assert client.get("/api/storefront/description/").json() == {"sections": []}


def test_inconsistent_bootstrap_state_does_not_look_like_setup(issued):
    FirstOwnerInvitation.objects.all().delete()
    client = APIClient(raise_request_exception=False)
    response = client.get("/api/installation/description/")
    assert response.status_code == 500
    assert response["Cache-Control"] == "private, no-store"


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


@pytest.mark.parametrize("state", ["pending", "expired", "failed", "accepted"])
def test_initialized_command_reports_state_without_prompting_or_writing(issued, monkeypatch, state):
    invitation = FirstOwnerInvitation.objects.get()
    invitation.delivery = "failed" if state == "failed" else "submitted"
    if state == "expired":
        invitation.expires_at = timezone.now() - timedelta(seconds=1)
    invitation.save()
    if state == "accepted":
        user = owner()
        assert post(client_for(user), issued).status_code == 204
        user.email = "new-contact@example.test"
        user.save(update_fields=["email"])
    organization = get_primary_organization()
    organization.name = "Current name"
    organization.save(update_fields=["name"])

    def unexpected(*args, **kwargs):
        pytest.fail("Initialized bootstrap must not prompt, read passwords or open mail")

    monkeypatch.setattr("builtins.input", unexpected)
    monkeypatch.setattr("getpass.getpass", unexpected)
    monkeypatch.setattr("organizations.management.commands.bootstrap_installation.mail_connection", unexpected)
    tracked = (User, InstallationBootstrap, FirstOwnerInvitation, OrganizationMembership, OrganizationAuditEvent)
    before = [list(model.objects.values()) for model in tracked]
    out = io.StringIO()
    if state in {"failed", "expired"}:
        with pytest.raises(CommandError, match="--reissue --invitation-version") as error:
            call_command("bootstrap_installation", stdout=out)
        assert error.value.returncode == 4
    else:
        call_command("bootstrap_installation", stdout=out)
    output = out.getvalue()
    assert "Current name" in output and "technical-op" in output
    if state == "accepted":
        assert "ownership are already established" in output
        assert "new-contact@example.test" in output
        assert RECIPIENT not in output
    else:
        assert RECIPIENT in output and invitation.expires_at.isoformat() in output
        assert ("Invitation status: expired" if state == "expired" else "Invitation status: pending") in output
        assert f"Delivery status: {invitation.delivery}" in output
    assert status()["invitation_version"] == str(invitation.pk)
    assert [list(model.objects.values()) for model in tracked] == before


def test_ordinary_bootstrap_refuses_missing_provenance_or_invitation(issued, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Inconsistent installation must not prompt")

    monkeypatch.setattr("builtins.input", unexpected)
    FirstOwnerInvitation.objects.all().delete()
    assert status()["state"] == "inconsistent"
    with pytest.raises(CommandError, match="inconsistent state"):
        call_command("bootstrap_installation")
    InstallationBootstrap.objects.all().delete()
    assert status()["state"] == "existing_installation"
    with pytest.raises(CommandError, match="without bootstrap provenance"):
        call_command("bootstrap_installation")


ONBOARDING_ROOT = "/api/operator/first-owner-invitations/"


def invitation_payload(issued, **fields):
    return {"invitation": str(issued.invitation_id), "token": issued.token, **fields}


def register_owner(client, issued, **fields):
    return client.post(ONBOARDING_ROOT + "register/", invitation_payload(issued, **{
        "username": "new-owner", "password": PASSWORD, "password_confirmation": PASSWORD,
        "confirmed": True, **fields,
    }), format="json", REMOTE_ADDR="192.0.2.10")


@pytest.fixture
def onboarding_cache():
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


def test_invitation_preview_and_new_owner_registration(onboarding_cache):
    issued = bootstrap.initialize(inputs(), PASSWORD)
    bootstrap.submit_invitation(issued, bootstrap.mail_connection())
    assert len(mail.outbox) == 1
    client = APIClient()
    preview_url = ONBOARDING_ROOT + "preview/"
    assert client.get(preview_url).status_code == 405
    assert client.post(preview_url, invitation_payload(issued, token="A" * 43), format="json").status_code == 403
    preview = client.post(preview_url, invitation_payload(issued), format="json")
    assert preview.json() == {"organization_name": "Test Shop", "email": RECIPIENT}
    assert "no-store" in preview["Cache-Control"]
    assert register_owner(client, issued, confirmed=False).status_code == 400
    assert register_owner(client, issued, password_confirmation="different").status_code == 400
    assert User.objects.count() == 1
    assert not EmailVerification.objects.exists()
    assert not OrganizationMembership.objects.exists()
    assert OrganizationAuditEvent.objects.count() == 2
    assert FirstOwnerInvitation.objects.get().consumed_at is None
    response = register_owner(client, issued, email="other@example.test")
    assert response.status_code == 201, response.json()
    assert "no-store" in response["Cache-Control"]
    assert response.cookies["refresh_token"]["httponly"]
    assert len(mail.outbox) == 1
    user = User.objects.get(username="new-owner")
    assert user.check_password(PASSWORD)
    assert not user.is_staff and not user.is_superuser
    verification = EmailVerification.objects.get(user=user)
    assert user.email == verification.normalized_email == RECIPIENT
    assert verification.verified_at and not verification.token_digest
    assert OrganizationMembership.objects.get(user=user).role == "owner"
    invitation = FirstOwnerInvitation.objects.get()
    assert invitation.consumed_at and not invitation.token_digest
    assert OrganizationAuditEvent.objects.filter(actor=user).count() == 2
    assert not ProductCommerceConfiguration.objects.exists()

    assert client.get("/api/operator/access-context/", HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}").status_code == 200
    assert client.post("/api/auth/refresh/").status_code == 200
    assert client.post("/api/auth/token/", {"username": RECIPIENT, "password": PASSWORD}).status_code == 200
    replay = register_owner(client, issued, username="replay")
    assert replay.status_code == 403 and "refresh_token" not in replay.cookies
    assert not User.objects.filter(username="replay").exists()


@pytest.mark.parametrize("verified", [True, False])
def test_invitation_cannot_register_over_existing_account(issued, onboarding_cache, verified):
    existing = owner(verified=verified)
    response = register_owner(APIClient(), issued)
    assert response.status_code == 400 and "refresh_token" not in response.cookies
    assert User.objects.count() == 2
    assert not OrganizationMembership.objects.exists()
    accepted = post(client_for(existing), issued)
    assert accepted.status_code == (204 if verified else 403)
    assert User.objects.get(pk=existing.pk).password == existing.password


def test_new_owner_rollback_preserves_invitation(issued, onboarding_cache, monkeypatch):
    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit failure")

    client = APIClient()
    with monkeypatch.context() as patch:
        patch.setattr(bootstrap, "append_audit_event", fail_audit)
        with pytest.raises(RuntimeError, match="simulated audit failure"):
            register_owner(client, issued)
    assert "refresh_token" not in client.cookies
    assert User.objects.count() == 1
    assert not AccountSecurityState.objects.exists()
    assert not EmailVerification.objects.exists()
    assert not OrganizationMembership.objects.exists()
    assert OrganizationAuditEvent.objects.count() == 2
    assert FirstOwnerInvitation.objects.get().consumed_at is None
    assert register_owner(client, issued).status_code == 201


def test_new_owner_concurrent_submissions_issue_only_one_session(issued, onboarding_cache):
    results = concurrent(
        lambda username: register_owner(APIClient(), issued, username=username),
        ["first-candidate", "second-candidate"],
    )
    assert sorted(response.status_code for response in results) == [201, 403]
    assert sum("refresh_token" in response.cookies for response in results) == 1
    assert EmailVerification.objects.count() == OrganizationMembership.objects.count() == 1
    assert OrganizationAuditEvent.objects.count() == 4


def test_anonymous_redemption_keeps_existing_throttle_and_origin_controls(issued, onboarding_cache):
    client = APIClient()
    payload = invitation_payload(
        issued, confirmed=True, username="new-owner", password=PASSWORD, password_confirmation=PASSWORD,
    )
    assert client.post(
        ONBOARDING_ROOT + "register/", payload, format="json", HTTP_ORIGIN="https://other.example.test"
    ).status_code == 403
    for _ in range(5):
        assert register_owner(client, issued, token="A" * 43).status_code == 403
    assert register_owner(client, issued).status_code == 429
    assert not EmailVerification.objects.exists()
    assert FirstOwnerInvitation.objects.get().consumed_at is None


@pytest.mark.parametrize("state", ["expired", "superseded"])
def test_invalidated_link_cannot_preview_or_register(issued, onboarding_cache, state):
    if state == "expired":
        FirstOwnerInvitation.objects.filter(pk=issued.invitation_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
    else:
        bootstrap.replace_invitation(issued.invitation_id, recipient="corrected@example.test")
    client = APIClient()
    assert client.post(
        ONBOARDING_ROOT + "preview/", invitation_payload(issued), format="json"
    ).status_code == 403
    assert register_owner(client, issued).status_code == 403
    assert User.objects.count() == 1
    assert not OrganizationMembership.objects.exists()


def test_new_owner_redemption_serializes_with_recipient_correction(issued, onboarding_cache):
    def operation(action):
        if action == "register":
            return register_owner(APIClient(), issued).status_code
        try:
            bootstrap.replace_invitation(issued.invitation_id, recipient="corrected@example.test")
            return 200
        except bootstrap.BootstrapConflict:
            return 409

    assert concurrent(operation, ["register", "correct"]) in ([201, 409], [403, 200])
    original = FirstOwnerInvitation.objects.get(pk=issued.invitation_id)
    assert bool(original.consumed_at) != bool(original.superseded_at)
    assert OrganizationMembership.objects.count() == int(bool(original.consumed_at))
