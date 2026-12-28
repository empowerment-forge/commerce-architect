"""Check the current production candidate without publishing or deploying."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from changes import SHA, commit, documentation_delta, git, tree

REPOSITORY = "empowerment-forge/commerce-architect"
REMOTE = f"https://github.com/{REPOSITORY}.git"
BRANCHES = ("refs/heads/main", "refs/heads/develop")
RECORD_IMAGE = f"ghcr.io/{REPOSITORY}-promotion-records"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DEVELOPMENT_DEPLOYMENT = {
    "environment_id": "ce144653-b03a-4d0f-b306-3b0aabff8dda",
    "backend_service_id": "93c267b7-e8cd-49c4-be9b-abe34aaa4373",
    "frontend_service_id": "430aa8c4-88a5-4b7f-b433-9c0a3ff6e642",
}


def remote_tips():
    output = git("ls-remote", "--exit-code", "--refs", REMOTE, *BRANCHES)
    tips = {ref: sha for sha, ref in (line.split() for line in output.decode().splitlines())}
    if set(tips) != set(BRANCHES) or not all(SHA.fullmatch(sha) for sha in tips.values()):
        raise ValueError("Unable to verify both authoritative GitHub branch tips.")
    return tips[BRANCHES[0]], tips[BRANCHES[1]]


def oras(*args):
    return subprocess.check_output(["oras", *args], text=True, stderr=subprocess.PIPE).strip()


def verify_record(source):
    tag = f"{RECORD_IMAGE}:{source}"
    try:
        digest = oras("resolve", tag)
    except subprocess.CalledProcessError:
        raise ValueError(
            f"Cannot resolve a development promotion record for {source}. "
            "Check GHCR access and, if the record is absent, prepare this exact SHA in development and retry. "
            "Ancestry-only CI does not publish images or records."
        ) from None
    if not DIGEST.fullmatch(digest):
        raise ValueError("GHCR returned an invalid promotion record digest.")

    with tempfile.TemporaryDirectory() as directory:
        try:
            oras("pull", f"{RECORD_IMAGE}@{digest}", "--output", directory)
            record = json.loads((Path(directory) / "promotion.json").read_text(encoding="utf-8"))
        except (subprocess.CalledProcessError, OSError, ValueError):
            raise ValueError("Cannot read the immutable development promotion record from GHCR.") from None

    if (not isinstance(record, dict) or record.get("schema") != "commerce-architect-promotion/v1"
            or record.get("source_sha") != source):
        raise ValueError("Promotion record does not match the exact develop candidate.")
    development = record.get("development")
    if (not isinstance(development, dict) or development.get("deployment_completed") is not True
            or any(development.get(key) != value for key, value in DEVELOPMENT_DEPLOYMENT.items())):
        raise ValueError("Promotion record does not prove a completed deployment to the expected development services.")

    for service in ("backend", "frontend"):
        image = f"ghcr.io/{REPOSITORY}-{service}"
        entry = record.get(service)
        if (not isinstance(entry, dict) or entry.get("image") != image
                or not isinstance(entry.get("digest"), str) or not DIGEST.fullmatch(entry["digest"])):
            raise ValueError(f"Promotion record contains an invalid {service} image identity.")
        try:
            resolved = oras("resolve", f"{image}@{entry['digest']}")
        except subprocess.CalledProcessError:
            raise ValueError(f"Cannot resolve the validated {service} image by digest in GHCR.") from None
        if resolved != entry["digest"]:
            raise ValueError(f"GHCR returned a different digest for the validated {service} image.")
    if oras("resolve", tag) != digest:
        raise ValueError("The promotion record tag moved during preflight. Investigate before retrying.")
    return digest


def preflight(expected=None, *, prepare=False):
    main, develop = remote_tips()
    git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", REMOTE, *BRANCHES)
    commit(main)
    commit(develop)
    ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", main, develop], check=False)
    if ancestry.returncode == 1:
        raise ValueError(
            "Current main is missing from develop. Complete the protected main-to-develop synchronization "
            "before preparing a production release. See docs/BUILD_DEPLOY.md."
        )
    ancestry.check_returncode()
    if expected is not None and expected != develop:
        raise ValueError(f"Candidate must equal current develop ({develop}). Review the new tip and retry.")
    if tree(main) == tree(develop):
        raise ValueError("Main and develop have identical trees. There is no production change to prepare.")

    if documentation_delta(main, develop):
        if prepare:
            raise ValueError("The cumulative change is documentation-only. Run preflight without --prepare. No images are needed.")
        result = f"Documentation-only candidate {develop}. No production artifact pin is needed."
    elif prepare:
        result = develop
    else:
        digest = verify_record(develop)
        result = f"<!-- commerce-production-pin:v1 -->\nsource_sha: {develop}\nrecord_digest: {digest}"

    if remote_tips() != (main, develop):
        raise ValueError("Main or develop moved during preflight. Review the current tips and retry.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_sha", nargs="?", help="Expected full SHA of current develop")
    parser.add_argument("--prepare", action="store_true",
                        help="Check branches before explicit development preparation and print the SHA for CI")
    args = parser.parse_args()
    try:
        print(preflight(args.source_sha, prepare=args.prepare))
    except FileNotFoundError as error:
        parser.exit(1, f"Preflight failed. Put {error.filename} on PATH.\n")
    except subprocess.CalledProcessError:
        parser.exit(1, "Preflight failed while reading GitHub or GHCR. Check access and retry.\n")
    except ValueError as error:
        parser.exit(1, f"Preflight failed. {error}\n")


if __name__ == "__main__":
    main()
