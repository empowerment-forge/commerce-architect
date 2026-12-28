import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "railway_sandbox_reset", Path(__file__).resolve().parents[1] / "railway-sandbox-reset.py"
)
reset = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reset)

EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "railway-sandbox-reset.example.json"
EXAMPLE = EXAMPLE_PATH.read_text()
with TemporaryDirectory() as directory:
    path = Path(directory) / "sandbox.json"
    path.write_text(EXAMPLE)
    TARGET = reset.load_config(path)

SHA = "1" * 40
DIGESTS = {role: "sha256:" + digit * 64 for role, digit in zip(TARGET.packages, "ab")}
CONFIG = {role: "sha256:" + digit * 64 for role, digit in zip(TARGET.packages, "cd")}
PINS = {role: f"{package}@{DIGESTS[role]}" for role, package in TARGET.packages.items()}
EVIDENCE = {role: {"image": PINS[role], "image_id": CONFIG[role]} for role in PINS}
DEPLOYMENT_ID = "e41c3cab-c8a7-4d2c-969e-63d4e2b53555"


def row(role, status="SUCCESS", image=None):
    return {
        "id": DEPLOYMENT_ID, "serviceId": TARGET.services[role][0],
        "environmentId": TARGET.environment, "projectId": TARGET.project, "status": status,
        "meta": {"image": image},
    }


def instance(role, status=None, image=None):
    return {
        "source": {"image": image or PINS.get(role), "repo": None},
        "latestDeployment": row(role, status) if status else None,
        "activeDeployments": [row(role, status)] if status == "SUCCESS" else [],
    }


