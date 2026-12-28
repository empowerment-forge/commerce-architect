"""Reset an explicitly configured disposable Commerce Architect Railway sandbox."""

import argparse
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

SERVICE_ROLES = ("backend", "frontend", "postgres")
IMAGE_ROLES = ("backend", "frontend")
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


@dataclass(frozen=True)
class SandboxConfig:
    project: str
    environment: str
    environment_name: str
    services: dict[str, tuple[str, str]]
    database: str
    maintenance_database: str
    database_user: str
    host: str
    repository: str
    packages: dict[str, str]

    @property
    def confirmation(self):
        return f"RESET SANDBOX {self.host} {self.environment}"


def default_config_path():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    require(base.is_absolute(), "XDG_CONFIG_HOME must be absolute. Use --config to specify an external file.")
    return base / "commerce-architect" / "railway-sandbox-reset.json"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "The configuration contains duplicate JSON keys.")
        result[key] = value
    return result


def fields(value, expected, label):
    require(isinstance(value, dict) and value.keys() == set(expected.split()),
            f"The {label} configuration has missing or unexpected fields.")


def target(value, label):
    fields(value, "id name", label)
    require(isinstance(value["id"], str) and UUID.fullmatch(value["id"]),
            f"The {label} ID must be a lowercase UUID.")
    require(isinstance(value["name"], str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,127}", value["name"])
            and value["name"] == value["name"].strip(), f"Invalid {label} name.")
    return value["id"], value["name"]


def read_config(path, *, private=False):
    try:
        path = path.expanduser().resolve()
        require(not path.is_relative_to(Path(__file__).resolve().parents[1]),
                "The configuration must be outside the repository, including its resolved location.")
        require(path.is_file() and path.stat().st_size <= 16384,
                "Configuration file is missing, unreadable, or too large. Use --config with an external JSON file.")
        with path.open(encoding="utf-8") as stream:
            if private:
                info = os.fstat(stream.fileno())
                require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0,
                        "Bootstrap configuration must be owned by the caller and private (chmod 600).")
            return json.load(stream, object_pairs_hook=unique_object)
    except (OSError, ValueError, RuntimeError):
        raise ResetError("Cannot read valid JSON configuration. Use --config with an external JSON file.") from None


def parse_target(data):
    project = data["project_id"]
    require(isinstance(project, str) and UUID.fullmatch(project), "The project ID must be a lowercase UUID.")
    environment, environment_name = target(data["environment"], "environment")
    fields(data["services"], "backend frontend postgres", "services")
    services = {role: target(data["services"][role], f"{role} service") for role in SERVICE_ROLES}
    require(len({project, environment, *(value[0] for value in services.values())}) == 5
            and len({value[1].casefold() for value in services.values()}) == 3,
            "Target IDs and service names must be distinct.")

    public_url = data["public_url"]
    require(isinstance(public_url, str) and re.fullmatch(
        r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]", public_url
    ), "The public URL must be an HTTPS DNS origin without credentials, a path, or a port.")
    publication = data["publication"]
    fields(publication, "github_repository backend_image frontend_image", "publication")
    repository = publication["github_repository"]
    require(isinstance(repository, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9_.-]*", repository),
            "The publication repository must be a lowercase GitHub owner/repository.")
    packages = {role: publication[f"{role}_image"] for role in IMAGE_ROLES}
    require(all(isinstance(image, str) and re.fullmatch(
        rf"ghcr\.io/{re.escape(repository.split('/')[0])}/[a-z0-9]+(?:[._-][a-z0-9]+)*", image
    ) for image in packages.values()) and packages["backend"] != packages["frontend"],
            "Configure two distinct, untagged GHCR image packages owned by the publication repository owner.")

    return project, environment, environment_name, services, public_url.removeprefix("https://"), repository, packages


