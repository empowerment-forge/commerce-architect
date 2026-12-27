#!/usr/bin/env python3
"""Scan and refresh the Podman images used for Commerce Architect development."""

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time


REPO = Path(__file__).resolve().parents[1]
BUILDS = {
    "web": "backend/Dockerfile",
    "frontend": "frontend/Dockerfile.dev",
    "frontend-release": "frontend/Dockerfile",
}
PATCHED_BASES = {
    "docker.io/library/node:24-bookworm-slim": REPO / "scripts/container-security/node.Dockerfile",
    "docker.io/library/postgres:16": REPO / "scripts/container-security/db.Dockerfile",
}
POSTGRES = "docker.io/library/postgres:16"
CONTAINERS = {"db": "commerce_db", "web": "commerce_web", "frontend": "commerce_frontend"}
FROM = re.compile(r"^FROM ([^\s]+)", re.MULTILINE)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def capture(*args, **kwargs):
    return run(*args, capture_output=True, text=True, **kwargs).stdout.strip()


def inspect(kind, ref):
    return json.loads(capture("podman", kind, "inspect", ref))[0]


def image(ref):
    obj = inspect("image", ref)
    labels = obj.get("Labels") or {}
    return {
        "id": obj["Id"], "manifest_digest": obj.get("Digest"),
        "repo_digests": obj.get("RepoDigests") or [], "reference": ref,
        "architecture": obj["Architecture"],
        "base_images": json.loads(labels.get("org.commerce-architect.security.bases", "{}")),
    }


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def trivy(args, *options, output=None, check=True):
    env = {key: val for key, val in os.environ.items() if not key.startswith("TRIVY_")}
    return subprocess.run(
        (args.trivy, "--config", str(REPO / "trivy.yaml"), "--cache-dir",
         str(args.state / "trivy"), *options),
        env=env, stdout=output, check=check,
    )


def init_scanner(args, report):
    expected = (REPO / "scripts/ci/trivy-version").read_text().strip().removeprefix("v")
    version = capture(args.trivy, "--version").splitlines()[0].removeprefix("Version: ")
    if version != expected:
        raise ValueError(f"Expected Trivy {expected}, found {version}. See docs/DOCKER_SETUP.md.")
    trivy(args, "image", "--download-db-only", "--no-progress")
    report["scanner"] = {
        "version": version,
        "policy_sha256": hashlib.sha256((REPO / "trivy.yaml").read_bytes()).hexdigest(),
        "vulnerability_db": json.loads((args.state / "trivy/db/metadata.json").read_text()),
    }


def scan(args, directory, key, artifact):
    # Export by immutable local config ID, even if the original tag moves.
    with TemporaryDirectory(dir=directory) as folder:
        archive = Path(folder) / "image.tar"
        run("podman", "save", "--format", "docker-archive", "--output", str(archive), artifact["id"])
        path = directory / f"{key}.json"
        with path.open("w") as output:
            result = trivy(args, "image", "--skip-db-update", "--no-progress", "--format", "json",
                           "--input", str(archive), output=output, check=False)
        artifact.update(scan_exit=result.returncode, scanned_at=now(), scan_report=str(path))
        if not path.stat().st_size:
            print(f"{key}: scanner failed without a report", flush=True)
            return False
        results = json.loads(path.read_text())
        scanned_id = results.get("Metadata", {}).get("ImageID", "")
        if scanned_id.removeprefix("sha256:") != artifact["id"].removeprefix("sha256:"):
            raise ValueError(f"The scan for {key} did not report the selected image ID.")
        vulnerabilities = [item for target in results["Results"] or []
                           for item in target.get("Vulnerabilities", [])]
        artifact["findings"] = {level: sum(item["Severity"] == level for item in vulnerabilities)
                                for level in ("CRITICAL", "HIGH")}
        artifact["secret_findings"] = sum(len(target.get("Secrets", []))
                                          for target in results["Results"] or [])
        print(f"{key}: {artifact['findings']}, secrets: {artifact['secret_findings']} "
              f"(scan exit {result.returncode})", flush=True)
        return result.returncode == 0


