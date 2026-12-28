"""Reset only the existing Commerce Architect Railway sandbox."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


REPOSITORY = "empowerment-forge/commerce-architect"
PACKAGES = {role: f"ghcr.io/{REPOSITORY}-{role}" for role in ("backend", "frontend")}
PROJECT = "3ee1b9eb-3197-4b93-9ddd-de9e3f09c433"
ENVIRONMENT = "c7660769-30c6-42ac-835b-ea7d5ebc38dc"
SERVICES = {
    "backend": ("a5757f60-f2ad-4acd-849c-466e67c6b1a0", "backend - sandbox"),
    "frontend": ("343b5841-171e-4f3d-820c-f8aa9cb51da1", "frontend - sandbox"),
    "postgres": ("160bede1-779b-4933-88f3-31198b53d6ff", "CA Sandbox Postgres"),
}
HOST = "sandbox.empowerment-forge.com"
PREDEPLOY = ["python manage.py migrate --noinput"]
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
OFFLINE = {"REMOVED", "FAILED", "SKIPPED"}
IDLE = OFFLINE | {"SUCCESS", "SLEEPING", "CRASHED"}
IN_PROGRESS = {"QUEUED", "INITIALIZING", "WAITING", "BUILDING", "DEPLOYING"}
UNINITIALIZED = {
    "code": "installation_uninitialized",
    "detail": "The installation has not been initialized.",
}
DEPLOYMENT_FIELDS = "id projectId environmentId serviceId status"
INSTANCE_FIELDS = f"""
  serviceId serviceName environmentId
  source {{ image repo }}
  healthcheckPath preDeployCommand
  latestDeployment {{ {DEPLOYMENT_FIELDS} }}
  activeDeployments {{ {DEPLOYMENT_FIELDS} }}
