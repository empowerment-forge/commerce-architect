"""Verify and bootstrap a migrated Commerce Architect installation on Railway."""

import argparse
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

checks = import_module("railway-sandbox-reset")
require = checks.require

# Check the running container on every SSH connection before touching stdin.
REMOTE_GUARD = """
import json, os, sys
expected = json.loads(sys.argv[1])
if sys.stdin.isatty() or any(os.environ.get(k, "").rstrip("/") != v for k, v in expected.items()):
    sys.exit(70)
os.execvp(sys.argv[2], sys.argv[2:])
"""
PROBE = """
import sys
if sys.stdin.read() != sys.argv[1] + "\\n":
    sys.exit(71)
print("protected-stdin-ok")
sys.exit(42)
"""


@dataclass(frozen=True)
class BootstrapConfig:
    project: str
    environment: str
    environment_name: str
    services: dict[str, tuple[str, str]]
    host: str
    repository: str
    packages: dict[str, str]
    project_name: str
    database: str
    database_user: str
    organization: str
    technical_username: str
    owner_email: str


def load_config(path):
    data = checks.read_config(path, private=True)
    checks.fields(data, "project_id project_name environment services database public_url publication bootstrap", "bootstrap")
    checks.target({"id": data["project_id"], "name": data["project_name"]}, "project")
    db = data["database"]
    checks.fields(db, "name username", "database")
    require(all(isinstance(value, str) and re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value)
                for value in db.values()), "Database name and username must be lowercase SQL identifiers.")
    inputs = data["bootstrap"]
    checks.fields(inputs, "organization_name technical_username owner_email", "initial identity")
    org, user, email = (inputs[key] for key in ("organization_name", "technical_username", "owner_email"))
    require(isinstance(org, str) and 0 < len(org) <= 255 and org == org.strip() and org.isprintable(),
            "Invalid initial Organization name.")
    require(isinstance(user, str) and re.fullmatch(r"[\w.@+-]{1,150}", user) and not user.startswith("-"),
            "Invalid technical administrator username.")
    require(isinstance(email, str) and len(email) <= 254 and email.isprintable()
            and re.fullmatch(r"[^\s@]+@[^\s@]+", email) and user.casefold() != email.casefold(),
            "Invalid first Owner email or matching technical username.")
    return BootstrapConfig(*checks.parse_target(data), data["project_name"], db["name"], db["username"], org, user, email)


def promotion_images(config, sha, record_digest):
    # The release workflow consumes the immutable reviewed pin from its
    # first-party promotion-record package. Never resolve a mutable tag here.
    require(checks.DIGEST.fullmatch(record_digest), "Supply the reviewed sha256 promotion-record digest.")
    ref = f"ghcr.io/{config.repository}-promotion-records@{record_digest}"
    with TemporaryDirectory(prefix="commerce-promotion-") as directory:
        checks.run("Retrieve reviewed promotion record", "oras", "pull", ref, "--output", directory)
        path = Path(directory) / "promotion.json"
        require(path.is_file() and path.stat().st_size <= 8192, "Missing or oversized promotion record.")
        record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=checks.unique_object)
    require(record["schema"] == "commerce-architect-promotion/v1" and record["source_sha"] == sha
            and record["development"]["deployment_completed"] is True,
            "The promotion record does not verify completed development deployment for the requested SHA.")
    images = {}
    for role, package in config.packages.items():
        entry = record[role]
        require(entry["image"] == package and checks.DIGEST.fullmatch(entry["digest"]),
                f"Unexpected {role} package or digest in the promotion record.")
        pin = f"{package}@{entry['digest']}"
        require(checks.DIGEST.fullmatch(checks.registry_config_digest(role, pin) or ""),
                f"Invalid {role} image behind the promotion pin.")
        images[role] = pin
    return images


def verify_deployments(config, images):
    rows = checks.verify_targets(config, project_name=config.project_name)
    ids = {}
    for role, row in rows.items():
        active = row["activeDeployments"]
        require(len(active) == 1 and active[0]["status"] == "SUCCESS" and active[0] == row["latestDeployment"],
                f"The latest {role} deployment must be the sole active successful deployment.")
        ids[role] = active[0]["id"]
        if role in images:
            running = checks.deployment(config, role, ids[role])
            require(row["source"] == {"repo": None, "image": images[role]}
                    and running["status"] == "SUCCESS" and running["meta"]["image"] == images[role],
                    f"The active {role} deployment does not match the verified immutable image.")
    return ids


def remote(config, deployment_id, command, *, payload=""):
    expected = {
        "RAILWAY_PROJECT_ID": config.project,
        "RAILWAY_ENVIRONMENT_ID": config.environment,
        "RAILWAY_SERVICE_ID": config.services["backend"][0],
        "RAILWAY_DEPLOYMENT_ID": deployment_id,
        "DATABASE_NAME": config.database,
        "DATABASE_USER": config.database_user,
        "AUTH_FRONTEND_BASE_URL": f"https://{config.host}",
    }
    remote_command = shlex.join(["python", "-c", REMOTE_GUARD, json.dumps(expected), *command])
    try:
        return subprocess.run(
            ["railway", "ssh", "--project", config.project, "--environment", config.environment,
             "--service", config.services["backend"][0], "--", remote_command],
            input=payload, encoding="utf-8", capture_output=True, timeout=90,
            env={**os.environ, "NO_COLOR": "1", "SSH_ASKPASS_REQUIRE": "never"},
            start_new_session=True, check=False,
        )
    except (subprocess.TimeoutExpired, OSError, UnicodeError):
        raise checks.ResetError("Railway SSH failed or timed out. Verify access and check bootstrap status before retrying.") from None


