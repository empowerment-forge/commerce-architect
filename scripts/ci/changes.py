"""Classify the exact Git trees used by the CI workflow."""

import json
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys
from urllib.parse import quote

SHA = re.compile(r"[0-9a-f]{40}")
SYNC_BRANCH = re.compile(r"release-sync/([0-9a-f]{40})/([0-9a-f]{40})")
ASSETS = {".md", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif",
          ".svg", ".pdf", ".drawio", ".mmd", ".mermaid"}
PROTECTED = {".github", "scripts"}


def git(*args):
    return subprocess.check_output(["git", *args])


def doc_path(path):
    parts = PurePosixPath(path).parts
    if not parts or parts[0] in PROTECTED:
        return False
    if parts[0] == "docs" and len(parts) > 1:
        return parts[-1] == ".gitkeep" or PurePosixPath(path).suffix.lower() in ASSETS
    if len(parts) == 1:
        return PurePosixPath(path).suffix.lower() == ".md"
    # These names are explicitly ignored in both application contexts.
    return parts[-1] in {"README.md", "AGENTS.md"}


def changes(before, after):
    raw = git("diff", "--raw", "-z", "--no-renames", before, after, "--")
    if not raw:
        return []
    fields = raw[:-1].split(b"\0")
    result = []
    for metadata, name in zip(fields[::2], fields[1::2], strict=True):
        old, new, _, _, status = metadata.decode("ascii").removeprefix(":").split()
        result.append((name.decode("utf-8"), old, new, status))
    return result


def eligible(change, before, after):
    path, old, new, status = change
    modes = {"A": ("000000", "100644"), "M": ("100644", "100644"),
             "D": ("100644", "000000")}
    if not doc_path(path) or modes.get(status) != (old, new):
        return False
    for tree, mode in ((before, old), (after, new)):
        if mode == "000000":
            continue
        content = git("show", f"{tree}:{path}")
        if content.startswith(b"#!") or (PurePosixPath(path).name == ".gitkeep" and content):
            return False
    return True


def documentation_delta(before, after):
    entries = changes(before, after)
    return bool(entries) and all(eligible(entry, before, after) for entry in entries)


def commit(sha):
    if not isinstance(sha, str) or not SHA.fullmatch(sha) or sha == "0" * 40:
        raise ValueError("Missing or invalid comparison SHA")
    if git("rev-parse", "--verify", f"{sha}^{{commit}}").decode().strip() != sha:
        raise ValueError("Comparison endpoint is not the expected commit")
    return sha


def ancestor(before, after):
    subprocess.run(["git", "merge-base", "--is-ancestor", before, after], check=True)


def parents(sha):
    return git("show", "-s", "--format=%P", sha).decode().split()


def tree(sha):
    return git("rev-parse", f"{sha}^{{tree}}").decode().strip()


def sync_candidate(base, head, main):
    """Prove this commit adds only production ancestry to develop."""
    if parents(head) != [base, main] or tree(head) != tree(base):
        raise ValueError("Synchronization candidate changes the develop tree or its parents")
    release_parents = parents(main)
    if len(release_parents) != 2 or tree(main) != tree(release_parents[1]):
        raise ValueError("Expected a regular release merge with the reviewed develop tree")
    ancestor(release_parents[0], release_parents[1])
    ancestor(release_parents[1], base)
    ancestor(main, "refs/remotes/origin/main")


def ancestry_only_merge(base, merged):
    merge_parents = parents(merged)
    if len(merge_parents) != 2 or merge_parents[0] != base or tree(merged) != tree(base):
        return False
    head = merge_parents[1]
    head_parents = parents(head)
    if len(head_parents) != 2 or head_parents[0] != base:
        return False
    sync_candidate(base, head, head_parents[1])
    return True


def verify_feature_head(repository, branch, expected):
    if (branch in {"main", "develop"} or not SHA.fullmatch(expected)
            or subprocess.run(["git", "check-ref-format", f"refs/heads/{branch}"]).returncode):
        raise ValueError("Feature publication requires a feature branch and full commit SHA")
    head = subprocess.check_output([
        "gh", "api", f"repos/{repository}/git/ref/heads/{quote(branch, safe='')}",
        "--jq", ".object.sha",
    ], text=True).strip()
    if head != expected:
        raise ValueError("expected_sha must equal the feature branch head")