def load_config(path):
    data = read_config(path)
    fields(data, "disposable_sandbox project_id environment services database public_url publication", "reset")
    require(data["disposable_sandbox"] is True, "Set disposable_sandbox to true for a disposable installation.")
    project, environment, environment_name, services, host, repository, packages = parse_target(data)
    labels = set(re.split(r"[ ._-]+", environment_name.lower()))
    require("sandbox" in labels and not labels.intersection({"prod", "production", "dev", "development"}),
            "Use a disposable environment whose name includes sandbox and excludes development and production.")
    database = data["database"]
    fields(database, "name maintenance_database username", "database")
    require(all(isinstance(value, str) and re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value)
                for value in database.values()), "Database names and username must be lowercase SQL identifiers.")
    require(database["name"] not in {database["maintenance_database"], "postgres", "template0", "template1"},
            "The application database must be distinct from the maintenance and PostgreSQL system databases.")

    return SandboxConfig(
        project, environment, environment_name, services, database["name"], database["maintenance_database"],
        database["username"], host, repository, packages,
    )


def run(label, *command, payload="", timeout=30):
    # Never relay stdout/stderr on failure. Railway and SSH diagnostics can
    # contain credential values. Secrets enter API calls via stdin only.
    try:
        result = subprocess.run(
            command, input=payload, capture_output=True, text=True, timeout=timeout, check=False,
            env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"},
        )
    except subprocess.TimeoutExpired:
        raise ResetError(f"{label} timed out. Inspect the current state before retrying.") from None
    except OSError:
        raise ResetError(f"{label} could not start. Check that {command[0]} is installed.") from None
    require(result.returncode == 0, f"{label} failed. Check access and the target in the corresponding tool.")
    return result.stdout


def github(config, path, *, paginated=False):
    flags = ("--paginate",) if paginated else ()
    output = run("GitHub publication lookup", "gh", "api", *flags, f"repos/{config.repository}/{path}")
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


def artifacts_named(config, name):
    pages = github(config, f"actions/artifacts?name={name}&per_page=100", paginated=True)
    return [
        artifact for page in pages for artifact in page["artifacts"]
        if artifact["name"] == name and artifact["expired"] is False
    ]


def publication_run(config, artifact):
    run_id = artifact["workflow_run"]["id"]
    require(type(run_id) is int and run_id > 0, "Invalid publication run identity.")
    workflow = github(config, f"actions/runs/{run_id}")
    if not (
        workflow["id"] == run_id and workflow["event"] == "workflow_dispatch"
        and workflow["head_branch"] == "develop" and workflow["path"] == ".github/workflows/ci.yml"
        and workflow["head_repository"]["full_name"] == config.repository
        and workflow["conclusion"] == "success"
    ):
        return None
    attempt = workflow["run_attempt"]
    require(type(attempt) is int and attempt > 0, "Invalid publication run attempt.")
    pages = github(config, f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", paginated=True)
    publishers = [
        job["id"] for page in pages for job in page["jobs"]
        if job["name"] == "publish-feature-candidate" and job["conclusion"] == "success"
    ]
    if len(publishers) != 1:
        return None
    job_id = publishers[0]
    require(type(job_id) is int and job_id > 0, "Invalid publication job identity.")
    return run_id, attempt, job_id


def download_receipt(config, run_id, name, directory):
    run(
        "Download GitHub publication receipt", "gh", "run", "download", str(run_id),
        "--repo", config.repository, "--name", name, "--dir", directory,
    )


def legacy_publication_evidence(config, job_id, sha):
    log = run(
        "Read successful publication job evidence", "gh", "api",
        f"repos/{config.repository}/actions/jobs/{job_id}/logs",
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
        for role, package in config.packages.items()
    }


def publication_evidence(config, sha):
    name = f"feature-candidate-receipt-{sha}"
    receipts = artifacts_named(config, name)
    for artifact in sorted(receipts, key=lambda row: row["id"], reverse=True):
        published = publication_run(config, artifact)
        if published is None:
            continue
        run_id, attempt, _ = published
        with TemporaryDirectory(prefix="commerce-candidate-") as directory:
            download_receipt(config, run_id, name, directory)
            record = Path(directory) / "receipt.json"
            require(record.is_file() and record.stat().st_size <= 8192, "Missing or oversized publication receipt.")
            receipt = json.loads(record.read_text())
        require(
            receipt["schema"] == "commerce-architect-feature-candidate/v1"
            and receipt["source_sha"] == sha and receipt["run_id"] == run_id
            and receipt["run_attempt"] == attempt,
            "Publication receipt does not identify the requested SHA and successful workflow attempt.",
        )
        for role in config.packages:
            require(DIGEST.fullmatch(receipt[role]["image_id"]), f"Missing or invalid {role} image ID in the receipt.")
        return {role: receipt[role] for role in config.packages}

    # Legacy run discovery uses the two existing validation artifacts' names.
    # For containerd builds the trusted publication step recorded both exact
    # index digests as validated image IDs. Require those IDs to match GHCR.
    archives = {role: artifacts_named(config, f"{role}-image-{sha}") for role in config.packages}
    frontend_runs = {artifact["workflow_run"]["id"] for artifact in archives["frontend"]}
    for artifact in sorted(archives["backend"], key=lambda row: row["id"], reverse=True):
        if artifact["workflow_run"]["id"] not in frontend_runs:
            continue
        published = publication_run(config, artifact)
        if published is not None:
            return legacy_publication_evidence(config, published[2], sha)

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


def resolve_artifacts(config, sha):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "Supply a full lowercase 40-character Git commit SHA.")
    evidence = publication_evidence(config, sha)
    images = {}
    for role, package in config.packages.items():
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