def canonical(ref):
    return ref if "/" in ref else f"docker.io/library/{ref}"


def pull_bases(source, report):
    dockerfiles = [source / path for path in BUILDS.values()] + list(PATCHED_BASES.values())
    refs = {canonical(ref) for path in dockerfiles for ref in FROM.findall(path.read_text())}
    bases = {}
    for ref in sorted(refs):
        run("podman", "pull", ref)
        digest = image(ref)["manifest_digest"]
        if not digest or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError(f"No manifest digest for refreshed base {ref}.")
        bases[ref] = f"{ref.rsplit(':', 1)[0]}@{digest}"
        # Podman 4.x may store only the tag lookup after a tag pull.
        run("podman", "pull", bases[ref])
    report["bases"] = bases
    return bases


def build_image(original, directory, bases, overrides, key, tag, *, flatten=False):
    text = original.read_text()
    inputs = {canonical(ref): bases[canonical(ref)] for ref in FROM.findall(text)}
    resolved = inputs | {ref: overrides[ref] for ref in inputs if ref in overrides}
    dockerfile = directory / f"{key}.Dockerfile"
    dockerfile.write_text(FROM.sub(lambda match: "FROM " + resolved[canonical(match[1])], text))
    ref = f"localhost/commerce-security-{key}:{tag}"
    storage = ("--squash-all",) if flatten else ()
    run("podman", "build", "--no-cache", "--pull=never", *storage,
        "--label", f"org.commerce-architect.security.bases={json.dumps(inputs, sort_keys=True)}",
        "--file", str(dockerfile), "--tag", ref, str(original.parent))
    return image(ref)


def rebuild(source, directory, bases, tag, report):
    overrides = {}
    patched = {}
    for ref, dockerfile in PATCHED_BASES.items():
        key = dockerfile.stem
        # Do not retain deleted vulnerable files or keys in the patched base layers.
        patched[key] = build_image(dockerfile, directory, bases, {}, key, tag, flatten=True)
        overrides[ref] = patched[key]["reference"]
    report["patched_bases"] = patched
    artifacts = {key: build_image(source / file, directory, bases, overrides, key, tag)
                 for key, file in BUILDS.items()}
    artifacts["db"] = patched["db"]
    return artifacts