"""


class ResetError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ResetError(message)


def run(label, *command, payload="", timeout=30):
    # Never relay stdout/stderr on failure. Railway and SSH diagnostics can
    # contain credential values. Secrets enter API calls via stdin only.
    try:
        result = subprocess.run(
            command, input=payload, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"},
        )
    except subprocess.TimeoutExpired:
        raise ResetError(f"{label} timed out. Inspect the current state before retrying.") from None
    except OSError:
        raise ResetError(f"{label} could not start. Check that {command[0]} is installed.") from None
    require(result.returncode == 0, f"{label} failed. Check access and the target in the corresponding tool.")
    return result.stdout


def github(path, *, paginated=False):
    flags = ("--paginate",) if paginated else ()
    output = run("GitHub publication lookup", "gh", "api", *flags, f"repos/{REPOSITORY}/{path}")
    if not paginated:
        return json.loads(output)
    # gh versions without --slurp concatenate page objects without separators.
    pages = []
    decoder = json.JSONDecoder()
    output = output.lstrip()
    while output:
        page, end = decoder.raw_decode(output)
        pages.append(page)
        output = output[end:].lstrip()
    return pages


def artifacts_named(name):
    pages = github(f"actions/artifacts?name={name}&per_page=100", paginated=True)
    return [
        artifact for page in pages for artifact in page["artifacts"]
        if artifact["name"] == name and artifact["expired"] is False
    ]


def publication_run(artifact):
    run_id = artifact["workflow_run"]["id"]
    require(type(run_id) is int and run_id > 0, "Invalid publication run identity.")
    workflow = github(f"actions/runs/{run_id}")
    if not (
        workflow["id"] == run_id and workflow["event"] == "workflow_dispatch"
        and workflow["head_branch"] == "develop" and workflow["path"] == ".github/workflows/ci.yml"
        and workflow["head_repository"]["full_name"] == REPOSITORY
        and workflow["conclusion"] == "success"
    ):
        return None
    attempt = workflow["run_attempt"]
    require(type(attempt) is int and attempt > 0, "Invalid publication run attempt.")
    pages = github(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", paginated=True)
    publishers = [
        job["id"] for page in pages for job in page["jobs"]
        if job["name"] == "publish-feature-candidate" and job["conclusion"] == "success"
    ]
    if len(publishers) != 1:
        return None
    job_id = publishers[0]
    require(type(job_id) is int and job_id > 0, "Invalid publication job identity.")
    return run_id, attempt, job_id


def download_receipt(run_id, name, directory):
    run(
        "Download GitHub publication receipt", "gh", "run", "download", str(run_id),
        "--repo", REPOSITORY, "--name", name, "--dir", directory,
    )


def legacy_publication_evidence(job_id, sha):
    log = run(
        "Read successful publication job evidence", "gh", "api",
        f"repos/{REPOSITORY}/actions/jobs/{job_id}/logs",
    )
    marker = "##[group]Run bash scripts/ci/publish-feature-candidate.sh publish"
    sections = log.split(marker)
    require(len(sections) == 2 and "##[endgroup]" in sections[1],
            "Cannot identify the trusted publication step in the historical job log.")
    step = sections[1].split("##[endgroup]", 1)[0]
    fields = {}
    for key in ("IMAGE_SHA", "BACKEND_ID", "FRONTEND_ID"):
        matches = re.findall(rf"^[0-9T:.Z-]+ +{key}: ([^\s]+)$", step, re.MULTILINE)
        require(len(matches) == 1, f"Missing or ambiguous {key} in the historical publication step.")
        fields[key] = matches[0]
    require(fields["IMAGE_SHA"] == sha, "The historical publication step identifies a different source SHA.")
    return {
        role: {"image": f"{package}@{fields[role.upper() + '_ID']}"}
        for role, package in PACKAGES.items()
    }


def publication_evidence(sha):
    name = f"feature-candidate-receipt-{sha}"
    receipts = artifacts_named(name)
    for artifact in sorted(receipts, key=lambda row: row["id"], reverse=True):
        published = publication_run(artifact)
        if published is None:
            continue
        run_id, attempt, _ = published
        with TemporaryDirectory(prefix="commerce-candidate-") as directory:
            download_receipt(run_id, name, directory)
            record = Path(directory) / "receipt.json"
            require(record.is_file() and record.stat().st_size <= 8192, "Missing or oversized publication receipt.")
            receipt = json.loads(record.read_text())
        require(
            receipt["schema"] == "commerce-architect-feature-candidate/v1"
            and receipt["source_sha"] == sha and receipt["run_id"] == run_id
            and receipt["run_attempt"] == attempt,
            "Publication receipt does not identify the requested SHA and successful workflow attempt.",
        )
        for role in PACKAGES:
            require(DIGEST.fullmatch(receipt[role]["image_id"]), f"Missing or invalid {role} image ID in the receipt.")
        return {role: receipt[role] for role in PACKAGES}

    # Legacy run discovery uses the two existing validation artifacts' names.
    # For containerd builds the trusted publication step recorded both exact
    # index digests as validated image IDs. Require those IDs to match GHCR.
    archives = {role: artifacts_named(f"{role}-image-{sha}") for role in PACKAGES}
    frontend_runs = {artifact["workflow_run"]["id"] for artifact in archives["frontend"]}
    for artifact in sorted(archives["backend"], key=lambda row: row["id"], reverse=True):
        if artifact["workflow_run"]["id"] not in frontend_runs:
            continue
        published = publication_run(artifact)
        if published is not None:
            return legacy_publication_evidence(published[2], sha)

    raise ResetError(
        "No verified publication receipt or historical publication evidence. "
        "Publish the SHA through the develop feature workflow before retrying."
    )



def registry_config_digest(role, pin):
    def manifest(ref):
        return json.loads(run(
            f"Inspect digest-pinned {role} GHCR manifest", "oras", "manifest", "fetch", ref,
        ))

    image = manifest(pin)
    if "manifests" in image:
        attestation_key = "vnd.docker.reference.type"
        runnable = [
            entry for entry in image["manifests"]
            if entry.get("annotations", {}).get(attestation_key) != "attestation-manifest"
        ]
        require(len(runnable) == 1, f"Expected one CI-validated platform in the {role} registry index.")
        platform = runnable[0].get("platform", {})
        digest = runnable[0]["digest"]
        require(
            platform.get("os") == "linux" and platform.get("architecture") == "amd64"
            and DIGEST.fullmatch(digest),
            f"Unexpected {role} runtime platform or digest in the registry index.",
        )
        require(
            all(entry == runnable[0] or (
                entry.get("platform") == {"os": "unknown", "architecture": "unknown"}
                and entry["annotations"].get("vnd.docker.reference.digest") == digest
            ) for entry in image["manifests"]),
            f"Unexpected descriptors alongside the validated {role} runtime manifest.",
        )
        image = manifest(f"{pin.partition('@')[0]}@{digest}")
    return image.get("config", {}).get("digest")


def resolve_artifacts(sha):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "Supply a full lowercase 40-character Git commit SHA.")
    evidence = publication_evidence(sha)
    images = {}
    for role, package in PACKAGES.items():
        record = evidence[role]
        descriptor = json.loads(run(
            f"Resolve {role} GHCR candidate tag", "oras", "manifest", "fetch", "--descriptor",
            f"{package}:feature-candidate-{sha}",
        ))
        digest = descriptor["digest"]
        require(DIGEST.fullmatch(digest), f"Invalid {role} GHCR manifest digest.")
        pin = f"{package}@{digest}"
        require(record["image"] == pin, f"{role} candidate tag differs from the verified publication evidence.")
        config_digest = registry_config_digest(role, pin)
        require(DIGEST.fullmatch(config_digest or ""), f"Missing config digest for the {role} runtime image.")
        require(
            record.get("image_id", digest) in {digest, config_digest},
            f"{role} registry image differs from the CI-validated image.",
        )
        images[role] = pin
    return images


def railway(label, query, **variables):
    response = json.loads(run(
        label, "railway", "api", query, "--compact", "--variables", "@-",
        payload=json.dumps(variables),
    ))
    require(not response.get("errors") and isinstance(response.get("data"), dict), f"{label} returned an API error.")
    return response["data"]


def checked_deployment(row, role):
    require(
        UUID.fullmatch(row["id"]) and row["projectId"] == PROJECT
        and row["environmentId"] == ENVIRONMENT and row["serviceId"] == SERVICES[role][0],
        f"Railway returned a {role} deployment outside the exact sandbox target.",
    )
    return row


def instance(role):
    fields = INSTANCE_FIELDS
    if role == "frontend":
        fields += "domains { customDomains { domain projectId environmentId serviceId } }"
    row = railway(
        f"Read {role} sandbox service",
        "query($env:String!, $service:String!) { serviceInstance(environmentId:$env, serviceId:$service) {"
        + fields + "} }",
        env=ENVIRONMENT, service=SERVICES[role][0],
    )["serviceInstance"]
    require(
        row is not None and row["environmentId"] == ENVIRONMENT
        and (row["serviceId"], row["serviceName"]) == SERVICES[role],
        f"The {role} service instance does not match the pinned sandbox identity.",
    )
    if role == "backend":
        require(row["preDeployCommand"] == PREDEPLOY and row["healthcheckPath"] == "/health/",
                "Sandbox backend migration command or Railway health check differs from the expected settings.")
    if role == "frontend":
        require(
            {"domain": HOST, "projectId": PROJECT, "serviceId": row["serviceId"], "environmentId": ENVIRONMENT}
            in row["domains"]["customDomains"],
            "Sandbox public domain is not attached to the pinned frontend.",
        )
    for deployment in row["activeDeployments"]:
        checked_deployment(deployment, role)
    if row["latestDeployment"] is not None:
        checked_deployment(row["latestDeployment"], role)
    return row


def verify_bindings():
    labels = ("backend", "frontend", "postgres")
    fields = " ".join(
        f"{role}:variables(projectId:$project,environmentId:$env,serviceId:${role})" for role in labels
    )
    declaration = ", ".join(f"${role}:String!" for role in labels)
    values = railway(
        "Verify resolved sandbox network and database bindings",
        f"query($project:String!, $env:String!, {declaration}) {{ {fields} }}",
        project=PROJECT, env=ENVIRONMENT, **{role: SERVICES[role][0] for role in labels},
    )
    backend, frontend, db = (values[role] for role in labels)
    for role in labels:
        require(
            values[role]["RAILWAY_PROJECT_ID"] == PROJECT
            and values[role]["RAILWAY_ENVIRONMENT_ID"] == ENVIRONMENT
            and values[role]["RAILWAY_SERVICE_ID"] == SERVICES[role][0],
            f"Resolved {role} variables do not belong to the pinned sandbox.",
        )
    require(
        backend["DATABASE_HOST"] == db["RAILWAY_PRIVATE_DOMAIN"]
        and backend["DATABASE_NAME"] == db["PGDATABASE"] == "railway"
        and backend["DATABASE_USER"] == db["PGUSER"] == "postgres"
        and str(backend["DATABASE_PORT"]) == str(db["PGPORT"])
        and bool(db["PGPASSWORD"]) and backend["DATABASE_PASSWORD"] == db["PGPASSWORD"]
        and frontend["BACKEND_HOST"] == backend["RAILWAY_PRIVATE_DOMAIN"]
        and str(frontend["BACKEND_PORT"]) == str(backend["PORT"]),
        "Sandbox backend, frontend or PostgreSQL bindings differ from the expected private links.",
    )


def verify_targets():
    project = railway(
        "Verify sandbox project and environment",
        """query($id: String!) {
          project(id:$id) { id environments {edges {node {id name}}}
            services {edges {node {id name}}} }
        }""", id=PROJECT,
    )["project"]
    require(project is not None and project["id"] == PROJECT, "Railway project identity did not match.")
    require(
        [edge["node"]["id"] for edge in project["environments"]["edges"]
         if edge["node"]["name"] == "sandbox"] == [ENVIRONMENT],
        "Railway sandbox environment name or ID did not match.",
    )
    for service_id, name in SERVICES.values():
        require(
            [edge["node"]["id"] for edge in project["services"]["edges"]
             if edge["node"]["name"] == name] == [service_id],
            "A Railway sandbox service name or ID did not match.",
        )
    rows = {role: instance(role) for role in SERVICES}
    for role, row in rows.items():
        latest = row["latestDeployment"]
        require(latest is None or latest["status"] in IDLE,
                f"A {role} deployment is in flight. Allow it to settle and rerun preflight.")
    db = rows["postgres"]["activeDeployments"]
    require(len(db) == 1 and db[0]["status"] == "SUCCESS",
            "Expected one running sandbox PostgreSQL deployment.")
    for role, package in PACKAGES.items():
        source = rows[role]["source"]
        require(source is not None and source["repo"] is None
                and source["image"].startswith((package + "@", package + ":")),
                f"Sandbox {role} is not connected to its expected GHCR image package.")
    verify_bindings()
    return rows


def deployment(role, deployment_id):
    row = railway(
        f"Check {role} deployment",
        "query($id:String!) { deployment(id:$id) {" + DEPLOYMENT_FIELDS + " meta} }",
        id=deployment_id,
    )["deployment"]
    require(row is not None and row["id"] == deployment_id, f"Cannot verify the exact {role} deployment.")
    return checked_deployment(row, role)


def wait_for(label, check, *, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(3)
    raise ResetError(f"{label} did not complete in {timeout} seconds. Inspect Railway before rerunning.")


def offline(row):
    latest = row["latestDeployment"]
    return not row["activeDeployments"] and (latest is None or latest["status"] in OFFLINE)


def stop_service(role, expected):
    row = instance(role)
    require(row == expected, f"Sandbox {role} deployment or configuration changed after preflight.")
    active = {entry["id"] for entry in row["activeDeployments"]}
    latest = row["latestDeployment"]
    if latest is not None and latest["status"] not in OFFLINE:
        active.add(latest["id"])
    for deployment_id in sorted(active):
        result = railway(
            f"Remove {role} deployment",
            "mutation($id:String!) { deploymentRemove(id:$id) }", id=deployment_id,
        )
        require(result["deploymentRemove"] is True, f"Railway refused to remove the {role} deployment.")
    wait_for(
        f"{role} shutdown",
        lambda: offline(instance(role))
        and all(deployment(role, item)["status"] == "REMOVED" for item in active),
        timeout=180,
    )


def sql(label, database, *statements):
    # Railway SSH executes one remote shell command. Use the local PostgreSQL
    # socket in the pinned service and never retrieve a database password.
    command = shlex.join([
        "psql", "-XqAtw", "-h", "/var/run/postgresql", "-U", "postgres", "-d", database,
        "-v", "ON_ERROR_STOP=1", *[part for statement in statements for part in ("-c", statement)],
    ])
    return run(
        label, "railway", "ssh", "--project", PROJECT, "--environment", ENVIRONMENT,
        "--service", SERVICES["postgres"][0], command, timeout=45,
    ).strip()


def verify_database(*, offline_required=False):
    result = sql(
        "Read sandbox application database identity and activity", "postgres",
        """SELECT current_database(), current_user,
          COALESCE((SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='railway'), 'missing'),
          (SELECT count(*) FROM pg_stat_activity WHERE datname='railway');""",
    ).split("|")
    require(
        len(result) == 4 and result[:2] == ["postgres", "postgres"]
        and result[2] in {"postgres", "missing"} and result[3].isdigit(),
        "Unexpected sandbox database name, owner or maintenance connection.",
    )
    if offline_required:
        require(result[3] == "0", "Application database still has connections. Close them and rerun.")
    return result[2]


def recreate_database():
    sql(
        "Recreate the sandbox application database", "postgres",
        "SET lock_timeout = '5s'; SET statement_timeout = '30s';",
        """DO $$ BEGIN
          IF current_database() <> 'postgres' OR current_user <> 'postgres'
            OR EXISTS (SELECT FROM pg_database WHERE datname='railway' AND pg_get_userbyid(datdba)<>'postgres')
            OR EXISTS (SELECT FROM pg_stat_activity WHERE datname='railway')
          THEN RAISE EXCEPTION 'sandbox database preconditions changed'; END IF;
        END $$;""",
        'DROP DATABASE IF EXISTS "railway";',
        'CREATE DATABASE "railway" WITH OWNER "postgres" TEMPLATE template0;',
    )
    require(verify_database(offline_required=True) == "postgres", "New sandbox database owner could not be verified.")
    result = sql(
        "Verify newly created application database has no tables", "railway",
        """SELECT current_database(), current_user, count(*)
           FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema');""",
    )
    require(result == "railway|postgres|0", "The recreated database is not the expected empty application database.")