def checked_deployment(config, row, role):
    require(
        UUID.fullmatch(row["id"]) and row["projectId"] == config.project
        and row["environmentId"] == config.environment and row["serviceId"] == config.services[role][0],
        f"Railway returned a {role} deployment outside the exact configured target.",
    )
    return row


def instance(config, role):
    fields = INSTANCE_FIELDS
    if role == "frontend":
        fields += "domains { customDomains { domain projectId environmentId serviceId } }"
    row = railway(
        f"Read {role} service",
        "query($env:String!, $service:String!) { serviceInstance(environmentId:$env, serviceId:$service) {"
        + fields + "} }",
        env=config.environment, service=config.services[role][0],
    )["serviceInstance"]
    require(
        row is not None and row["environmentId"] == config.environment
        and (row["serviceId"], row["serviceName"]) == config.services[role],
        f"The {role} service instance does not match the pinned service identity.",
    )
    if role == "backend":
        require(row["preDeployCommand"] == PREDEPLOY and row["healthcheckPath"] == "/health/",
                "Railway backend migration command or Railway health check differs from the expected settings.")
    if role == "frontend":
        require(
            {"domain": config.host, "projectId": config.project, "serviceId": row["serviceId"], "environmentId": config.environment}
            in row["domains"]["customDomains"],
            "Railway public domain is not attached to the pinned frontend.",
        )
    for deployment in row["activeDeployments"]:
        checked_deployment(config, deployment, role)
    if row["latestDeployment"] is not None:
        checked_deployment(config, row["latestDeployment"], role)
    return row