def validate_images(artifacts, tag):
    network = f"commerce-security-{tag}"
    database = f"{network}-db"
    run("podman", "network", "create", network)
    try:
        run("podman", "run", "--rm", "-d", "--name", database, "--network", network,
            "--tmpfs", "/var/lib/postgresql/data", "-e", "POSTGRES_USER=security_test",
            "-e", "POSTGRES_PASSWORD=security_test_only", artifacts["db"]["id"])
        for _ in range(45):
            if subprocess.run(("podman", "exec", database, "pg_isready", "-h", "127.0.0.1",
                               "-U", "security_test"), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(1)
        else:
            raise ValueError("Disposable PostgreSQL did not become ready.")
        backend = ("podman", "run", "--rm", "--network", network,
                   "-e", "COMMERCE_ENV=development", "-e", "DJANGO_SECRET_KEY=disposable-test-only",
                   "-e", f"DATABASE_HOST={database}", "-e", "DATABASE_NAME=security_test",
                   "-e", "DATABASE_USER=security_test", "-e", "DATABASE_PASSWORD=security_test_only",
                   artifacts["web"]["id"])
        run(*backend, "pytest", "-q")
        run(*backend, "python", "manage.py", "makemigrations", "--check", "--dry-run")
        run(*backend, "python", "manage.py", "migrate", "--noinput")
        run("podman", "run", "--rm", "--network", "none", artifacts["frontend"]["id"],
            "sh", "-ec", "npm run test -- --run && npm run lint && npm run build")
        run("podman", "run", "--rm", "--network", network, "-e", "PORT=8080",
            "-e", "BACKEND_HOST=127.0.0.1", "-e", "BACKEND_PORT=8000",
            artifacts["frontend-release"]["id"], "nginx", "-t")
    finally:
        subprocess.run(("podman", "stop", "--ignore", database), check=False)
        run("podman", "network", "rm", network)


def compose_snapshot(source):
    snapshot = {}
    for service, name in CONTAINERS.items():
        state = inspect("container", name)
        labels = state["Config"].get("Labels") or {}
        project = labels.get("com.docker.compose.project")
        if not project or Path(labels.get("com.docker.compose.project.working_dir", "/")) != source:
            raise ValueError(f"{name} does not belong to the requested Compose checkout.")
        if not state["State"]["Running"]:
            raise ValueError(f"{name} is not running.")
        mounts = sorted((m["Type"], m["Source"], m["Destination"]) for m in state["Mounts"])
        snapshot[service] = (project, state["Image"], mounts)
    if len({entry[0] for entry in snapshot.values()}) != 1:
        raise ValueError("The active Compose containers belong to different projects.")
    return snapshot


def write_override(directory, artifacts):
    services = {key: {"image": artifacts[key]["reference"]} for key in CONTAINERS}
    override = directory / "compose.validated.json"
    override.write_text(json.dumps({"services": services}, indent=2) + "\n")
    return override


def activate(source, override, artifacts, before):
    if compose_snapshot(source) != before:
        raise ValueError("Compose containers or mounts changed during validation.")
    for key in CONTAINERS:
        if image(artifacts[key]["reference"])["id"] != artifacts[key]["id"]:
            raise ValueError(f"The validated {key} tag changed before activation.")
    old_major = capture("podman", "exec", CONTAINERS["db"], "postgres", "--version").split()[2].split(".")[0]
    new_major = capture("podman", "run", "--rm", "--network", "none", artifacts["db"]["id"],
                        "postgres", "--version").split()[2].split(".")[0]
    if old_major != new_major:
        raise ValueError("PostgreSQL major version changed. A separate upgrade is required.")
    if before["db"][1] != artifacts["db"]["id"]:
        tls = capture("podman", "exec", CONTAINERS["db"], "sh", "-ec",
                      'psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
                      '-c "SHOW ssl; SHOW ssl_key_file; SHOW ssl_cert_file;"')
        if tls.splitlines()[0] == "on" and "ssl-cert-snakeoil" in tls:
            raise ValueError("Local PostgreSQL uses the fallback TLS key. Configure its replacement before activation.")
    compose = ("podman-compose", "-p", before["web"][0], "-f", str(source / "docker-compose.yml"),
               "-f", str(override), "up", "-d", "--no-build", "--pull", "never",
               "--no-deps", "--force-recreate")
    changed = [key for key in CONTAINERS if before[key][1] != artifacts[key]["id"]]
    if changed:
        run(*compose, *changed, cwd=source)
    current = compose_snapshot(source)
    for service in CONTAINERS:
        if current[service][1] != artifacts[service]["id"] or current[service][2] != before[service][2]:
            raise ValueError(f"Activation verification failed for {service}.")
    return {"images": {key: current[key][1] for key in current}, "override": str(override)}


def execute(args, directory, report):
    init_scanner(args, report)
    if args.command == "scan":
        if args.images:
            artifacts = {f"image-{index}": image(ref) for index, ref in enumerate(args.images, start=1)}
        else:
            artifacts = {service: image(inspect("container", name)["Image"])
                         for service, name in CONTAINERS.items()}
    else:
        before = compose_snapshot(args.source) if args.activate else None
        report["source_commit"] = capture("git", "-C", str(args.source), "rev-parse", "HEAD")
        report["source_has_changes"] = bool(capture("git", "-C", str(args.source), "status", "--porcelain"))
        bases = pull_bases(args.source, report)
        artifacts = rebuild(args.source, directory, bases, directory.name, report)
    report["images"] = artifacts
    scans = [scan(args, directory, key, artifact) for key, artifact in artifacts.items()]
    scan_passed = all(scans)
    if args.command == "refresh":
        validate_images(artifacts, directory.name)
        report["tests_passed"] = True
        if scan_passed:
            override = write_override(directory, artifacts)
            report["compose_override"] = str(override)
            if args.activate:
                report["activation"] = activate(args.source, override, artifacts, before)
    return scan_passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=REPO, help="Application checkout to build or activate")
    parser.add_argument("--state", type=Path, help="Report and Trivy cache directory")
    parser.add_argument("--trivy", default="trivy", help="Path to the pinned Trivy binary")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Show the latest scan or refresh record")
    status.add_argument("--max-age-hours", type=int,
                        help="Fail if the latest validation failed, is too old, or uses an old policy")
    status.add_argument("--require-active", action="store_true",
                        help="Require passing scan records for the current Compose image IDs")
    commands.add_parser("scan", help="Scan local images, defaulting to the running Compose services").add_argument("images", nargs="*")
    commands.add_parser("refresh", help="Refresh bases, rebuild, scan and test").add_argument(
        "--activate", action="store_true", help="Replace the active checkout's containers after validation")
    args = parser.parse_args()
    args.source = args.source.resolve()
    args.state = (args.state or args.source / "tmp/container-security").resolve()
    latest = args.state / "latest.json"
    if args.command == "status":
        if not latest.exists():
            parser.exit(2, "No local container security record. Run scan or refresh.\n")
        record = json.loads(latest.read_text())
        print(json.dumps(record, indent=2))
        if args.max_age_hours is not None:
            if args.max_age_hours <= 0:
                parser.error("--max-age-hours must be positive")
            finished = dt.datetime.fromisoformat(record["finished_at"])
            age = dt.datetime.now(dt.timezone.utc) - finished
            policy = hashlib.sha256((REPO / "trivy.yaml").read_bytes()).hexdigest()
            if (not record["passed"] or age > dt.timedelta(hours=args.max_age_hours)
                    or record["scanner"]["policy_sha256"] != policy):
                parser.exit(1, "Local image validation is failed, stale, or based on an older policy.\n")
        if args.require_active:
            try:
                active = {entry[1] for entry in compose_snapshot(args.source).values()}
            except (OSError, ValueError, subprocess.CalledProcessError):
                parser.exit(1, "Could not verify the active Compose image IDs.\n")
            validated = {item["id"] for item in record.get("images", {}).values()
                         if item.get("scan_exit") == 0}
            if not record["passed"] or not active <= validated:
                parser.exit(1, "The active Compose images lack passing scan evidence.\n")
        return 0
    args.state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (args.state / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tag = f"{dt.datetime.now(dt.timezone.utc):%Y%m%d%H%M%S}-{os.getpid()}"
        directory = args.state / tag
        directory.mkdir(mode=0o700)
        report = {"operation": args.command, "started_at": now(), "passed": False}
        try:
            report["passed"] = execute(args, directory, report)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            # Subprocess arguments can include environment values. Keep only bounded errors.
            report["error"] = (f"{exc.cmd[0]} exited {exc.returncode}"
                               if isinstance(exc, subprocess.CalledProcessError) else str(exc))
        finally:
            report["finished_at"] = now()
            record = directory / "status.json"
            contents = json.dumps(report, indent=2) + "\n"
            record.write_text(contents)
            pending = args.state / ".latest.json"
            pending.write_text(contents)
            pending.replace(latest)
            print(f"Security record: {record}", flush=True)
            if "error" in report:
                print(report["error"], flush=True)
        return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