def verify_transport(config, deployment_id):
    nonce = secrets.token_hex(16)
    result = remote(config, deployment_id, ["python", "-c", PROBE, nonce], payload=nonce + "\n")
    require(result.returncode == 42 and result.stdout.strip() == "protected-stdin-ok",
            "Railway SSH could not prove protected non-TTY stdin and remote exit status. Check SSH keys and target.")


class CommandFailure(Exception):
    def __init__(self, status):
        self.status = status


def management_command(config, deployment_id, operation, *, password=""):
    result = remote(config, deployment_id, [
        "python", "manage.py", "bootstrap_installation", operation,
        f"--organization-name={config.organization}", f"--technical-username={config.technical_username}",
        f"--owner-email={config.owner_email}",
    ], payload=password)
    if result.returncode:
        raise CommandFailure(result.returncode if result.returncode in {2, 3, 4} else 1)
    status = json.loads(result.stdout, object_pairs_hook=checks.unique_object)
    state = status["state"]
    require(state == "uninitialized" or state == "accepted"
            or (state == "pending" and status.get("delivery") == "submitted"),
            "Unexpected bootstrap state or invitation delivery. Review bootstrap status.")
    return state


def verify_health(config, state=None):
    require(checks.public_response(config, "/health/") == (200, {"status": "ok", "database": "ok"}),
            "Public installation or database health check failed.")
    if state is None:
        return
    code, body = checks.public_response(config, "/api/installation/description/")
    if state == "uninitialized":
        matches = (code, body) == (503, checks.UNINITIALIZED)
    elif state == "pending":
        matches = (code, body) == (200, {"sections": [], "setup_pending": True})
    else:
        matches = code == 200 and isinstance(body["sections"], list) and "setup_pending" not in body
    require(matches, "Public readiness and the backend bootstrap state disagree. Check the target and retry.")


def read_password():
    require(not sys.stdin.isatty(), "Pipe one password line from a private credential provider.")
    password = sys.stdin.readline(4098).removesuffix("\n").removesuffix("\r")
    require(0 < len(password) <= 4096 and "\x00" not in password and not sys.stdin.read(1),
            "Protected stdin must supply one nonempty password line of at most 4096 characters.")
    return password + "\n"


def bootstrap(config, sha, *, dry_run=False, promotion_record=None):
    images = (promotion_images(config, sha, promotion_record) if promotion_record is not None
              else checks.resolve_artifacts(config, sha))
    ids = verify_deployments(config, images)
    verify_health(config)
    backend_id = ids["backend"]
    verify_transport(config, backend_id)
    state = management_command(config, backend_id, "--check")
    verify_health(config, state)
    print(f"Verified {sha} at https://{config.host}.", flush=True)
    for role, pin in images.items():
        print(f"{role}: {ids[role]} {pin}")
    if dry_run:
        print(f"Dry run passed. Bootstrap state: {state}.")
        return
    if state == "pending":
        print("Installation is already initialized. Ownership is pending.")
        return
    if state == "accepted":
        print("Installation and ownership are already established.")
        return
    password = read_password()
    require(verify_deployments(config, images) == ids,
            "Railway deployment changed after preflight. Run the checks again.")
    state = management_command(config, backend_id, "--no-input", password=password)
    require(state != "uninitialized", "Bootstrap did not establish the installation. Check bootstrap status.")
    if state == "pending":
        print("Initialization verified. Initial Owner invitation submitted. Ownership is pending.")
    else:
        print("Installation and ownership are already established.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha", help="Full source SHA of the expected deployed image pair")
    parser.add_argument("--dry-run", action="store_true", help="Verify preflight without reading a password or writing data")
    parser.add_argument("--config", type=Path, help="Path to a private external JSON file")
    parser.add_argument("--promotion-record", help="Reviewed immutable OCI promotion-record digest for released images")
    args = parser.parse_args()
    try:
        require(re.fullmatch(r"[0-9a-f]{40}", args.sha), "Supply a full lowercase 40-character Git commit SHA.")
        path = args.config if args.config is not None else checks.default_config_path().with_name("railway-bootstrap.json")
        bootstrap(load_config(path), args.sha, dry_run=args.dry_run, promotion_record=args.promotion_record)
    except CommandFailure as error:
        message = {
            1: "Remote preflight or bootstrap failed. Verify SSH access, deployed command support, schema and mail settings.",
            2: "The Django command rejected the bootstrap inputs or credential.",
            3: "Bootstrap inputs conflict with the recorded installation or the installation state is inconsistent.",
            4: "Ownership or invitation delivery requires attention. Check status and follow the documented recovery procedure.",
        }[error.status]
        parser.exit(error.status, f"Railway bootstrap: {message}\n")
    except checks.ResetError as error:
        parser.exit(1, f"Railway bootstrap: {error}\n")
    except (AttributeError, KeyError, TypeError, ValueError, OSError, EOFError, KeyboardInterrupt):
        parser.exit(1, "Railway bootstrap: Interrupted or unexpected response. Check the target and bootstrap status.\n")


if __name__ == "__main__":
    main()