def verify_bindings(config, *, check_invitation_origin=False):
    labels = SERVICE_ROLES
    fields = " ".join(
        f"{role}:variables(projectId:$project,environmentId:$env,serviceId:${role})" for role in labels
    )
    declaration = ", ".join(f"${role}:String!" for role in labels)
    values = railway(
        "Verify resolved network and database bindings",
        f"query($project:String!, $env:String!, {declaration}) {{ {fields} }}",
        project=config.project, env=config.environment, **{role: config.services[role][0] for role in labels},
    )
    backend, frontend, db = (values[role] for role in labels)
    for role in labels:
        require(
            values[role]["RAILWAY_PROJECT_ID"] == config.project
            and values[role]["RAILWAY_ENVIRONMENT_ID"] == config.environment
            and values[role]["RAILWAY_SERVICE_ID"] == config.services[role][0],
            f"Resolved {role} variables do not belong to the pinned sandbox.",
        )
    require(
        backend["DATABASE_HOST"] == db["RAILWAY_PRIVATE_DOMAIN"]
        and backend["DATABASE_NAME"] == db["PGDATABASE"] == config.database
        and backend["DATABASE_USER"] == db["PGUSER"] == config.database_user
        and str(backend["DATABASE_PORT"]) == str(db["PGPORT"])
        and bool(db["PGPASSWORD"]) and backend["DATABASE_PASSWORD"] == db["PGPASSWORD"]
        and frontend["BACKEND_HOST"] == backend["RAILWAY_PRIVATE_DOMAIN"]
        and str(frontend["BACKEND_PORT"]) == str(backend["PORT"]),
        "Railway backend, frontend or PostgreSQL bindings differ from the expected private links.",
    )

    if check_invitation_origin:
        require(all(isinstance(domain, str) and re.fullmatch(r"[a-z0-9-]+\.railway\.internal", domain)
                    for domain in (backend["RAILWAY_PRIVATE_DOMAIN"], db["RAILWAY_PRIVATE_DOMAIN"]))
                and backend["RAILWAY_PRIVATE_DOMAIN"] != db["RAILWAY_PRIVATE_DOMAIN"]
                and all(re.fullmatch(r"[0-9]{1,5}", str(port)) and 0 < int(port) <= 65535
                        for port in (backend["PORT"], db["PGPORT"])),
                "Railway private domain or service port is missing or invalid.")
        require(backend["AUTH_FRONTEND_BASE_URL"].rstrip("/") == f"https://{config.host}",
                "Backend invitation origin differs from the expected frontend URL.")


def verify_targets(config, *, project_name=None):
    project = railway(
        "Verify project and environment",
        """query($id: String!) {
          project(id:$id) { id name environments {edges {node {id name}}}
            services {edges {node {id name}}} }
        }""", id=config.project,
    )["project"]
    require(project is not None and project["id"] == config.project
            and (project_name is None or project["name"] == project_name), "Railway project identity did not match.")
    require(
        [edge["node"]["id"] for edge in project["environments"]["edges"]
         if edge["node"]["name"] == config.environment_name] == [config.environment],
        "Railway environment name or ID did not match.",
    )
    for service_id, name in config.services.values():
        require(
            [edge["node"]["id"] for edge in project["services"]["edges"]
             if edge["node"]["name"] == name] == [service_id],
            "A Railway service name or ID did not match.",
        )
    rows = {role: instance(config, role) for role in config.services}
    for role, row in rows.items():
        latest = row["latestDeployment"]
        require(latest is None or latest["status"] in IDLE,
                f"A {role} deployment is in flight. Allow it to settle and rerun preflight.")
    db = rows["postgres"]["activeDeployments"]
    require(len(db) == 1 and db[0]["status"] == "SUCCESS",
            "Expected one running PostgreSQL deployment.")
    for role, package in config.packages.items():
        source = rows[role]["source"]
        require(source is not None and source["repo"] is None
                and source["image"].startswith((package + "@", package + ":")),
                f"Railway {role} is not connected to its expected GHCR image package.")
    verify_bindings(config, check_invitation_origin=project_name is not None)
    return rows


def deployment(config, role, deployment_id):
    row = railway(
        f"Check {role} deployment",
        "query($id:String!) { deployment(id:$id) {" + DEPLOYMENT_FIELDS + " meta} }",
        id=deployment_id,
    )["deployment"]
    require(row is not None and row["id"] == deployment_id, f"Cannot verify the exact {role} deployment.")
    return checked_deployment(config, row, role)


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


def stop_service(config, role, expected):
    row = instance(config, role)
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
        lambda: offline(instance(config, role))
        and all(deployment(config, role, item)["status"] == "REMOVED" for item in active),
        timeout=180,
    )


def sql(config, label, database, *statements):
    # Railway SSH executes one remote shell command. Use the local PostgreSQL
    # socket in the pinned service and never retrieve a database password.
    command = shlex.join([
        "psql", "-XqAtw", "-h", "/var/run/postgresql", "-U", config.database_user, "-d", database,
        "-v", "ON_ERROR_STOP=1", *[part for statement in statements for part in ("-c", statement)],
    ])
    return run(
        label, "railway", "ssh", "--project", config.project, "--environment", config.environment,
        "--service", config.services["postgres"][0], command, timeout=45,
    ).strip()


