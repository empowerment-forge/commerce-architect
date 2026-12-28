import contextlib
import importlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    bootstrap = importlib.import_module("railway-bootstrap")

checks = bootstrap.checks
SHA = "1" * 40
DIGEST = "sha256:" + "a" * 64
ID = "00000000-0000-4000-8000-000000000010"
EXAMPLE = (SCRIPTS / "railway-bootstrap.example.json").read_text()


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "bootstrap.json"
        self.path.touch(mode=0o600)
        self.path.write_text(EXAMPLE)
        self.config = bootstrap.load_config(self.path)
        self.pins = {role: f"{package}@{DIGEST}" for role, package in self.config.packages.items()}

    def test_private_production_configuration_and_strict_fields(self):
        self.assertEqual(self.config.environment_name, "production")
        self.path.chmod(0o644)
        with self.assertRaisesRegex(checks.ResetError, "private"):
            bootstrap.load_config(self.path)
        self.path.chmod(0o600)
        for invalid in (
            EXAMPLE.replace('"project_name":', '"project_name":"repeat","project_name":'),
            EXAMPLE.replace('"owner_email":', '"password":"forbidden","owner_email":'),
            EXAMPLE.replace("owner@example.invalid", "bad address"),
            EXAMPLE.replace("000000000005", "000000000004"),
        ):
            self.path.write_text(invalid)
            with self.assertRaises(checks.ResetError):
                bootstrap.load_config(self.path)
        with self.assertRaisesRegex(checks.ResetError, "outside the repository"):
            bootstrap.load_config(SCRIPTS / "railway-bootstrap.example.json")

    def test_prerequisites_report_every_missing_executable_before_starting(self):
        for script in ("railway-bootstrap.sh", "railway-sandbox-reset.sh"):
            result = subprocess.run(
                [shutil.which("bash"), str(SCRIPTS / script), "--dry-run", SHA],
                env={"PATH": str(self.path.parent)}, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("python3 curl gh oras railway ssh", result.stderr)
            self.assertIn("docs/BUILD_DEPLOY.md", result.stderr)

    def test_project_name_is_checked_before_service_or_ssh_calls(self):
        project = {"id": self.config.project, "name": "Other"}
        with (
            patch.object(checks, "railway", return_value={"project": project}),
            self.assertRaisesRegex(checks.ResetError, "project identity"),
        ):
            bootstrap.verify_deployments(self.config, self.pins)

    def test_deployment_requires_sole_latest_success_and_exact_pin(self):
        active = {"id": ID, "status": "SUCCESS"}
        rows = {
            role: {"activeDeployments": [active], "latestDeployment": active,
                   "source": {"repo": None, "image": self.pins.get(role)}}
            for role in self.config.services
        }
        with patch.object(checks, "verify_targets", return_value=rows) as target, patch.object(
            checks, "deployment",
            side_effect=lambda _, role, _id: {**active, "meta": {"image": self.pins[role]}},
        ) as lookup:
            self.assertEqual(bootstrap.verify_deployments(self.config, self.pins)["backend"], ID)
            target.assert_called_with(self.config, project_name=self.config.project_name)
            lookup.side_effect = None
            for image in (None, "invalid", self.pins["backend"].replace("a" * 64, "b" * 64)):
                lookup.return_value = {**active, "meta": {"image": image}}
                with self.assertRaisesRegex(checks.ResetError, "immutable image"):
                    bootstrap.verify_deployments(self.config, self.pins)
            rows["backend"]["activeDeployments"] = [active, active]
            with self.assertRaisesRegex(checks.ResetError, "sole active"):
                bootstrap.verify_deployments(self.config, self.pins)

    def test_trusted_promotion_requires_exact_source_and_pair(self):
        record = {
            "schema": "commerce-architect-promotion/v1", "source_sha": SHA,
            "development": {"deployment_completed": True},
            **{role: {"image": package, "digest": DIGEST} for role, package in self.config.packages.items()},
        }

        def download(_label, _oras, _pull, ref, _output, directory):
            self.assertEqual(ref, f"ghcr.io/{self.config.repository}-promotion-records@{DIGEST}")
            (Path(directory) / "promotion.json").write_text(json.dumps(record))

        with patch.object(checks, "run", side_effect=download), patch.object(
            checks, "registry_config_digest", return_value=DIGEST,
        ):
            self.assertEqual(bootstrap.promotion_images(self.config, SHA, DIGEST), self.pins)
            for changes in (
                {"source_sha": "2" * 40},
                {"development": {"deployment_completed": False}},
                {"backend": {"image": "ghcr.io/other/image", "digest": DIGEST}},
                {"frontend": {"image": self.config.packages["frontend"], "digest": "latest"}},
            ):
                with patch.dict(record, changes), self.assertRaises(checks.ResetError):
                    bootstrap.promotion_images(self.config, SHA, DIGEST)

    def test_probe_checks_input_and_remote_exit_status(self):
        with patch.object(bootstrap, "remote") as remote:
            for code, stdout in ((42, ""), (0, "protected-stdin-ok"), (70, "protected-stdin-ok")):
                remote.return_value = subprocess.CompletedProcess([], code, stdout, "")
                with self.assertRaisesRegex(checks.ResetError, "protected non-TTY"):
                    bootstrap.verify_transport(self.config, ID)
            remote.return_value = subprocess.CompletedProcess([], 42, "protected-stdin-ok\n", "")
            bootstrap.verify_transport(self.config, ID)
            self.assertEqual(remote.call_args.kwargs["payload"], remote.call_args.args[-1][-1] + "\n")

    def test_password_enters_ssh_only_as_input_and_remote_errors_are_redacted(self):
        password = "disposable test secret\n"
        failure = subprocess.CompletedProcess([], 3, password, password)
        with patch.object(bootstrap.subprocess, "run", return_value=failure) as run, self.assertRaises(
            bootstrap.CommandFailure,
        ) as error:
            bootstrap.management_command(self.config, ID, "--no-input", password=password)
        self.assertEqual(error.exception.status, 3)
        command = run.call_args.args[0]
        self.assertEqual(run.call_args.kwargs["input"], password)
        self.assertNotIn(password.strip(), repr(command))
        self.assertNotIn(password.strip(), str(error.exception))
        self.assertIn(ID, command[-1])
        with (
            patch.object(bootstrap.subprocess, "run", side_effect=subprocess.TimeoutExpired([], 1, output=password)),
            self.assertRaisesRegex(checks.ResetError, "SSH failed or timed out") as exc,
        ):
            bootstrap.management_command(self.config, ID, "--no-input", password=password)
        self.assertNotIn(password.strip(), str(exc.exception))

    def test_dry_run_and_initialized_repeats_never_read_password_or_run_mutations(self):
        ids = {"backend": ID, "frontend": ID, "postgres": ID}
        for state, dry in (("uninitialized", True), ("pending", False), ("accepted", False)):
            with self.subTest(state=state), patch.object(checks, "resolve_artifacts", return_value=self.pins) as evidence, (
                patch.object(bootstrap, "verify_deployments", return_value=ids)
            ), patch.object(bootstrap, "verify_health"), patch.object(bootstrap, "verify_transport"), patch.object(
                bootstrap, "management_command", return_value=state,
            ) as command, patch.object(bootstrap, "read_password") as password, contextlib.redirect_stdout(io.StringIO()):
                bootstrap.bootstrap(self.config, SHA, dry_run=dry)
                command.assert_called_once_with(self.config, ID, "--check")
                evidence.assert_called_once_with(self.config, SHA)
                password.assert_not_called()

    def test_failed_transport_blocks_command_and_credential(self):
        with (
            patch.object(checks, "resolve_artifacts", return_value=self.pins),
            patch.object(bootstrap, "verify_deployments", return_value={"backend": ID}),
            patch.object(bootstrap, "verify_health"),
            patch.object(bootstrap, "verify_transport", side_effect=checks.ResetError("transport failed")),
            patch.object(bootstrap, "management_command") as command,
            patch.object(bootstrap, "read_password") as password,
            self.assertRaisesRegex(checks.ResetError, "transport failed"),
        ):
            bootstrap.bootstrap(self.config, SHA)
        command.assert_not_called()
        password.assert_not_called()

    def test_password_requires_exactly_one_line(self):
        with patch.object(sys, "stdin", io.StringIO("disposable password\n")):
            self.assertEqual(bootstrap.read_password(), "disposable password\n")
        for value in ("", "a\nb\n", "x" * 4097):
            with patch.object(sys, "stdin", io.StringIO(value)), self.assertRaises(checks.ResetError):
                bootstrap.read_password()

    def test_init_runs_only_after_read_only_verification_and_rejects_changed_deployment(self):
        ids = {role: ID for role in self.config.services}
        for next_ids in (ids, {**ids, "backend": "changed"}):
            with patch.object(checks, "resolve_artifacts", return_value=self.pins), patch.object(
                bootstrap, "verify_deployments", side_effect=[ids, next_ids],
            ), patch.object(bootstrap, "verify_health"), patch.object(bootstrap, "verify_transport") as transport, patch.object(
                bootstrap, "management_command", side_effect=["uninitialized", "pending"],
            ) as command, patch.object(bootstrap, "read_password", return_value="disposable\n") as password, (
                contextlib.redirect_stdout(io.StringIO())
            ):
                if next_ids == ids:
                    bootstrap.bootstrap(self.config, SHA)
                    command.assert_called_with(self.config, ID, "--no-input", password="disposable\n")
                else:
                    with self.assertRaisesRegex(checks.ResetError, "changed after preflight"):
                        bootstrap.bootstrap(self.config, SHA)
                    command.assert_called_once_with(self.config, ID, "--check")
                transport.assert_called_once_with(self.config, ID)
                password.assert_called_once_with()
