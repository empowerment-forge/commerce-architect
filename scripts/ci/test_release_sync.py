import os
import subprocess
from unittest.mock import patch

from changes import classify, git, tree
from release_sync import Synchronization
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
        with (patch("release_sync.git", side_effect=self.mock_fetch),
              patch.object(self.sync, "pending_base", side_effect=[self.develop, None]),
              patch.object(self.sync, "api", side_effect=[[[self.pr]], [[]], {"merged": True}]) as api):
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

            api.side_effect = [[[self.pr]], [[]], subprocess.CalledProcessError(1, ["gh", "api"])]
            with self.assertRaises(subprocess.CalledProcessError):
                self.sync.finish(self.branch, self.head, "success")
