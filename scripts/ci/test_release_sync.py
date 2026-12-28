from copy import deepcopy
import os
import subprocess
from unittest.mock import patch

from changes import classify, git, tree
from release_sync import CI, PROMOTION, PROMOTION_STEPS, Synchronization
from test_ci import GitFixture, ROOT


class ReleaseSynchronization(GitFixture):
    REPOSITORY = "owner/commerce-architect"

    def setUp(self):
        super().setUp()
        git("branch", "main")
        self.write("backend/app.py", "reviewed release")
        reviewed = self.commit()
        git("switch", "-q", "main")
        git("merge", "--no-ff", "-qm", "production release", reviewed)
        self.release = git("rev-parse", "HEAD").decode().strip()
        git("switch", "-q", "develop")
        self.write("backend/app.py", "concurrent development edit")
        self.develop = self.commit()
        git("update-ref", "refs/remotes/origin/main", self.release)
        git("update-ref", "refs/remotes/origin/develop", self.develop)
        self.branch = f"release-sync/{self.release}/{self.develop}"
        self.head = self.merge_commit(self.develop, self.release)
        self.sync = Synchronization(self.REPOSITORY, "sync-app")
        self.pr = {
            "number": 10, "state": "open", "html_url": "https://example.test/pull/10",
            "user": {"login": "sync-app[bot]"},
            "head": {"sha": self.head, "ref": self.branch, "repo": {"full_name": self.REPOSITORY}},
        }

    def merge_commit(self, first, second, *, content=None):
        return git("commit-tree", content or tree(first), "-p", first, "-p", second,
                   "-m", "merge ancestry").decode().strip()

    def mock_fetch(self, *args):
        if args[0] == "fetch":
            return b""
        if args == ("rev-parse", "FETCH_HEAD"):
            return self.head.encode()
        return git(*args)

    def test_check_and_develop_push_skip_build_only_for_verified_ancestry(self):
        merged = self.merge_commit(self.develop, self.head)
        git("switch", "--detach", "-q", merged)
        payload = {"pull_request": {"base": {"ref": "develop", "sha": self.develop}, "head": self.pr["head"]}}
        pr_args = ("pull_request", payload, "refs/pull/10/merge", merged, "", "", self.REPOSITORY)
        self.assertEqual(classify(*pr_args)[0], "ancestry")

        push = {"before": self.develop, "after": merged}
        self.assertEqual(classify("push", push, "refs/heads/develop", merged, "", "", self.REPOSITORY)[0],
                         "ancestry")
        payload["pull_request"]["base"]["sha"] = self.base
        with self.assertRaisesRegex(ValueError, "Develop advanced"):
            classify(*pr_args)

        wrong_tree_head = self.merge_commit(self.develop, self.release, content=tree(self.release))
        wrong_merge = self.merge_commit(self.develop, wrong_tree_head, content=tree(wrong_tree_head))
        git("switch", "--detach", "-q", wrong_merge)
        payload["pull_request"]["base"]["sha"] = self.develop
        payload["pull_request"]["head"]["sha"] = wrong_tree_head
        with self.assertRaisesRegex(ValueError, "changes the develop tree"):
            classify("pull_request", payload, "refs/pull/10/merge", wrong_merge, "", "", self.REPOSITORY)
        push["after"] = wrong_merge
        self.assertEqual(classify("push", push, "refs/heads/develop", wrong_merge, "", "", self.REPOSITORY)[0],
                         "full")

    def test_open_production_pr_blocks_and_already_integrated_is_a_noop(self):
        with patch("release_sync.git", side_effect=self.mock_fetch), patch.object(self.sync, "api") as api:
            api.return_value = [[{"number": 185}]]
            with self.assertRaisesRegex(ValueError, "open production PR.*185"):
                self.sync.pending_base(self.release)
            self.assertTrue(api.call_args.args[0].startswith("pulls?base=main&state=open"))
            git("update-ref", "refs/remotes/origin/develop", self.head)
            api.reset_mock()
            self.assertIsNone(self.sync.pending_base(self.release))
            api.assert_not_called()

    def test_older_development_deployment_cannot_supersede_prepared_sync_tip(self):
        prepared = self.merge_commit(self.develop, self.head)
        git("switch", "--detach", "-q", self.develop)
        git("branch", "-f", "develop", prepared)
        git("remote", "add", "origin", ".")
        for script in ("changes.py", "deploy-development.sh", "images.sh"):
            path = f"scripts/ci/{script}"
            self.write(path, (ROOT / path).read_text(encoding="utf-8"))

        # Exercise real freshness and Git range checks. The registry has the
        # prepared tip's tags. Reaching image selection would bypass the guard.
        run = subprocess.run(
            ["bash", "-c", '''
                source scripts/ci/deploy-development.sh
                oras() {
                    [[ $1 == repo && $2 == tags ]] || return 98
                    printf '%s\\n' "$PREPARED_SHA"
                }
                check_image() { echo 'unexpected image selection' >&2; return 99; }
                main
            '''],
            env={**os.environ, "GITHUB_SHA": self.develop, "MODE": "push",
                 "PREPARED_SHA": prepared, "BACKEND_IMAGE": "backend", "FRONTEND_IMAGE": "frontend"},
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn(f"Deployment candidate {self.develop}, current develop {prepared}", run.stdout)
        self.assertIn("A newer source commit has published development artifacts.", run.stderr)
        self.assertNotIn("unexpected image selection", run.stderr)
        self.assertEqual(git("rev-parse", "FETCH_HEAD").decode().strip(), prepared)

    def test_prepare_uses_current_develop_tree_and_reuses_existing_pr(self):
        ref = f"refs/heads/{self.branch}"
        with patch("release_sync.git", side_effect=self.mock_fetch), patch.object(self.sync, "api") as api:
            api.side_effect = [[], {"sha": self.head}, {}, [[]], self.pr]
            self.sync.prepare(self.release, self.develop)
            self.assertEqual(api.call_args_list[1].kwargs["tree"], tree(self.develop))
            self.assertEqual(api.call_args_list[1].kwargs["parents"], [self.develop, self.release])
            self.assertEqual(api.call_args_list[2].kwargs, {"ref": ref, "sha": self.head})
            self.assertEqual(api.call_args_list[4].kwargs["base"], "develop")
            api.reset_mock()
            api.side_effect = [[{"ref": ref, "object": {"sha": self.head}}], [[self.pr]]]
            self.sync.prepare(self.release, self.develop)
            self.assertEqual(api.call_count, 2)

    def test_finish_only_requests_a_regular_merge_of_the_tested_head(self):
        merged = self.merge_commit(self.develop, self.head)
        git("update-ref", "refs/remotes/origin/develop", merged)
        with (patch("release_sync.git", side_effect=self.mock_fetch),
              patch.object(self.sync, "pending_base", side_effect=[self.develop, None]),
              patch.object(self.sync, "api", side_effect=[[[self.pr]], [[]],
                                                         {"merged": True, "sha": merged}]) as api):
            self.sync.finish(self.branch, self.head, "success")
            api.assert_called_with("pulls/10/merge", "PUT", sha=self.head, merge_method="merge")

    def test_develop_advancing_during_protected_merge_replaces_stale_candidate(self):
        self.write("backend/app.py", "newer concurrent change")
        newer = self.commit()
        error = subprocess.CalledProcessError(1, ["gh", "api"])
        with (patch("release_sync.git", side_effect=self.mock_fetch),
              patch.object(self.sync, "pending_base", side_effect=[self.develop, newer]),
              patch.object(self.sync, "api", side_effect=[[[self.pr]], [[]], error, {}]) as api,
              patch.object(self.sync, "prepare") as prepare):
            self.sync.finish(self.branch, self.head, "success")
            prepare.assert_called_once_with(self.release, newer)
            api.assert_called_with("pulls/10", "PATCH", state="closed")

    def test_failed_ci_changed_head_and_protection_failure_fail_closed(self):
        with (patch("release_sync.git", side_effect=self.mock_fetch),
              patch.object(self.sync, "pending_base", return_value=self.develop),
              patch.object(self.sync, "api") as api):
            api.side_effect = [[[self.pr]]]
            with self.assertRaisesRegex(ValueError, "CI finished with failure"):
                self.sync.finish(self.branch, self.head, "failure")

            api.side_effect = [[[self.pr]]]
            with self.assertRaisesRegex(ValueError, "expected head"):
                self.sync.finish(self.branch, "a" * 40, "success")

            api.side_effect = [[[dict(self.pr, user={"login": "other-author"})]]]
            with self.assertRaisesRegex(ValueError, "does not match the App"):
                self.sync.finish(self.branch, self.head, "success")

            api.side_effect = [[[self.pr]], [[]], subprocess.CalledProcessError(1, ["gh", "api"])]
            with self.assertRaises(subprocess.CalledProcessError):
                self.sync.finish(self.branch, self.head, "success")

    def upstream_fixture(self, docs=False):
        previous, reviewed = git("rev-list", "--parents", "-1", self.release).decode().split()[1:]
        if docs:
            merged = self.release
            git("switch", "--detach", "-q", previous)
            self.write("docs/release.md", "# Release notes")
            reviewed = self.commit()
            self.release = self.merge_commit(previous, reviewed, content=tree(reviewed))
            git("update-ref", "refs/remotes/origin/main", self.release, merged)
        repo = {"full_name": self.REPOSITORY}
        run = {
            "id": 63, "run_attempt": 1, "status": "completed", "conclusion": "success",
            "event": "pull_request", "path": PROMOTION, "workflow_id": 7,
            "repository": repo, "head_repository": repo, "head_branch": "develop",
            "head_sha": reviewed, "display_title": f"Merged production PR 187 at {self.release}",
            "created_at": "2026-12-28T22:40:41Z",
        }
        pr = {
            "merged": True, "state": "closed", "merge_commit_sha": self.release,
            "merged_at": "2026-12-28T22:40:38Z",
            "base": {"ref": "main", "repo": repo, "sha": previous},
            "head": {"ref": "develop", "repo": repo, "sha": reviewed},
        }
        jobs = [
            self.job("release-policy", "success", {
                "Classify the release changes": "success",
                "Confirm merged production PR": "success",
                "Validate documentation for a docs-only release": "success" if docs else "skipped",
            }),
            self.job("release-validation", "skipped"),
            self.job("production-promotion", "skipped" if docs else "success",
                     {} if docs else dict.fromkeys(PROMOTION_STEPS, "success")),
        ]
        return run, pr, jobs

    @staticmethod
    def job(name, conclusion, steps=None):
        return dict(name=name, conclusion=conclusion, steps=[
            dict(name=step, conclusion=result) for step, result in (steps or {}).items()
        ])

    def verify(self, run, pr, jobs, *, path=None, attempt=1):
        event = dict(action="completed", workflow_run=dict(id=63, run_attempt=attempt))
        with (patch("release_sync.git", side_effect=self.mock_fetch),
              patch.object(self.sync, "api", side_effect=[
                  run, {"path": path or run["path"], "id": 7}, {"jobs": jobs}, pr,
              ]) as api):
            result = self.sync.verify_upstream(event)
            self.assertTrue(all(call.kwargs == {} and len(call.args) == 1 for call in api.call_args_list))
            return result

    def test_verify_successful_application_promotion(self):
        self.assertEqual(self.verify(*self.upstream_fixture()), {"release": self.release})

    def test_verify_successful_docs_promotion(self):
        run, pr, jobs = self.upstream_fixture(docs=True)
        pr["base"]["sha"] = self.release
        self.assertEqual(self.verify(run, pr, jobs), {"release": self.release})

    def test_validation_and_failed_promotion_never_initiate(self):
        run, pr, jobs = self.upstream_fixture()
        for title in ("Release review", "Closed without merge"):
            self.assertEqual(self.verify(dict(run, display_title=title), pr, jobs), {})
        for conclusion in ("failure", "cancelled"):
            self.assertEqual(self.verify(dict(run, conclusion=conclusion), pr, jobs), {})
        for index, job in enumerate(jobs):
            with self.subTest(job=job["name"]):
                bad_jobs = deepcopy(jobs)
                bad_jobs[index]["conclusion"] = "failure"
                with self.assertRaisesRegex(ValueError, job["name"]):
                    self.verify(run, pr, bad_jobs)
        for job_index, name in ((0, "Confirm merged production PR"),
                                (2, "Verify production routes and deployed identities")):
            bad_jobs = deepcopy(jobs)
            for step in bad_jobs[job_index]["steps"]:
                if step["name"] == name:
                    step["conclusion"] = "skipped"
            with self.assertRaisesRegex(ValueError, "expected outcome"):
                self.verify(run, pr, bad_jobs)
        for invalid_pr in (dict(pr, merged=False), dict(pr, merge_commit_sha=self.head),
                           dict(pr, merged_at="2026-12-28T22:45:00Z"),
                           dict(pr, head=dict(pr["head"], repo={"full_name": "fork/repo"}))):
            with self.assertRaisesRegex(ValueError, "production PR"):
                self.verify(run, invalid_pr, jobs)
        with self.assertRaisesRegex(ValueError, "merge parents"):
            self.verify(dict(run, head_sha=self.develop),
                        dict(pr, head=dict(pr["head"], sha=self.develop)), jobs)

    def test_reject_wrong_workflow_repository_event_and_attempt(self):
        run, pr, jobs = self.upstream_fixture()
        for altered in ({"path": ".github/workflows/unrelated.yml"}, {"workflow_id": 8},
                        {"repository": {"full_name": "fork/repo"}},
                        {"head_repository": {"full_name": "fork/repo"}},
                        {"event": "workflow_dispatch"}, {"event": "push"}, {"run_attempt": 2}):
            with self.subTest(altered=altered), self.assertRaisesRegex(ValueError, "Unexpected upstream"):
                self.verify(dict(run, **altered), pr, jobs)

    def test_verified_ci_requires_test_and_ancestry_job_outcomes(self):
        run, _, _ = self.upstream_fixture()
        run.update(path=CI, head_branch=self.branch, head_sha=self.head)
        jobs = [
            self.job("classify", "success", {"Classify the event": "success"}),
            self.job("test", "success", {"Require the selected validation results": "success"}),
            *(self.job(name, "skipped") for name in ("backend-image-validation",
              "frontend-image-validation", "publish-feature-candidate", "deploy-development")),
        ]
        self.assertEqual(self.verify(run, None, jobs),
                         dict(branch=self.branch, head=self.head, conclusion="success"))
        jobs[1]["conclusion"] = "skipped"
        with self.assertRaisesRegex(ValueError, "job test"):
            self.verify(run, None, jobs)
        self.assertEqual(self.verify(dict(run, head_branch="feature/example"), None, jobs), {})

    def test_stale_unintegrated_release_is_rejected(self):
        git("update-ref", "refs/remotes/origin/main", self.merge_commit(self.release, self.head))
        with patch("release_sync.git", side_effect=self.mock_fetch):
            with self.assertRaisesRegex(ValueError, "no longer the current main tip"):
                self.sync.pending_base(self.release)

    def test_retry_is_a_standalone_workflow_run(self):
        workflow = (ROOT / ".github/workflows/release-synchronization.yml").read_text()
        promotion = (ROOT / ".github/workflows/production-promotion.yml").read_text()
        self.assertIn("workflow_run:", workflow)
        self.assertNotIn("workflow_call:", workflow)
        self.assertNotIn("workflow_dispatch:", workflow)
        self.assertNotIn("release-synchronization.yml", promotion)
        verify, privileged = workflow.split("  synchronize:", 1)
        self.assertNotIn("id-token:", verify)
        self.assertIn("environment: release-sync", privileged)
        self.assertNotIn("RAILWAY", workflow)