def classify(event, payload, ref, source, expected, feature_branch, repository=""):
    if event == "workflow_dispatch":
        if feature_branch:
            if ref != "refs/heads/develop":
                raise ValueError("Feature publication must be dispatched from develop")
            verify_feature_head(repository, feature_branch, expected)
            return "full", False, "", "feature", "Pinned feature candidate validation"
        mode = "validate"
        if expected:
            if not SHA.fullmatch(expected) or expected != source:
                raise ValueError("expected_sha must equal the exact dispatched commit SHA")
        if ref == "refs/heads/develop" and expected:
            freshness(source, True)
            mode = "prepare"
        return "full", False, "", mode, "Explicit manual validation"
    if event not in {"pull_request", "push"}:
        raise ValueError(f"Unsupported event {event}")
    mode = "push" if event == "push" else "validate"
    try:
        checked = commit(source)
        if git("rev-parse", "HEAD").decode().strip() != checked:
            raise ValueError("Checkout does not match event SHA")
    except (ValueError, subprocess.CalledProcessError) as error:
        raise ValueError("Unable to verify checkout") from error

    pr = (payload.get("pull_request") or {}) if event == "pull_request" else {}
    production = (pr.get("base") or {}).get("ref") == "main"
    merged = production and payload.get("action") == "closed"
    if production:
        head_info = pr.get("head") or {}
        if (not repository or head_info.get("ref") != "develop"
                or (head_info.get("repo") or {}).get("full_name") != repository):
            raise ValueError("Production PRs must originate from this repository's develop branch")
    if merged:
        if ref != "refs/heads/main" or pr.get("merged") is not True or pr.get("merge_commit_sha") != checked:
            raise ValueError("Event does not identify the checked-out production merge")
        release_parents = parents(checked)
        if len(release_parents) != 2 or release_parents[1] != pr["head"].get("sha"):
            raise ValueError("Production merge must have the reviewed develop SHA as its second parent")

    if ((pr.get("base") or {}).get("ref") == "develop" and repository
            and (pr["head"].get("repo") or {}).get("full_name") == repository):
        sync = SYNC_BRANCH.fullmatch(pr["head"].get("ref", ""))
        if sync:
            base = commit(pr["base"]["sha"])
            head = commit(pr["head"]["sha"])
            if sync[2] != base or parents(checked) != [base, head]:
                raise ValueError("Develop advanced before synchronization CI. A new candidate is required.")
            sync_candidate(base, head, sync[1])
            if tree(checked) != tree(base):
                raise ValueError("Synchronization PR changes the develop tree.")
            return "ancestry", False, base, mode, "Verified production ancestry with identical develop tree"

    try:
        if event == "push":
            if ref != "refs/heads/develop" or payload["after"] != checked:
                raise ValueError("Unexpected push ref or after SHA")
            base = commit(payload["before"])
            ancestor(base, checked)
            contributed = None
            if ancestry_only_merge(base, checked):
                return "ancestry", False, base, mode, "Verified production ancestry with identical develop tree"
        else:
            if pr["base"]["ref"] not in {"develop", "main"}:
                raise ValueError("Unexpected pull request base")
            head = commit(pr["head"]["sha"])
            if merged:
                # The first parent is main immediately before this merge.
                # The closed event's base ref may already have advanced.
                base = commit(release_parents[0])
            else:
                base = commit(pr["base"]["sha"])
                if git("show", "-s", "--format=%P", checked).decode().split() != [base, head]:
                    raise ValueError("Synthetic merge parents do not match the event")
            merge_bases = git("merge-base", "--all", base, head).decode().split()
            if len(merge_bases) != 1:
                raise ValueError("Expected a unique PR merge base")
            contributed = (merge_bases[0], head)
            print(f"PR contribution {contributed[0]}..{head}")
        effective = changes(base, checked)
        docs = any(path.lower().endswith(".md") or doc_path(path) or status == "D"
                   or path.startswith("scripts/ci/") or path == ".github/workflows/ci.yml"
                   for path, _, _, status in effective)
        if documentation_delta(base, checked) and (
            contributed is None or documentation_delta(*contributed)
        ):
            return "docs", True, base, mode, "Every affected path and mode is eligible"
        return "full", docs, base, mode, "Application, operational, unknown or empty change"
    except (ValueError, KeyError, UnicodeError, subprocess.CalledProcessError) as error:
        print(f"Comparison uncertain ({type(error).__name__}). Running full validation.")
        return "full", False, "", mode, "Full fallback after comparison failure"


def freshness(source, exact):
    source = commit(source)
    # The candidate stays checked out. Fetch only to inspect the current branch.
    git("fetch", "--no-tags", "origin", "refs/heads/develop")
    current = commit(git("rev-parse", "FETCH_HEAD").decode().strip())
    if source != current:
        ancestor(source, current)
        if exact:
            raise ValueError(f"Candidate {source} is stale. Current develop is {current}.")
        if not documentation_delta(source, current):
            if tree(source) == tree(current):
                # The deployment guard uses FETCH_HEAD to find newer develop artifacts.
                git("fetch", "--no-tags", "--no-write-fetch-head", "origin",
                    "refs/heads/main:refs/remotes/origin/main")
                if ancestry_only_merge(source, current):
                    print(f"Deployment candidate {source}, current develop {current}", flush=True)
                    return
            raise ValueError(f"Candidate {source} is stale. Current develop is {current}.")
    print(f"Deployment candidate {source}, current develop {current}", flush=True)


def main():
    if sys.argv[1:] == ["freshness"]:
        freshness(os.environ["GITHUB_SHA"], os.environ["MODE"] == "prepare")
        return
    with open(os.environ["GITHUB_EVENT_PATH"]) as event_file:
        payload = json.load(event_file)
    event, ref, sha = (os.environ[key] for key in
                       ("GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_SHA"))
    expected = os.getenv("EXPECTED_SHA", "")
    path, docs, base, mode, reason = classify(
        event, payload, ref, sha, expected,
        os.getenv("FEATURE_BRANCH", ""), os.getenv("GITHUB_REPOSITORY", ""))
    print(f"{path} validation | {base or 'no verified base'}..{sha} | {reason}")
    if path == "docs":
        print("Repository HEAD may advance without changing the deployed application.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        image_sha = expected if mode == "feature" else sha
        for key, value in dict(path=path, docs=str(docs).lower(), base=base,
                               mode=mode, image_sha=image_sha).items():
            print(f"{key}={value}", file=output)


if __name__ == "__main__":
    main()
