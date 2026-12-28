import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from changes import freshness, git, tree
from promotion_preflight import (
    RECORD_IMAGE,
    REPOSITORY,
    preflight,
    verify_record,
)
from test_ci import GitFixture, ROOT

RECORD_DIGEST = "sha256:" + "1" * 64


class PromotionPreflight(GitFixture):
    def setUp(self):
        super().setUp()
        remote = self.enterContext(TemporaryDirectory())
        git("init", "--bare", "-q", remote)
        git("remote", "add", "origin", remote)
        git("branch", "main")
        git("push", "-q", "origin", "main", "develop")
        self.enterContext(patch("promotion_preflight.REMOTE", remote))

    def push_app(self):
        self.write("backend/app.py", "updated application")
        head = self.commit()
        git("push", "-q", "origin", "develop")
        return head

    def test_divergent_remote_blocks_before_registry_even_with_stale_local_refs(self):
        git("switch", "-q", "main")
        self.write("docs/production.md")
        self.commit()
        git("push", "-q", "origin", "main")
        git("update-ref", "refs/remotes/origin/main", self.base)
        with patch("promotion_preflight.oras") as registry:
            with self.assertRaisesRegex(ValueError, "protected main-to-develop synchronization"):
                preflight()
            registry.assert_not_called()
        self.assertEqual(git("rev-parse", "origin/main").decode().strip(), self.base)

    def test_docs_and_identical_trees_skip_registry(self):
        self.write("docs/guide.md", "# Updated")
        reviewed = self.commit()
        git("push", "-q", "origin", "develop")
        with patch("promotion_preflight.oras") as registry:
            self.assertIn("Documentation-only", preflight())
            with self.assertRaisesRegex(ValueError, "No images are needed"):
                preflight(prepare=True)

            git("switch", "-q", "main")
            git("merge", "--no-ff", "-qm", "production", reviewed)
            git("push", "-q", "origin", "main")
            git("switch", "-q", "develop")
            git("merge", "--no-ff", "-qm", "ancestry", "main")
            git("push", "-q", "origin", "develop")
            git("fetch", "-q", "origin", "develop")
            fetch_head = git("rev-parse", "FETCH_HEAD")
            with self.assertRaisesRegex(ValueError, "identical trees"):
                preflight()
            self.assertEqual(git("rev-parse", "FETCH_HEAD"), fetch_head)
            registry.assert_not_called()

    def test_exact_candidate_prepare_and_branch_movement(self):
        head = self.push_app()
        with patch("promotion_preflight.verify_record") as verify:
            self.assertEqual(preflight(head, prepare=True), head)
            with self.assertRaisesRegex(ValueError, "must equal current develop"):
                preflight(self.base)
            verify.assert_not_called()

            verify.return_value = RECORD_DIGEST
            self.assertEqual(preflight(head), f"<!-- commerce-production-pin:v1 -->\n"
                                             f"source_sha: {head}\nrecord_digest: {RECORD_DIGEST}")

            def concurrent_push(_source):
                self.write("backend/app.py", "next update")
                self.commit()
                git("push", "-q", "origin", "develop")
                return RECORD_DIGEST

            verify.side_effect = concurrent_push
            with self.assertRaisesRegex(ValueError, "moved during preflight"):
                preflight(head)

    def test_ancestry_tip_with_unreleased_changes_requires_exact_development_evidence(self):
        reviewed = self.push_app()
        git("switch", "-q", "main")
        git("merge", "--no-ff", "-qm", "production", reviewed)
        git("push", "-q", "origin", "main")
        git("switch", "-q", "develop")
        self.write("backend/app.py", "concurrent development")
        before = self.commit()
        git("merge", "--no-ff", "-qm", "sync candidate", "main")
        head = git("rev-parse", "HEAD").decode().strip()
        self.assertEqual(tree(before), tree(head))
        git("reset", "--hard", before)
        git("merge", "--no-ff", "-qm", "sync PR", head)
        resolved = git("rev-parse", "HEAD").decode().strip()
        git("push", "-q", "origin", "develop")

        with patch("promotion_preflight.oras", side_effect=subprocess.CalledProcessError(1, ["oras"])) as registry:
            with self.assertRaisesRegex(ValueError, "Ancestry-only CI does not publish"):
                preflight()
            registry.assert_called_once_with("resolve", f"{RECORD_IMAGE}:{resolved}")
        self.assertEqual(preflight(prepare=True), resolved)

        # A queued, previously validated deployment at the same tree remains
        # eligible. The newer-artifact check still reads develop from FETCH_HEAD.
        freshness(before, False)
        self.assertEqual(git("rev-parse", "FETCH_HEAD").decode().strip(), resolved)
        with self.assertRaisesRegex(ValueError, "stale"):
            freshness(before, True)

    def test_record_requires_exact_complete_development_deployment_and_both_images(self):
        source = self.push_app()
        directory = self.enterContext(TemporaryDirectory())
        subprocess.run(
            ["bash", "-c", 'source scripts/ci/deploy-development.sh; write_record "$1" "$2"',
             "write_record", "sha256:" + "2" * 64, "sha256:" + "3" * 64],
            cwd=ROOT, check=True, env={
                **os.environ, "GITHUB_SHA": source, "record_dir": directory,
                "BACKEND_IMAGE": f"ghcr.io/{REPOSITORY}-backend",
                "FRONTEND_IMAGE": f"ghcr.io/{REPOSITORY}-frontend",
            },
        )
        record = json.loads(Path(directory, "promotion.json").read_text(encoding="utf-8"))
        available = {f"{record[name]['image']}@{record[name]['digest']}": record[name]["digest"]
                     for name in ("backend", "frontend")}
        tag = f"{RECORD_IMAGE}:{source}"
        available[tag] = RECORD_DIGEST

        def registry(operation, ref, *args):
            if operation == "pull":
                self.assertEqual(ref, f"{RECORD_IMAGE}@{RECORD_DIGEST}")
                Path(args[1], "promotion.json").write_text(json.dumps(record), encoding="utf-8")
                return ""
            if ref not in available:
                raise subprocess.CalledProcessError(1, ["oras", operation, ref])
            return available[ref]

        with patch("promotion_preflight.oras", side_effect=registry):
            self.assertEqual(verify_record(source), RECORD_DIGEST)
            record["development"]["deployment_completed"] = False
            with self.assertRaisesRegex(ValueError, "completed deployment"):
                verify_record(source)
            record["development"]["deployment_completed"] = True
            record["source_sha"] = self.base
            with self.assertRaisesRegex(ValueError, "exact develop candidate"):
                verify_record(source)
            record["source_sha"] = source
            available.pop(f"{record['frontend']['image']}@{record['frontend']['digest']}")
            with self.assertRaisesRegex(ValueError, "validated frontend image"):
                verify_record(source)

            available[f"{record['frontend']['image']}@{record['frontend']['digest']}"] = record["frontend"]["digest"]
            registry_calls = []

            def move_tag(operation, ref, *args):
                if operation == "resolve" and ref == tag:
                    registry_calls.append(ref)
                    if len(registry_calls) == 2:
                        return "sha256:" + "4" * 64
                return registry(operation, ref, *args)

            with patch("promotion_preflight.oras", side_effect=move_tag):
                with self.assertRaisesRegex(ValueError, "tag moved"):
                    verify_record(source)
