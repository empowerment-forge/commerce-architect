import getpass
import json
import sys
import warnings
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.db.migrations.executor import MigrationExecutor
from django.views.decorators.debug import sensitive_variables

from organizations.bootstrap import (
    BootstrapConflict,
    BootstrapInputError,
    BootstrapInputs,
    BootstrapPrerequisiteError,
    bootstrap_status,
    initialize,
    mail_connection,
    needs_initialization,
    replace_invitation,
    submit_invitation,
)


class Command(BaseCommand):
    help = "Initialize a fresh installation or administer its pending first-Owner invitation."

    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group()
        operation.add_argument("--check", action="store_true", help="Verify bootstrap inputs and state without writes.")
        operation.add_argument("--status", action="store_true", help="Read bootstrap status.")
        operation.add_argument("--reissue", action="store_true", help="Replace a pending invitation.")
        operation.add_argument("--correct-recipient", action="store_true", help="Correct a pending recipient.")
        parser.add_argument("--no-input", action="store_true", help="Read the initial password from protected stdin.")
        parser.add_argument("--organization-name")
        parser.add_argument("--technical-username")
        parser.add_argument("--owner-email")
        parser.add_argument("--invitation-version", help="UUID shown by --status.")

    def handle(self, *args, **options):
        try:
            self.run_operation(options)
        except BootstrapPrerequisiteError as exc:
            raise CommandError(str(exc), returncode=1) from None
        except (BootstrapInputError, EOFError, KeyboardInterrupt, UnicodeError) as exc:
            if isinstance(exc, BootstrapInputError):
                message = str(exc)
            else:
                message = "Bootstrap input was interrupted or invalid."
            raise CommandError(message, returncode=2) from None
        except BootstrapConflict as exc:
            raise CommandError(str(exc), returncode=3) from None
        except DatabaseError:
            raise CommandError("Bootstrap database operation failed. Verify the target and check status.") from None

    @sensitive_variables()
    def run_operation(self, options):
        self.validate_options(options)
        if connection.vendor != "postgresql":
            raise BootstrapPrerequisiteError("Bootstrap requires PostgreSQL.")
        executor = MigrationExecutor(connection)
        try:
            executor.loader.check_consistent_history(connection)
        except InconsistentMigrationHistory:
            raise BootstrapPrerequisiteError("Resolve the inconsistent application migration history.") from None
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise BootstrapPrerequisiteError("Apply all application migrations before bootstrapping.")

        if options["status"]:
            self.write_status()
            return

        if options["check"]:
            self.require_all_inputs(options)
            if needs_initialization(self.read_inputs(options)):
                mail_connection()
            else:
                current = bootstrap_status(include_contacts=True)
                if current["state"] in {"existing_installation", "inconsistent", "uninitialized"}:
                    raise BootstrapConflict("Installation state is inconsistent or changed. Review bootstrap status.")
                if current["state"] == "accepted" and not current["owners"]:
                    raise CommandError("No current active Owner was found. Review the installation.", returncode=4)
            self.write_status(check_delivery=True)
            return

        if options["reissue"] or options["correct_recipient"]:
            try:
                version = UUID(options["invitation_version"] or "")
            except ValueError:
                raise BootstrapInputError("Supply the invitation version displayed by --status.") from None
            mailer = mail_connection()
            issued = replace_invitation(version, recipient=options["owner_email"])
        else:
            explicit_inputs = any(options[key] is not None for key in (
                "organization_name", "technical_username", "owner_email"
            ))
            current = bootstrap_status(include_contacts=not options["no_input"])
            if current["state"] != "uninitialized":
                if current["state"] in {"existing_installation", "inconsistent"}:
                    raise BootstrapConflict(
                        "Existing installation without bootstrap provenance or inconsistent state. "
                        "Review the installation before proceeding."
                    )
                if explicit_inputs:
                    self.require_all_inputs(options)
                    needs_initialization(self.read_inputs(options))
                if options["no_input"]:
                    self.write_status(check_delivery=True)
                else:
                    self.write_installation(current)
                return
            inputs = self.read_inputs(options)
            if not needs_initialization(inputs):
                self.write_status(check_delivery=True)
                return
            mailer = mail_connection()
            password = self.read_password(options["no_input"])
            issued = initialize(inputs, password)

        if issued is not None:
            submit_invitation(issued, mailer)
        self.write_status(check_delivery=True)

    def validate_options(self, options):
        if options["status"]:
            if any(options[key] is not None for key in (
                "organization_name", "technical_username", "owner_email", "invitation_version"
            )):
                raise BootstrapInputError("Status takes no installation or invitation inputs.")
        elif options["reissue"] or options["correct_recipient"]:
            if options["organization_name"] is not None or options["technical_username"] is not None:
                raise BootstrapInputError("Invitation operations do not take initial installation inputs.")
            if (options["owner_email"] is not None) != options["correct_recipient"]:
                raise BootstrapInputError("Specify --owner-email only when correcting the recipient.")
        elif options["invitation_version"] is not None:
            raise BootstrapInputError("Specify an invitation version only for reissue or correction.")

    def require_all_inputs(self, options):
        if any(options[key] is None for key in ("organization_name", "technical_username", "owner_email")):
            raise BootstrapInputError("Supply the Organization name, technical username and Owner email.")

    def write_installation(self, current):
        self.stdout.write(f"Organization: {current['organization_name']}")
        self.stdout.write(f"Technical administrator: {current['technical_username']}")
        if current["state"] == "accepted":
            if not current["owners"]:
                raise CommandError(
                    "Ownership was accepted, but no current active Owner was found. Review the installation.",
                    returncode=4,
                )
            self.stdout.write("Installation and ownership are already established.")
            for username, email in current["owners"]:
                self.stdout.write(f"Owner: {username} ({email or 'email unavailable'})")
            return

        state, delivery = current["state"], current["delivery"]
        self.stdout.write("Installation is initialized. Ownership is pending.")
        self.stdout.write(f"Invited Owner email: {current['recipient']}")
        self.stdout.write(f"Invitation status: {state}")
        self.stdout.write(f"Delivery status: {delivery}")
        self.stdout.write(f"Expiration: {current['expires_at']}")
        if state == "ineligible":
            advice = "Review the primary Organization and issuing technical administrator before recovery."
        elif state == "expired" or delivery == "failed":
            advice = (
                "Check delivery settings and run --status for the invitation version. "
                "Use --reissue --invitation-version VERSION after the cooldown."
            )
        elif delivery == "unknown":
            advice = (
                "Check the invited inbox first. If replacement is needed, get the version with --status "
                "and use --reissue --invitation-version VERSION after the cooldown."
            )
        else:
            return
        raise CommandError(advice, returncode=4)

    def read_inputs(self, options):
        fields = (
            ("organization_name", "Organization name"),
            ("technical_username", "Technical username"),
            ("owner_email", "First Owner email"),
        )
        values = []
        for key, label in fields:
            value = options[key]
            if value is None:
                if options["no_input"] or not sys.stdin.isatty():
                    raise BootstrapInputError("Supply the Organization name, technical username and Owner email.")
                value = input(f"{label}: ")
            values.append(value)
        return BootstrapInputs.validated(*values)

    @sensitive_variables()
    def read_password(self, unattended):
        if unattended:
            if sys.stdin.isatty():
                raise BootstrapInputError("Unattended password input requires protected non-TTY stdin.")
            password = sys.stdin.readline(4098).removesuffix("\n").removesuffix("\r")
        else:
            if not sys.stdin.isatty():
                raise BootstrapInputError("Use a terminal or --no-input with protected stdin.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                try:
                    password = getpass.getpass("Technical password: ")
                    confirmation = getpass.getpass("Confirm technical password: ")
                except getpass.GetPassWarning:
                    raise BootstrapInputError("A terminal with hidden password input is required.") from None
            if password != confirmation:
                raise BootstrapInputError("The technical passwords do not match.")
        if not password or len(password) > 4096:
            raise BootstrapInputError("Supply a valid technical password on one line.")
        return password

    def write_status(self, *, check_delivery=False):
        status = bootstrap_status()
        self.stdout.write(json.dumps(status, sort_keys=True))
        if check_delivery and (
            status["state"] in {"expired", "ineligible"}
            or status["state"] == "pending" and status["delivery"] != "submitted"
        ):
            raise CommandError("Invitation requires attention. Review bootstrap status.", returncode=4)