class Configuration(unittest.TestCase):
    def test_conventional_path_and_explicit_override(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": "/example/operator-config"}):
            self.assertEqual(reset.default_config_path(), Path(
                "/example/operator-config/commerce-architect/railway-sandbox-reset.json"
            ))
        with (
            patch("sys.argv", ["reset", "--config", "/example/other.json", "--dry-run", SHA]),
            patch.object(reset, "load_config", return_value=TARGET) as load,
            patch.object(reset, "default_config_path") as default,
            patch.object(reset, "reset") as invoke,
        ):
            reset.main()
            default.assert_not_called()
            load.assert_called_once_with(Path("/example/other.json"))
            invoke.assert_called_once_with(TARGET, SHA, dry_run=True)

    def test_default_uses_home_without_xdg_configuration(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}), patch.object(Path, "home", return_value=Path("/example")):
            self.assertEqual(reset.default_config_path(),
                             Path("/example/.config/commerce-architect/railway-sandbox-reset.json"))

    def test_invalid_config_fails_before_external_commands(self):
        cases = {
            "unsafe declaration": EXAMPLE.replace('"disposable_sandbox": true', '"disposable_sandbox": "true"'),
            "ambiguous JSON": EXAMPLE.replace('"disposable_sandbox": true', '"disposable_sandbox": false, "disposable_sandbox": true'),
            "production": EXAMPLE.replace("example-sandbox", "production-sandbox"),
            "missing value": EXAMPLE.replace('"username": "example_owner"', '"extra": "placeholder"'),
            "unknown credential field": EXAMPLE.replace('"username": "example_owner"', '"username": "example_owner", "password": "placeholder"'),
            "SQL metacharacters": EXAMPLE.replace("example_app", "example_app; DROP DATABASE x"),
            "same database": EXAMPLE.replace("example_maintenance", "example_app"),
            "duplicate service": EXAMPLE.replace("00000000-0000-4000-8000-000000000004", "00000000-0000-4000-8000-000000000003"),
            "unsafe origin": EXAMPLE.replace("sandbox.example.invalid", "user@example.invalid"),
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sandbox.json"
            with (
                patch("sys.argv", ["reset", "--config", str(path), "--dry-run", SHA]),
                patch("sys.stderr", new_callable=io.StringIO),
                patch.object(reset, "run") as external,
            ):
                for label, contents in {"missing file": None, **cases}.items():
                    with self.subTest(label=label):
                        if contents is not None:
                            path.write_text(contents)
                        with self.assertRaises(SystemExit) as error:
                            reset.main()
                        self.assertEqual(error.exception.code, 1)
                external.assert_not_called()

    def test_in_repository_config_and_symlink_are_rejected(self):
        with TemporaryDirectory() as directory:
            link = Path(directory) / "sandbox.json"
            link.symlink_to(EXAMPLE_PATH)
            for path in (EXAMPLE_PATH, link):
                with self.subTest(path=path), self.assertRaisesRegex(reset.ResetError, "outside the repository"):
                    reset.load_config(path)


class Artifacts(unittest.TestCase):
    def test_github_pagination_accepts_concatenated_pages(self):
        with patch.object(reset, "run", return_value='{"artifacts":[]}{"artifacts":[1]}'):
            self.assertEqual(reset.github(TARGET, "actions/artifacts", paginated=True),
                             [{"artifacts": []}, {"artifacts": [1]}])

    def test_invalid_sha_never_queries_github(self):
        with patch.object(reset, "publication_evidence") as evidence:
            with self.assertRaisesRegex(reset.ResetError, "full lowercase"):
                reset.resolve_artifacts(TARGET, "1234")
        evidence.assert_not_called()

    def test_tag_and_manifest_must_match_validated_pair(self):
        for override in (None, {"digest": "sha256:" + "0" * 64},
                         {"config": {"digest": "sha256:" + "0" * 64}}):
            replies = [
                {"digest": DIGESTS["backend"]},
                {"config": {"digest": CONFIG["backend"]}},
                {"digest": DIGESTS["frontend"]},
                {"config": {"digest": CONFIG["frontend"]}},
            ]
            if override:
                replies[2 if "digest" in override else 3] = override
            with (
                self.subTest(override=override),
                patch.object(reset, "publication_evidence", return_value=EVIDENCE),
                patch.object(reset, "run", side_effect=[json.dumps(data) for data in replies]) as command,
            ):
                if override:
                    with self.assertRaisesRegex(reset.ResetError, "differs"):
                        reset.resolve_artifacts(TARGET, SHA)
                else:
                    self.assertEqual(reset.resolve_artifacts(TARGET, SHA), PINS)
                    for role in PINS:
                        self.assertIn(PINS[role], [call.args[-1] for call in command.call_args_list])

    def test_oci_index_checks_runnable_manifest_and_keeps_top_level_pin(self):
        runtime_digest = "sha256:" + "e" * 64
        runtime = {"digest": runtime_digest, "platform": {"os": "linux", "architecture": "amd64"}}
        attestation = {
            "platform": {"os": "unknown", "architecture": "unknown"},
            "annotations": {
                "vnd.docker.reference.type": "attestation-manifest",
                "vnd.docker.reference.digest": runtime_digest,
            },
        }
        with patch.object(reset, "run", side_effect=[
            json.dumps({"manifests": [runtime, attestation]}),
            json.dumps({"config": {"digest": CONFIG["backend"]}}),
        ]) as command:
            self.assertEqual(reset.registry_config_digest("backend", PINS["backend"]), CONFIG["backend"])
            self.assertEqual(command.call_args_list[0].args[-1], PINS["backend"])
            self.assertEqual(command.call_args_list[1].args[-1], TARGET.packages["backend"] + "@" + runtime_digest)
        with patch.object(reset, "run", return_value=json.dumps({"manifests": [runtime, runtime]})):
            with self.assertRaisesRegex(reset.ResetError, "Expected one"):
                reset.registry_config_digest("backend", PINS["backend"])

    def test_publication_job_must_have_succeeded_on_develop(self):
        workflow = {
            "id": 10, "event": "workflow_dispatch", "head_branch": "develop",
            "path": ".github/workflows/ci.yml", "head_repository": {"full_name": TARGET.repository},
            "conclusion": "success", "run_attempt": 2,
        }
        artifact = {"workflow_run": {"id": 10}}
        for branch, status, outcome in (("develop", "success", (10, 2, 11)), ("develop", "skipped", None),
                                        ("main", "success", None)):
            with (
                self.subTest(branch=branch, status=status),
                patch.object(reset, "github", side_effect=[
                    {**workflow, "head_branch": branch},
                    [{"jobs": [{"name": "publish-feature-candidate", "conclusion": status, "id": 11}]}],
                ]),
            ):
                self.assertEqual(reset.publication_run(TARGET, artifact), outcome)

    def test_receipt_must_name_requested_source_and_attempt(self):
        artifact = {"id": 1, "workflow_run": {"id": 10}}
        for sha, attempt in ((SHA, 2), ("a" * 40, 2), (SHA, 1)):
            def download(_config, _run, _name, directory):
                Path(directory, "receipt.json").write_text(json.dumps({
                    **EVIDENCE, "schema": "commerce-architect-feature-candidate/v1",
                    "source_sha": sha, "run_id": 10, "run_attempt": attempt,
                }))

            with (
                self.subTest(sha=sha, attempt=attempt),
                patch.object(reset, "artifacts_named", return_value=[artifact]),
                patch.object(reset, "publication_run", return_value=(10, 2, 11)),
                patch.object(reset, "download_receipt", side_effect=download),
            ):
                if sha == SHA and attempt == 2:
                    self.assertEqual(reset.publication_evidence(TARGET, SHA), EVIDENCE)
                else:
                    with self.assertRaisesRegex(reset.ResetError, "does not identify"):
                        reset.publication_evidence(TARGET, SHA)

    def test_legacy_artifacts_must_belong_to_one_successful_publication_run(self):
        backend = {"id": 1, "workflow_run": {"id": 10}}
        for frontend_run in (10, 20):
            frontend = {"id": 2, "workflow_run": {"id": frontend_run}}
            with (
                self.subTest(frontend_run=frontend_run),
                patch.object(reset, "artifacts_named", side_effect=[[], [backend], [frontend]]),
                patch.object(reset, "publication_run", return_value=(10, 1, 11)),
                patch.object(reset, "legacy_publication_evidence", return_value=EVIDENCE) as logs,
            ):
                if frontend_run == 10:
                    self.assertEqual(reset.publication_evidence(TARGET, SHA), EVIDENCE)
                    logs.assert_called_once_with(TARGET, 11, SHA)
                else:
                    with self.assertRaisesRegex(reset.ResetError, "No verified publication"):
                        reset.publication_evidence(TARGET, SHA)
                    logs.assert_not_called()

    def test_legacy_logs_require_exact_trusted_step_sha_and_paired_ids(self):
        timestamp = "2026-12-28T04:02:42.4383033Z"
        log = "\n".join([
            f"{timestamp} ##[group]Run bash scripts/ci/publish-feature-candidate.sh publish",
            f"{timestamp}   IMAGE_SHA: {SHA}", f"{timestamp}   BACKEND_ID: {DIGESTS['backend']}",
            f"{timestamp}   FRONTEND_ID: {DIGESTS['frontend']}", f"{timestamp} ##[endgroup]",
        ])
        with patch.object(reset, "run", return_value=log):
            self.assertEqual(reset.legacy_publication_evidence(TARGET, 11, SHA),
                             {role: {"image": pin} for role, pin in PINS.items()})
        for malformed in (log.replace(SHA, "2" * 40), log.replace("FRONTEND_ID", "UNEXPECTED")):
            with patch.object(reset, "run", return_value=malformed):
                with self.assertRaises(reset.ResetError):
                    reset.legacy_publication_evidence(TARGET, 11, SHA)


class RailwaySafety(unittest.TestCase):
    def test_refuses_renamed_environment_and_wrong_service_instance(self):
        project = {"id": TARGET.project, "environments": {"edges": [
            {"node": {"id": TARGET.environment, "name": "production"}}
        ]}}
        with patch.object(reset, "railway", return_value={"project": project}):
            with self.assertRaisesRegex(reset.ResetError, "environment name or ID"):
                reset.verify_targets(TARGET)
        backend = {
            **instance("backend"), "environmentId": TARGET.environment,
            "serviceId": TARGET.services["frontend"][0], "serviceName": TARGET.services["backend"][1],
        }
        with patch.object(reset, "railway", return_value={"serviceInstance": backend}):
            with self.assertRaisesRegex(reset.ResetError, "pinned service identity"):
                reset.instance(TARGET, "backend")
        with self.assertRaisesRegex(reset.ResetError, "outside the exact configured target"):
            reset.checked_deployment(TARGET, {**row("backend"), "environmentId": "development"}, "backend")

    def test_configured_ids_are_passed_to_ssh_and_deployment_lookup(self):
        with patch.object(reset, "run", return_value="identity") as command:
            self.assertEqual(reset.sql(TARGET, "test", TARGET.maintenance_database, "SELECT 1"), "identity")
        self.assertEqual(command.call_args.args[1:-1], (
            "railway", "ssh", "--project", TARGET.project, "--environment", TARGET.environment,
            "--service", TARGET.services["postgres"][0],
        ))
        self.assertIn(f"-U {TARGET.database_user} -d {TARGET.maintenance_database}", command.call_args.args[-1])
        record = row("backend")
        with patch.object(reset, "railway", return_value={"deployment": record}) as query:
            self.assertEqual(reset.deployment(TARGET, "backend", DEPLOYMENT_ID), record)
        self.assertIn("deployment(id:$id)", query.call_args.args[1])
        self.assertEqual(query.call_args.kwargs, {"id": DEPLOYMENT_ID})

    def test_wrong_backend_database_binding_fails_closed(self):
        values = {
            role: {"RAILWAY_PROJECT_ID": TARGET.project, "RAILWAY_ENVIRONMENT_ID": TARGET.environment,
                   "RAILWAY_SERVICE_ID": TARGET.services[role][0]} for role in TARGET.services
        }
        values["backend"].update(DATABASE_HOST="different.internal", DATABASE_NAME="railway")
        values["postgres"].update(RAILWAY_PRIVATE_DOMAIN="expected.internal")
        with patch.object(reset, "railway", return_value=values):
            with self.assertRaisesRegex(reset.ResetError, "bindings differ"):
                reset.verify_bindings(TARGET)

    def test_database_identity_and_connections_are_required(self):
        for result, error in ((f"{TARGET.maintenance_database}|{TARGET.database_user}|wrong|0", "Unexpected"),
                              (f"{TARGET.maintenance_database}|{TARGET.database_user}|{TARGET.database_user}|1",
                               "still has connections")):
            with self.subTest(result=result), patch.object(reset, "sql", return_value=result):
                with self.assertRaisesRegex(reset.ResetError, error):
                    reset.verify_database(TARGET, offline_required=True)

    def test_database_recreation_uses_no_force_and_checks_empty(self):
        with (
            patch.object(reset, "sql", side_effect=["", f"{TARGET.database}|{TARGET.database_user}|1"]) as sql,
            patch.object(reset, "verify_database", return_value=TARGET.database_user),
        ):
            with self.assertRaisesRegex(reset.ResetError, "not the expected empty"):
                reset.recreate_database(TARGET)
        statements = sql.call_args_list[0].args[1:]
        self.assertIn(f'DROP DATABASE IF EXISTS "{TARGET.database}";', statements)
        self.assertIn(f'CREATE DATABASE "{TARGET.database}" WITH OWNER "{TARGET.database_user}" TEMPLATE template0;', statements)
        self.assertLess(statements.index(f'DROP DATABASE IF EXISTS "{TARGET.database}";'),
                        statements.index(f'CREATE DATABASE "{TARGET.database}" WITH OWNER "{TARGET.database_user}" TEMPLATE template0;'))
        self.assertNotIn("FORCE", " ".join(statements))

    def test_secret_is_only_passed_via_stdin_and_errors_are_redacted(self):
        value = "b" * 64
        failure = subprocess.CompletedProcess([], 1, value, value)
        with (
            patch.object(reset.secrets, "token_hex", return_value=value),
            patch.object(reset.subprocess, "run", return_value=failure) as command,
        ):
            with self.assertRaises(reset.ResetError) as error:
                reset.rotate_secret(TARGET)
        self.assertNotIn(value, repr(command.call_args.args))
        self.assertNotIn(value, str(error.exception))
        params = json.loads(command.call_args.kwargs["input"])["input"]
        self.assertEqual(params, {
            "name": "DJANGO_SECRET_KEY", "value": value, "skipDeploys": True,
            "projectId": TARGET.project, "environmentId": TARGET.environment,
            "serviceId": TARGET.services["backend"][0],
        })

    def test_deploy_tracks_exact_id_and_rejects_wrong_pin_or_failure(self):
        for status, image in (("SUCCESS", PINS["backend"]), ("FAILED", PINS["backend"]),
                              ("SUCCESS", PINS["frontend"])):
            with (
                self.subTest(status=status, image=image),
                patch.object(reset, "instance", side_effect=[
                    instance("backend", image=PINS["frontend"]),
                    instance("backend"), instance("backend", "SUCCESS"),
                ]),
                patch.object(reset, "railway", side_effect=[
                    {"serviceInstanceUpdate": True}, {"serviceInstanceDeployV2": DEPLOYMENT_ID},
                ]) as api,
                patch.object(reset, "deployment", return_value=row("backend", status, image)) as inspect,
            ):
                if status == "SUCCESS" and image == PINS["backend"]:
                    self.assertEqual(reset.deploy(TARGET, "backend", PINS["backend"]), DEPLOYMENT_ID)
                else:
                    with self.assertRaises(reset.ResetError):
                        reset.deploy(TARGET, "backend", PINS["backend"])
                self.assertEqual(api.call_args_list[0].kwargs["input"], {"source": {"image": PINS["backend"]}})
                inspect.assert_called_once_with(TARGET, "backend", DEPLOYMENT_ID)


class ResetSequence(unittest.TestCase):
    def execute(self, *, confirmation=TARGET.confirmation, dry_run=False, terminal=True, fail_at=None):
        events = []
        targets = {role: instance(role) for role in TARGET.services}

        def track(name, result=None):
            def operation(*args, **kwargs):
                events.append((name, *(arg for arg in args if arg is not TARGET)))
                if name == fail_at:
                    raise reset.ResetError("fixture failure")
                return result
            return operation

        with (
            patch.object(reset, "resolve_artifacts", side_effect=track("artifacts", PINS)),
            patch.object(reset, "verify_targets", side_effect=track("targets", targets)),
            patch.object(reset, "verify_database", side_effect=track("database check", TARGET.database_user)),
            patch.object(reset, "stop_service", side_effect=lambda _config, role, _row: track("stop")(role)),
            patch.object(reset, "instance", side_effect=lambda _config, role: targets[role]),
            patch.object(reset, "recreate_database", side_effect=track("recreate")),
            patch.object(reset, "rotate_secret", side_effect=track("secret")),
            patch.object(reset, "deploy", side_effect=track("deploy", DEPLOYMENT_ID)),
            patch.object(reset, "verify_public", side_effect=track("public")),
            patch("sys.stdin.isatty", return_value=terminal),
            patch("builtins.input", side_effect=lambda _: track("confirm", confirmation)()),
            patch("sys.stdout", new_callable=io.StringIO),
            patch("sys.stderr", new_callable=io.StringIO),
        ):
            try:
                reset.reset(TARGET, SHA, dry_run=dry_run)
            except reset.ResetError as error:
                return events, str(error)
        return events, None

    def test_exact_order(self):
        events, error = self.execute()
        self.assertIsNone(error)
        self.assertEqual(events, [
            ("artifacts", SHA), ("targets",), ("database check",), ("confirm",),
            ("targets",), ("database check",), ("stop", "frontend"), ("stop", "backend"),
            ("database check",), ("recreate",), ("secret",), ("deploy", "backend", PINS["backend"]),
            ("deploy", "frontend", PINS["frontend"]), ("public",),
        ])

    def test_dry_run_denied_confirmation_and_noninteractive_are_read_only(self):
        for kwargs in ({"dry_run": True}, {"terminal": False}, {"confirmation": "RESET SANDBOX"},
                       {"confirmation": TARGET.confirmation.replace(TARGET.host, "other.example.invalid")}):
            with self.subTest(kwargs=kwargs):
                events, _ = self.execute(**kwargs)
                self.assertTrue(all(event[0] in {"artifacts", "targets", "database check", "confirm"}
                                    for event in events))

    def test_stops_at_first_failure(self):
        for stage in ("artifacts", "targets", "stop", "recreate", "secret", "deploy"):
            with self.subTest(stage=stage):
                events, error = self.execute(fail_at=stage)
                self.assertEqual(error, "fixture failure")
                self.assertEqual(events[-1][0], stage)


if __name__ == "__main__":
    unittest.main()
