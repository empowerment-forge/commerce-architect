"""Integrate a successful production merge through a protected develop PR."""

import json
import os
import re
import subprocess
import sys
from urllib.parse import urlencode

from changes import SHA, SYNC_BRANCH, ancestor, commit, documentation_delta, git, parents, sync_candidate, tree

PROMOTION = ".github/workflows/production-promotion.yml"
CI = ".github/workflows/ci.yml"
MERGED_TITLE = re.compile(r"Merged production PR ([1-9][0-9]*) at ([0-9a-f]{40})")
PROMOTION_STEPS = (
    "Resolve and verify exact tested image digests",
    "Deploy exact backend digest to Railway production",
    "Require production backend health",
    "Deploy exact frontend digest to Railway production",
    "Verify production routes and deployed identities",
)


def is_ancestor(before, after):
    try:
        ancestor(before, after)
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        return False
    return True


class Synchronization:
    def __init__(self, repository, app_slug=""):
        self.repository = repository
        self.owner = repository.split("/")[0]
        self.bot = f"{app_slug}[bot]"

    def api(self, endpoint, method="GET", **fields):
        args = ["gh", "api", f"repos/{self.repository}/{endpoint}", "--method", method]
        if method == "GET" and endpoint.startswith("pulls?"):
            args.extend(["--paginate", "--slurp"])
        payload = None
        if fields:
            args.extend(["--input", "-"])
            payload = json.dumps(fields)
        result = subprocess.run(args, input=payload, text=True, stdout=subprocess.PIPE, check=True)
        return json.loads(result.stdout)

    def pull_requests(self, **query):
        pages = self.api(f"pulls?{urlencode(query)}")
        return [pr for page in pages for pr in page]

    def verify_upstream(self, event):
        trigger = event["workflow_run"]
        run_id, attempt = trigger["id"], trigger["run_attempt"]
        if (event["action"] != "completed"
                or any(type(value) is not int or value < 1 for value in (run_id, attempt))):
            raise ValueError("Expected a completed workflow run with a valid attempt.")
        run = self.api(f"actions/runs/{run_id}")
        path = run["path"]
        if path not in {PROMOTION, CI}:
            raise ValueError("Unexpected upstream workflow path.")
        workflow = self.api(f"actions/workflows/{path.rsplit('/', 1)[1]}")
        if (workflow["path"] != path or workflow["id"] != run["workflow_id"]
                or (run["id"], run["run_attempt"]) != (run_id, attempt)
                or run["status"] != "completed" or run["event"] != "pull_request"
                or run["repository"]["full_name"] != self.repository
                or run["head_repository"]["full_name"] != self.repository):
            raise ValueError("Unexpected upstream workflow identity, repository, event or attempt.")

        jobs = self.api(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")["jobs"]
        by_name = {job["name"]: job for job in jobs}
        if len(by_name) != len(jobs):
            raise ValueError("Ambiguous upstream job names.")
        if path == PROMOTION:
            return self.verify_promotion(run, by_name)

        branch = run["head_branch"]
        head = run["head_sha"]
        conclusion = run["conclusion"]
        if not SYNC_BRANCH.fullmatch(branch):
            print("CI does not identify an App synchronization branch.")
            return {}
        if not SHA.fullmatch(head) or conclusion not in {"success", "failure", "cancelled", "timed_out"}:
            raise ValueError("Invalid synchronization CI head or conclusion.")
        if conclusion == "success":
            require_job(by_name, "classify", "success", {"Classify the event": "success"})
            require_job(by_name, "test", "success", {"Require the selected validation results": "success"})
            for job in ("backend-image-validation", "frontend-image-validation",
                        "publish-feature-candidate", "deploy-development"):
                require_job(by_name, job, "skipped")
        print(f"Verified CI run {run_id} attempt {attempt} for {head}: {conclusion}.")
        return dict(branch=branch, head=head, conclusion=conclusion)

    def verify_promotion(self, run, jobs):
        # GitHub reports the PR head SHA even for merged runs. The run name binds
        # the PR and merge SHA, and the closed-only policy step proves the event.
        title = MERGED_TITLE.fullmatch(run["display_title"])
        if run["conclusion"] != "success" or not title:
            print("Upstream run did not report successful merged production promotion.")
            return {}
        number, release = title.groups()
        require_job(jobs, "release-policy", "success", {
            "Classify the release changes": "success", "Confirm merged production PR": "success",
        })
        require_job(jobs, "release-validation", "skipped")
        pr = self.api(f"pulls/{number}")
        base, head = pr["base"], pr["head"]
        if (not pr["merged"] or pr["state"] != "closed" or pr["merge_commit_sha"] != release
                or base["ref"] != "main" or base["repo"]["full_name"] != self.repository
                or head["ref"] != "develop" or head["repo"]["full_name"] != self.repository
                or run["head_branch"] != "develop" or run["head_sha"] != head["sha"]
                or run["created_at"] < pr["merged_at"]):
            raise ValueError("Upstream run does not identify the approved merged production PR.")
        git("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
        ancestor(commit(release), "refs/remotes/origin/main")
        # The PR's base ref may already have advanced. The merge's first
        # parent is the exact production tip before this release.
        release_parents = parents(release)
        if len(release_parents) != 2 or release_parents[1] != head["sha"] or tree(release) != tree(head["sha"]):
            raise ValueError("Production merge parents or reviewed tree do not match the PR.")
        before = release_parents[0]
        ancestor(before, head["sha"])
        docs = documentation_delta(before, release)
        require_job(jobs, "release-policy", "success", {
            "Validate documentation for a docs-only release": "success" if docs else "skipped",
        })
        if docs:
            require_job(jobs, "production-promotion", "skipped")
        else:
            require_job(jobs, "production-promotion", "success",
                        dict.fromkeys(PROMOTION_STEPS, "success"))
        print(f"Verified production PR #{number} at {release} from run {run['id']} "
              f"attempt {run['run_attempt']} ({'docs-only' if docs else 'application'}).")
        return dict(release=release)

    def require_no_production_pr(self):
        open_releases = self.pull_requests(base="main", state="open", head=f"{self.owner}:develop")
        if open_releases:
            numbers = ", ".join(f"#{pr['number']}" for pr in open_releases)
            raise ValueError(f"Develop is pinned by open production PR(s) {numbers}. Resolve them before retrying.")

    def pending_base(self, release):
        git("fetch", "--no-tags", "origin",
            "refs/heads/main:refs/remotes/origin/main",
            "refs/heads/develop:refs/remotes/origin/develop")
        develop = git("rev-parse", "refs/remotes/origin/develop").decode().strip()
        if is_ancestor(commit(release), develop):
            print(f"Develop already contains release {release}.", flush=True)
            return None
        if release != git("rev-parse", "refs/remotes/origin/main").decode().strip():
            raise ValueError("The successful release is no longer the current main tip.")
        release_parents = parents(release)
        if len(release_parents) != 2 or tree(release) != tree(release_parents[1]):
            raise ValueError("Expected a regular production merge with the reviewed develop tree.")
        ancestor(release_parents[0], release_parents[1])
        ancestor(release_parents[1], develop)
        self.require_no_production_pr()
        return develop

    def find_pr(self, branch, head, *, allow_closed=False):
        matches = self.pull_requests(base="develop", head=f"{self.owner}:{branch}", state="all")
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError("Multiple pull requests exist for the synchronization branch.")
        pr = matches[0]
        if (pr["user"]["login"] != self.bot or (pr["head"]["repo"] or {}).get("full_name") != self.repository
                or pr["head"]["ref"] != branch or pr["head"]["sha"] != head):
            raise ValueError("Synchronization pull request does not match the App and expected head.")
        if pr["state"] != "open" and not allow_closed:
            raise ValueError(f"Synchronization pull request #{pr['number']} was closed.")
        return pr

    def prepare(self, release, base):
        branch = f"release-sync/{release}/{base}"
        ref = f"refs/heads/{branch}"
        matching_refs = self.api(f"git/matching-refs/heads/{branch}")
        existing = [item for item in matching_refs if item["ref"] == ref]
        if existing:
            # An interrupted run may already have created the commit or PR.
            head = existing[0]["object"]["sha"]
            git("fetch", "--no-tags", "origin", ref)
            sync_candidate(base, commit(head), release)
        else:
            created = self.api("git/commits", "POST", message=f"Merge production history {release} into develop",
                               tree=tree(base), parents=[base, release])
            head = created["sha"]
            self.api("git/refs", "POST", ref=ref, sha=head)

        pr = self.find_pr(branch, head)
        if pr is None:
            pr = self.api("pulls", "POST", base="develop", head=branch,
                          title=f"Synchronize production ancestry for {release[:12]}",
                          body=f"Integrates production merge `{release}` into develop snapshot `{base}` "
                               "with the exact same tree. Integrate using a regular merge commit.")
        print(f"Synchronization pending required CI and protected merge: {pr['html_url']}", flush=True)

    def finish(self, branch, head, conclusion):
        match = SYNC_BRANCH.fullmatch(branch)
        if not match:
            raise ValueError("Invalid synchronization branch.")
        release, base = match.groups()
        current = self.pending_base(release)
        if current is None:
            return
        pr = self.find_pr(branch, head, allow_closed=current != base)
        if pr is None:
            raise ValueError("Missing synchronization pull request.")
        git("fetch", "--no-tags", "origin", f"refs/heads/{branch}")
        if git("rev-parse", "FETCH_HEAD").decode().strip() != commit(head):
            raise ValueError("Synchronization PR head moved after validation.")
        sync_candidate(base, head, release)
        endpoint = f"pulls/{pr['number']}"
        if current == base:
            if conclusion != "success":
                raise ValueError(f"Synchronization CI finished with {conclusion}. Resolve CI and retry.")
            self.require_no_production_pr()
            try:
                merged = self.api(f"{endpoint}/merge", "PUT", sha=head, merge_method="merge")
            except subprocess.CalledProcessError:
                # GitHub enforces the strict up-to-date check atomically at merge.
                # Resnapshot only if develop advanced. Keep other failures visible.
                current = self.pending_base(release)
                if current is None:
                    return
                if current == base:
                    raise
            else:
                if not merged["merged"]:
                    raise ValueError(f"GitHub rejected synchronization PR #{pr['number']}.")
                if self.pending_base(release) is not None:
                    raise ValueError("GitHub reported a merge without integrating production ancestry.")
                merge = commit(merged["sha"])
                if parents(merge) != [base, head] or tree(merge) != tree(base):
                    raise ValueError("The synchronization PR merge did not preserve its expected parents and tree.")
                ancestor(merge, "refs/remotes/origin/develop")
                print(f"Synchronization complete: PR #{pr['number']} merged as {merge}; "
                      f"develop contains production merge {release} with its pre-sync tree preserved.")
                return

        self.prepare(release, current)
        if pr["state"] == "open":
            self.api(endpoint, "PATCH", state="closed")
            print(f"Closed stale synchronization PR #{pr['number']} after develop advanced.", flush=True)


def require_job(jobs, name, conclusion, steps=None):
    job = jobs.get(name, {})
    actual = {step["name"]: step["conclusion"] for step in job.get("steps", [])}
    if (job.get("conclusion") != conclusion
            or any(actual.get(step) != result for step, result in (steps or {}).items())):
        raise ValueError(f"Upstream job {name} did not prove its expected outcome ({conclusion}).")


def main():
    if sys.argv[1:] == ["verify"]:
        with open(os.environ["GITHUB_EVENT_PATH"]) as event_file:
            event = json.load(event_file)
        outputs = Synchronization(os.environ["GITHUB_REPOSITORY"]).verify_upstream(event)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for name, value in outputs.items():
                print(f"{name}={value}", file=output)
        return

    sync = Synchronization(os.environ["GITHUB_REPOSITORY"], os.environ["SYNC_APP_SLUG"])
    release = os.environ["RELEASE_SHA"]
    if release:
        base = sync.pending_base(release)
        if base is not None:
            sync.prepare(release, base)
    else:
        sync.finish(os.environ["CI_BRANCH"], os.environ["CI_HEAD_SHA"], os.environ["CI_CONCLUSION"])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as error:
        # subprocess errors may contain GitHub request arguments. Only GitHub's
        # own diagnostics and explicit policy failures are needed in the log.
        message = str(error) if isinstance(error, ValueError) else "Git or GitHub rejected synchronization. See the command output."
        print(message, file=sys.stderr)
        sys.exit(1)