def rotate_secret():
    secret = secrets.token_hex(32)
    result = railway(
        "Rotate sandbox backend Django secret",
        "mutation($input:VariableUpsertInput!) { variableUpsert(input:$input) }",
        input={
            "projectId": PROJECT, "environmentId": ENVIRONMENT, "serviceId": SERVICES["backend"][0],
            "name": "DJANGO_SECRET_KEY", "value": secret, "skipDeploys": True,
        },
    )
    require(result["variableUpsert"] is True, "Railway refused to rotate the sandbox backend secret.")
    stored = railway(
        "Verify sandbox backend secret update",
        """query($project:String!, $env:String!, $service:String!) {
           variables(projectId:$project, environmentId:$env, serviceId:$service)
        }""", project=PROJECT, env=ENVIRONMENT, service=SERVICES["backend"][0],
    )["variables"]
    require(stored.get("DJANGO_SECRET_KEY") == secret, "Railway did not confirm the sandbox backend secret update.")


def deploy(role, image):
    before = instance(role)
    require(offline(before), f"The {role} service is no longer offline. Inspect concurrent Railway changes.")
    variables = {"env": ENVIRONMENT, "service": SERVICES[role][0]}
    if before["source"]["image"] != image:
        result = railway(
            f"Pin sandbox {role} source",
            """mutation($env:String!, $service:String!, $input:ServiceInstanceUpdateInput!) {
               serviceInstanceUpdate(environmentId:$env, serviceId:$service, input:$input)
            }""", **variables, input={"source": {"image": image}},
        )
        require(result["serviceInstanceUpdate"] is True, f"Railway refused the {role} source update.")

    current = instance(role)
    require(current["source"] == {"image": image, "repo": None}, f"Railway did not persist the {role} source pin.")
    require(offline(current), f"The {role} source update unexpectedly started a deployment. Inspect Railway.")
    deployment_id = railway(
        f"Deploy pinned sandbox {role}",
        """mutation($env:String!, $service:String!) {
           serviceInstanceDeployV2(environmentId:$env, serviceId:$service)
        }""", **variables,
    )["serviceInstanceDeployV2"]
    require(UUID.fullmatch(deployment_id), f"Railway did not return a valid {role} deployment ID.")

    def ready():
        row = deployment(role, deployment_id)
        status = row["status"]
        actual = (row.get("meta") or {}).get("image")
        require(actual in {None, image}, f"Railway deployed a different {role} image from the requested pin.")
        if status in IN_PROGRESS:
            return False
        require(status == "SUCCESS" and actual == image,
                f"The exact {role} deployment did not succeed with the requested image. Inspect Railway.")
        current = instance(role)
        require(
            current["source"] == {"image": image, "repo": None}
            and [item["id"] for item in current["activeDeployments"]] == [deployment_id],
            f"The successful {role} deployment is not the sole active deployment with the expected source.",
        )
        return True

    wait_for(f"{role} deployment", ready, timeout=600)
    return deployment_id