def verify_database(config, *, offline_required=False):
    result = sql(
        config, "Read sandbox application database identity and activity", config.maintenance_database,
        f"""SELECT current_database(), current_user,
          COALESCE((SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='{config.database}'), '!'),
          (SELECT count(*) FROM pg_stat_activity WHERE datname='{config.database}');""",
    ).split("|")
    require(
        len(result) == 4 and result[:2] == [config.maintenance_database, config.database_user]
        and result[2] in {config.database_user, "!"} and result[3].isdigit(),
        "Unexpected sandbox database name, owner or maintenance connection.",
    )
    if offline_required:
        require(result[3] == "0", "Application database still has connections. Close them and rerun.")
    return result[2] if result[2] != "!" else None


def recreate_database(config):
    # Configuration accepts only simple lowercase SQL identifiers.
    sql(
        config, "Recreate the sandbox application database", config.maintenance_database,
        "SET lock_timeout = '5s'; SET statement_timeout = '30s';",
        f"""DO $$ BEGIN
          IF current_database() <> '{config.maintenance_database}' OR current_user <> '{config.database_user}'
            OR EXISTS (SELECT FROM pg_database WHERE datname='{config.database}'
                       AND pg_get_userbyid(datdba)<>'{config.database_user}')
            OR EXISTS (SELECT FROM pg_stat_activity WHERE datname='{config.database}')
          THEN RAISE EXCEPTION 'sandbox database preconditions changed'; END IF;
        END $$;""",
        f'DROP DATABASE IF EXISTS "{config.database}";',
        f'CREATE DATABASE "{config.database}" WITH OWNER "{config.database_user}" TEMPLATE template0;',
    )
    require(verify_database(config, offline_required=True) == config.database_user,
            "New sandbox database owner could not be verified.")
    result = sql(
        config, "Verify newly created application database has no tables", config.database,
        """SELECT current_database(), current_user, count(*)
           FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema');""",
    )
    require(result == f"{config.database}|{config.database_user}|0",
            "The recreated database is not the expected empty application database.")


def rotate_secret(config):
    secret = secrets.token_hex(32)
    result = railway(
        "Rotate sandbox backend Django secret",
        "mutation($input:VariableUpsertInput!) { variableUpsert(input:$input) }",
        input={
            "projectId": config.project, "environmentId": config.environment, "serviceId": config.services["backend"][0],
            "name": "DJANGO_SECRET_KEY", "value": secret, "skipDeploys": True,
        },
    )
    require(result["variableUpsert"] is True, "Railway refused to rotate the sandbox backend secret.")
    stored = railway(
        "Verify sandbox backend secret update",
        """query($project:String!, $env:String!, $service:String!) {
           variables(projectId:$project, environmentId:$env, serviceId:$service)
        }""", project=config.project, env=config.environment, service=config.services["backend"][0],
    )["variables"]
    require(stored.get("DJANGO_SECRET_KEY") == secret, "Railway did not confirm the sandbox backend secret update.")


def deploy(config, role, image):
    before = instance(config, role)
    require(offline(before), f"The {role} service is no longer offline. Inspect concurrent Railway changes.")
    variables = {"env": config.environment, "service": config.services[role][0]}
    if before["source"]["image"] != image:
        result = railway(
            f"Pin sandbox {role} source",
            """mutation($env:String!, $service:String!, $input:ServiceInstanceUpdateInput!) {
               serviceInstanceUpdate(environmentId:$env, serviceId:$service, input:$input)
            }""", **variables, input={"source": {"image": image}},
        )
        require(result["serviceInstanceUpdate"] is True, f"Railway refused the {role} source update.")

    current = instance(config, role)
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
        row = deployment(config, role, deployment_id)
        status = row["status"]
        actual = (row.get("meta") or {}).get("image")
        require(actual in {None, image}, f"Railway deployed a different {role} image from the requested pin.")
        if status in IN_PROGRESS:
            return False
        require(status == "SUCCESS" and actual == image,
                f"The exact {role} deployment did not succeed with the requested image. Inspect Railway.")
        current = instance(config, role)
        require(
            current["source"] == {"image": image, "repo": None}
            and [item["id"] for item in current["activeDeployments"]] == [deployment_id],
            f"The successful {role} deployment is not the sole active deployment with the expected source.",
        )
        return True

    wait_for(f"{role} deployment", ready, timeout=600)
    return deployment_id