def public_response(path):
    output = run(
        f"Check public HTTPS {path}", "curl", "--disable", "--silent", "--show-error",
        "--proto", "=https", "--max-time", "10", "--max-filesize", "65536",
        "--header", "Accept: application/json", "--write-out", "\n%{http_code}",
        f"https://{HOST}{path}", timeout=15,
    )
    body, status = output.rsplit("\n", 1)
    return int(status), json.loads(body)


def verify_public():
    def ready():
        try:
            return (
                public_response("/health/") == (200, {"status": "ok", "database": "ok"})
                and public_response("/api/installation/description/") == (503, UNINITIALIZED)
                and public_response("/api/products/") == (503, UNINITIALIZED)
            )
        except (ResetError, ValueError):
            return False

    wait_for("Public HTTPS, database health and uninitialized installation checks", ready, timeout=120)


def reset(sha, *, dry_run):
    started = time.monotonic()
    print("Checking the exact published candidate and Railway sandbox.", flush=True)
    images = resolve_artifacts(sha)
    targets = verify_targets()
    db_owner = verify_database()
    print(
        f"Source {sha}\nBackend {images['backend']}\nFrontend {images['frontend']}\n"
        f"Target {PROJECT} / sandbox ({ENVIRONMENT}) / https://{HOST}\n"
        f"Database railway on {SERVICES['postgres'][1]} (current owner: {db_owner})\n"
        "Plan: stop frontend, stop backend, verify no database clients, recreate railway, verify empty, "
        "rotate Django secret, deploy backend and verify health, deploy frontend, verify public responses.",
        flush=True,
    )
    if dry_run:
        print(f"Dry run passed. No changes made. Elapsed {time.monotonic() - started:.1f}s.")
        return
    require(sys.stdin.isatty(), "Destructive reset requires an interactive terminal. Use --dry-run for preflight.")
    require(input("Type RESET SANDBOX to permanently erase the sandbox application database: ") == "RESET SANDBOX",
            "Confirmation did not match. No changes made.")
    try:
        require(verify_targets() == targets and verify_database() == db_owner,
                "Sandbox state changed during confirmation. Review it and rerun.")
        stop_service("frontend", targets["frontend"])
        print("Frontend offline.", flush=True)
        stop_service("backend", targets["backend"])
        print("Backend offline.", flush=True)
        require(offline(instance("frontend")) and offline(instance("backend"))
                and instance("postgres") == targets["postgres"],
                "A deployment changed before database reset. Inspect Railway.")
        verify_database(offline_required=True)
        print("Database owner and absence of application connections verified.", flush=True)
        recreate_database()
        print("Application database recreated and verified empty.", flush=True)
        rotate_secret()
        print("Django secret rotated.", flush=True)
        backend_id = deploy("backend", images["backend"])
        print(f"Backend {backend_id} succeeded with the preserved Railway /health/ check.", flush=True)
        frontend_id = deploy("frontend", images["frontend"])
        print(f"Frontend {frontend_id} succeeded.", flush=True)
        verify_public()
        print("Public HTTPS, database health and uninitialized installation verified.")
    except (ResetError, KeyError, TypeError, ValueError, OSError, KeyboardInterrupt):
        print("Reset stopped. Some steps may have completed. See Build and Deploy for recovery before rerunning.",
              file=sys.stderr)
        raise
    finally:
        print(f"Elapsed {time.monotonic() - started:.1f}s.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha", help="Full, validated feature-candidate commit SHA")
    parser.add_argument("--dry-run", action="store_true", help="Verify artifacts and sandbox targets without mutations")
    options = parser.parse_args()
    try:
        reset(options.sha, dry_run=options.dry_run)
    except ResetError as error:
        parser.exit(1, f"Sandbox reset: {error}\n")
    except (KeyError, TypeError, ValueError, OSError):
        parser.exit(1, "Sandbox reset: Unexpected external response. Verify tool versions and target access.\n")
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "Sandbox reset interrupted. Review the last completed step.\n")


if __name__ == "__main__":
    main()