def public_response(config, path):
    output = run(
        f"Check public HTTPS {path}", "curl", "--disable", "--silent", "--show-error",
        "--proto", "=https", "--max-time", "10", "--max-filesize", "65536",
        "--header", "Accept: application/json", "--write-out", "\n%{http_code}",
        f"https://{config.host}{path}", timeout=15,
    )
    body, status = output.rsplit("\n", 1)
    return int(status), json.loads(body)


def verify_public(config):
    def ready():
        try:
            return (
                public_response(config, "/health/") == (200, {"status": "ok", "database": "ok"})
                and public_response(config, "/api/installation/description/") == (503, UNINITIALIZED)
                and public_response(config, "/api/products/") == (503, UNINITIALIZED)
            )
        except (ResetError, ValueError):
            return False

    wait_for("Public HTTPS, database health and uninitialized installation checks", ready, timeout=120)


def reset(config, sha, *, dry_run):
    started = time.monotonic()
    print("Checking the exact published candidate and Railway sandbox.", flush=True)
    images = resolve_artifacts(config, sha)
    targets = verify_targets(config)
    db_owner = verify_database(config)
    print(
        f"Source {sha}\nBackend {images['backend']}\nFrontend {images['frontend']}\n"
        f"Target {config.project} / {config.environment_name} ({config.environment}) / https://{config.host}\n"
        f"Database {config.database} on {config.services['postgres'][1]} (current owner: {db_owner or 'missing'})\n"
        "Plan: stop frontend, stop backend, verify no database clients, recreate the application database, verify empty, "
        "rotate Django secret, deploy backend and verify health, deploy frontend, verify public responses.",
        flush=True,
    )
    if dry_run:
        print(f"Dry run passed. No changes made. Elapsed {time.monotonic() - started:.1f}s.")
        return
    require(sys.stdin.isatty(), "Destructive reset requires an interactive terminal. Use --dry-run for preflight.")
    require(input(f"Type {config.confirmation} to permanently erase this application database: ") == config.confirmation,
            "Confirmation did not match. No changes made.")
    try:
        require(verify_targets(config) == targets and verify_database(config) == db_owner,
                "Sandbox state changed during confirmation. Review it and rerun.")
        stop_service(config, "frontend", targets["frontend"])
        print("Frontend offline.", flush=True)
        stop_service(config, "backend", targets["backend"])
        print("Backend offline.", flush=True)
        require(offline(instance(config, "frontend")) and offline(instance(config, "backend"))
                and instance(config, "postgres") == targets["postgres"],
                "A deployment changed before database reset. Inspect Railway.")
        verify_database(config, offline_required=True)
        print("Database owner and absence of application connections verified.", flush=True)
        recreate_database(config)
        print("Application database recreated and verified empty.", flush=True)
        rotate_secret(config)
        print("Django secret rotated.", flush=True)
        backend_id = deploy(config, "backend", images["backend"])
        print(f"Backend {backend_id} succeeded with the preserved Railway /health/ check.", flush=True)
        frontend_id = deploy(config, "frontend", images["frontend"])
        print(f"Frontend {frontend_id} succeeded.", flush=True)
        verify_public(config)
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
    parser.add_argument("--config", type=Path, help="Path to an external installation JSON file")
    options = parser.parse_args()
    try:
        config = load_config(options.config if options.config is not None else default_config_path())
        reset(config, options.sha, dry_run=options.dry_run)
    except ResetError as error:
        parser.exit(1, f"Sandbox reset: {error}\n")
    except (KeyError, TypeError, ValueError, OSError):
        parser.exit(1, "Sandbox reset: Unexpected external response. Verify tool versions and target access.\n")
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "Sandbox reset interrupted. Review the last completed step.\n")


if __name__ == "__main__":
    main()
