import contextlib
import io
import json
from itertools import takewhile
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from changes import classify, documentation_delta, freshness, git, main
from docs_links import check

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40


class GitFixture(unittest.TestCase):
    def setUp(self):
        previous = Path.cwd()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, previous)
        os.chdir(temp.name)
        git("init", "-q", "-b", "develop")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.test")
        self.write("README.md", "[Guide](docs/guide.md#start)\n")
        self.write("docs/guide.md", "# Start\n")
        self.write("backend/app.py", "original\n")
        self.base = self.commit()

    def write(self, path, content="fixture\n"):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self):
        git("add", "-A")
        git("commit", "-qm", "fixture", "--allow-empty")
        return git("rev-parse", "HEAD").decode().strip()



class Trees(GitFixture):
    def push(self, head, before=None):
        return classify("push", {"before": before or self.base, "after": head},
                        "refs/heads/develop", head, "", False)

    def test_docs_add_modify_delete_move_and_multi_commit(self):
        self.write("docs/diagram.svg", "<svg/>")
        self.write("docs/nested/design.drawio")
        self.write("docs/file.pdf")
        self.write("README.md", "Updated readme")
        self.write("backend/README.md")
        self.write("frontend/src/AGENTS.md")
        self.write("AGENTS.md")
        self.commit()
        Path("docs/guide.md").rename("docs/new.md")
        Path("docs/file.pdf").unlink()
        self.assertEqual(self.push(self.commit())[:2], ("docs", True))

    def test_full_inputs(self):
        for path in ("backend/app.py", "frontend/src/App.tsx", "frontend/package-lock.json",
                     "backend/requirements.txt", "backend/catalog/migrations/001.py",
                     "frontend/Dockerfile", "backend/.dockerignore", ".github/workflows/ci.yml",
                     ".github/README.md", "scripts/README.md", "scripts/ci/changes.py",
                     "docs/unknown.toml", "docs/script.sh", "unknown", "frontend/LICENSE"):
            with self.subTest(path=path):
                git("reset", "--hard", self.base)
                self.write(path)
                self.assertEqual(self.push(self.commit())[0], "full")

    def test_mixed_cross_boundary_and_nonregular(self):
        Path("backend/app.py").rename("docs/example.md")
        self.assertEqual(self.push(self.commit())[:2], ("full", True))
        git("reset", "--hard", self.base)
        Path("docs/guide.md").chmod(0o755)
        self.assertEqual(self.push(self.commit())[0], "full")
        git("reset", "--hard", self.base)
        self.write("docs/disguised.md", "#!/bin/sh\nexit 0\n")
        self.assertEqual(self.push(self.commit())[0], "full")
        git("reset", "--hard", self.base)
        Path("docs/symlink.md").symlink_to("../backend/app.py")
        self.assertEqual(self.push(self.commit())[0], "full")
        git("reset", "--hard", self.base)
        git("update-index", "--add", "--cacheinfo", f"160000,{self.base},docs/submodule.md")
        git("commit", "-qm", "gitlink")
        self.assertFalse(documentation_delta(self.base, git("rev-parse", "HEAD").decode().strip()))

    def test_pr_merge_candidate_and_squash(self):
        git("switch", "-qc", "feature")
        self.write("docs/add.md")
        head = self.commit()
        git("switch", "-q", "develop")
        self.write("backend/new.py")
        current_base = self.commit()
        git("merge", "--no-ff", "-qm", "test merge", "feature")
        merge = git("rev-parse", "HEAD").decode().strip()
        payload = {"pull_request": {"base": {"sha": current_base, "ref": "develop"},
                                    "head": {"sha": head}}}
        result = classify("pull_request", payload, "refs/pull/1/merge", merge, "", False)
        self.assertEqual(result[:3], ("docs", True, current_base))
        self.assertEqual(self.push(merge, current_base)[0], "docs")
        git("reset", "--hard", current_base)
        git("merge", "--squash", "feature")
        self.assertEqual(self.push(self.commit(), current_base)[0], "docs")

    def test_fallback_and_manual_modes(self):
        fresh = self.commit()
        self.assertEqual(self.push(fresh)[0], "full")
        self.assertEqual(self.push(fresh, "0" * 40)[0], "full")
        self.assertEqual(self.push(fresh, SHA)[0], "full")
        ref = "refs/heads/develop"
        self.assertEqual(classify("workflow_dispatch", {}, ref, fresh, "", False)[3], "validate")
        with patch("changes.freshness") as exact:
            self.assertEqual(classify("workflow_dispatch", {}, ref, fresh, fresh, False)[3], "prepare")
            exact.assert_called_once_with(fresh, True)
        with self.assertRaises(ValueError):
            classify("workflow_dispatch", {}, ref, fresh, SHA, False)
        with patch("changes.verify_feature_head") as verify:
            feature = classify("workflow_dispatch", {}, ref, fresh, SHA, "feat/example", "owner/repo")
            self.assertEqual(feature[3], "feature")
            verify.assert_called_once_with("owner/repo", "feat/example", SHA)
            with self.assertRaisesRegex(ValueError, "dispatched from develop"):
                classify("workflow_dispatch", {}, "refs/heads/feat/example", fresh, SHA, "feat/example")
        with self.assertRaises(ValueError):
            classify("schedule", {}, ref, fresh, "", False)

    def test_manual_dispatch_emits_candidate_image_sha(self):
        self.write("event.json", "{}")
        for branch, expected, mode, image_sha in (
            ("feat/example", SHA, "feature", SHA),
            ("", self.base, "prepare", self.base),
            ("", "", "validate", self.base),
        ):
            with self.subTest(mode=mode):
                self.write("output", "")
                env = {
                    "GITHUB_EVENT_PATH": "event.json",
                    "GITHUB_EVENT_NAME": "workflow_dispatch",
                    "GITHUB_REF": "refs/heads/develop",
                    "GITHUB_SHA": self.base,
                    "GITHUB_REPOSITORY": "owner/repo",
                    "GITHUB_OUTPUT": "output",
                    "FEATURE_BRANCH": branch,
                    "EXPECTED_SHA": expected,
                }
                with (patch.dict(os.environ, env), patch.object(sys, "argv", ["changes.py"]),
                      patch("changes.verify_feature_head") as verify,
                      patch("changes.freshness") as check_freshness):
                    main()
                if branch:
                    verify.assert_called_once_with("owner/repo", branch, expected)
                if mode == "prepare":
                    check_freshness.assert_called_once_with(self.base, True)
                outputs = dict(line.split("=", 1) for line in Path("output").read_text().splitlines())
                self.assertEqual(outputs, {
                    "path": "full", "docs": "false", "base": "", "mode": mode,
                    "image_sha": image_sha,
                })

    def test_feature_publication_requires_exact_feature_head(self):
        from changes import verify_feature_head

        original = subprocess.check_output

        def check_output(argv, **kwargs):
            if argv[0] == "gh":
                self.assertEqual(argv[2], "repos/owner/repo/git/ref/heads/feat%2Fexample")
                return SHA + "\n"
            return original(argv, **kwargs)

        with patch("changes.subprocess.check_output", side_effect=check_output):
            verify_feature_head("owner/repo", "feat/example", SHA)
            for branch, pin in [("develop", SHA), ("main", SHA), ("feat/example", SHA[:8]),
                                ("feat/example", "b" * 40), ("bad..ref", SHA)]:
                with self.subTest(branch=branch, pin=pin), self.assertRaises(ValueError):
                    verify_feature_head("owner/repo", branch, pin)

    def test_deployment_freshness(self):
        git("remote", "add", "origin", ".")
        self.write("docs/guide.md", "# Changed")
        following_docs = self.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            freshness(self.base, False)
        with self.assertRaises(ValueError):
            freshness(self.base, True)
        self.write("backend/app.py", "material change")
        self.commit()
        with self.assertRaises(ValueError):
            freshness(following_docs, False)

    def test_inbound_links_deletion_relocation_and_anchors(self):
        self.write("docs/ref.md", "[ref][guide]\n\n[guide]: guide.md#start\n")
        self.write("docs/guide.md", "# Start\n# Repeated\n# Repeated\n")
        self.write("docs/asset.svg", "<svg/>")
        self.write("README.md", "![asset](docs/asset.svg)\n"
                   "[A](docs/guide.md#repeated-1)\n"
                   "`[ignored](missing.md)`\n"
                   "[history](https://github.com/org/repo/blob/deadbeef/old.md)\n")
        good = self.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(check(self.base, good))
        Path("docs/guide.md").rename("docs/renamed.md")
        Path("docs/asset.svg").unlink()
        changed = self.commit()
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertTrue(check(good, changed))
        self.assertIn("docs/ref.md:1", log.getvalue())
        self.assertIn("docs/asset.svg", log.getvalue())

    def test_preexisting_link_and_new_occurrence(self):
        self.write("docs/old.md", "[old](/tmp/historical.md)\n")
        old = self.commit()
        Path("docs/old.md").rename("docs/archive.md")
        renamed = self.commit()
        self.assertFalse(check(old, renamed))
        with Path("docs/archive.md").open("a") as file:
            file.write("[new](gone.md)\n")
        self.assertTrue(check(renamed, self.commit()))


class ProductionTrees(GitFixture):
    REPOSITORY = "owner/commerce-architect"

    def setUp(self):
        super().setUp()
        git("branch", "main")

    def release_candidate(self):
        head = git("rev-parse", "develop").decode().strip()
        git("switch", "-q", "main")
        base = git("rev-parse", "HEAD").decode().strip()
        git("merge", "--no-ff", "-qm", "release merge", head)
        merge = git("rev-parse", "HEAD").decode().strip()
        payload = {"action": "synchronize",
                   "pull_request": {"base": {"ref": "main", "sha": base},
                                    "head": {"ref": "develop", "sha": head,
                                             "repo": {"full_name": self.REPOSITORY}}}}
        return payload, merge

    def production_path(self, payload, merge, closed=False):
        if closed:
            payload["action"] = "closed"
            payload["pull_request"].update(merged=True, merge_commit_sha=merge)
            # The merged range comes from the actual first parent.
            payload["pull_request"]["base"]["sha"] = merge
        ref = "refs/heads/main" if closed else "refs/pull/1/merge"
        return classify("pull_request", payload, ref, merge, "", False, self.REPOSITORY)

    def test_production_docs_candidate_and_actual_merge(self):
        Path("docs/guide.md").rename("docs/renamed.md")
        self.write("README.md", "[Guide](docs/renamed.md#start)")
        self.commit()
        payload, merge = self.release_candidate()
        result = self.production_path(payload, merge)
        self.assertEqual(result[:3], ("docs", True, self.base))
        self.assertFalse(check(result[2], merge))
        self.assertEqual(self.production_path(payload, merge, closed=True)[:3],
                         ("docs", True, self.base))

    def test_production_docs_deletion_breaks_unchanged_reference(self):
        Path("docs/guide.md").unlink()
        self.commit()
        payload, merge = self.release_candidate()
        path, docs, base, *_ = self.production_path(payload, merge)
        self.assertEqual((path, docs), ("docs", True))
        self.assertTrue(check(base, merge))

    def test_production_application_mixed_operational_and_docs_tip(self):
        for paths in [("backend/app.py",), ("backend/app.py", "docs/guide.md"),
                      (".github/workflows/ci.yml",), ("backend/app.py", "separate-docs-tip")]:
            with self.subTest(paths=paths):
                git("switch", "-q", "develop")
                git("reset", "--hard", self.base)
                git("branch", "-f", "main", self.base)
                for path in paths:
                    if path == "separate-docs-tip":
                        self.commit()
                        self.write("docs/new.md")
                    else:
                        self.write(path, "changed")
                self.commit()
                payload, merge = self.release_candidate()
                self.assertEqual(self.production_path(payload, merge)[0], "full")
                self.assertEqual(self.production_path(payload, merge, closed=True)[0], "full")

    def test_production_requires_both_contribution_and_effective_tree(self):
        for contributed_app in (False, True):
            with self.subTest(contributed_app=contributed_app):
                git("switch", "-q", "develop")
                git("reset", "--hard", self.base)
                git("branch", "-f", "main", self.base)
                self.write("docs/new.md")
                if contributed_app:
                    self.write("backend/app.py", "changed")
                self.commit()
                payload, _ = self.release_candidate()
                # Simulate a merged tree whose application contents disagree
                # with the contribution's application classification.
                self.write("backend/app.py", "original\n" if contributed_app else "changed")
                git("add", "backend/app.py")
                git("commit", "--amend", "--no-edit", "-q")
                merge = git("rev-parse", "HEAD").decode().strip()
                self.assertEqual(self.production_path(payload, merge)[0], "full")
                self.assertEqual(self.production_path(payload, merge, closed=True)[0], "full")

    def test_production_unavailable_ambiguous_and_invalid_comparison(self):
        self.write("docs/new.md")
        self.commit()
        payload, merge = self.release_candidate()
        from changes import git as real_git

        def ambiguous_git(*args):
            if args[:2] == ("merge-base", "--all"):
                return f"{self.base}\n{SHA}\n".encode()
            return real_git(*args)

        with patch("changes.git", side_effect=ambiguous_git):
            self.assertEqual(self.production_path(payload, merge)[0], "full")
        payload["pull_request"]["base"]["sha"] = SHA
        self.assertEqual(self.production_path(payload, merge)[0], "full")
        del payload["pull_request"]["base"]["sha"]
        self.assertEqual(self.production_path(payload, merge)[0], "full")
        payload["pull_request"]["base"]["sha"] = merge
        self.assertEqual(self.production_path(payload, merge)[0], "full")
        with self.assertRaises(ValueError):
            self.production_path(payload, self.base)

    def test_production_source_authorization_and_moved_head(self):
        self.write("docs/new.md")
        head = self.commit()
        payload, merge = self.release_candidate()
        head_info = payload["pull_request"]["head"]
        head_info["ref"] = "feature"
        with self.assertRaises(ValueError):
            self.production_path(payload, merge)
        head_info["ref"] = "develop"
        head_info["repo"]["full_name"] = "fork/commerce-architect"
        with self.assertRaises(ValueError):
            self.production_path(payload, merge)
        head_info["repo"]["full_name"] = self.REPOSITORY
        self.assertEqual(self.production_path(payload, merge)[0], "docs")
        head_info["sha"] = self.base
        self.assertEqual(self.production_path(payload, merge)[0], "full")
        with self.assertRaises(ValueError):
            self.production_path(payload, merge, closed=True)
        head_info["sha"] = head
        self.assertEqual(self.production_path(payload, merge, closed=True)[0], "docs")


class Workflow(unittest.TestCase):
    def run_bash(self, script, env=None):
        return subprocess.run(["bash", "-c", textwrap.dedent(script)], cwd=ROOT,
                              env={**os.environ, **(env or {})}, capture_output=True, text=True)

    def test_required_gate(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        gate = workflow.split("      - name: Require the selected validation results", 1)[1]
        gate = gate.split("        run: |\n", 1)[1].split("\n\n", 1)[0]
        keys = ("CLASSIFIER", "VALIDATION_PATH", "DOCS_SELECTED", "DOCS_RESULT",
                "FRONTEND_RESULT", "BACKEND_RESULT")
        for values, expected in [
            ("success docs true success skipped skipped", 0),
            ("success docs true failure skipped skipped", 1),
            ("success docs true cancelled skipped skipped", 1),
            ("success docs true success success skipped", 1),
            ("success ancestry false skipped skipped skipped", 0),
            ("failure ancestry false skipped skipped skipped", 1),
            ("success full true success success success", 0),
            ("success full true failure success success", 1),
            ("success full false skipped success success", 0),
            ("success full false skipped skipped success", 1),
            ("success full false skipped cancelled success", 1),
            ("success full false skipped failure success", 1),
            ("failure full false skipped success success", 1),
            ("success full false missing success success", 1),
        ]:
            with self.subTest(values=values):
                result = self.run_bash(gate, dict(zip(keys, values.split(), strict=True)))
                self.assertEqual(result.returncode, expected, result.stderr)
        deploy = workflow.split("  deploy-development:\n", 1)[1].split("\n  publish-feature")[0]
        self.assertIn("needs.classify.outputs.path == 'full'", deploy)
        self.assertIn("needs.classify.outputs.mode == 'prepare'", deploy)
        self.assertIn("group: commerce-architect-development", deploy)
        self.assertIn("cancel-in-progress: false", deploy)
        self.assertNotIn("RAILWAY_TOKEN", workflow.split("  deploy-development:\n")[0])

    def test_production_gate_and_exact_sha_pin(self):
        workflow = (ROOT / ".github/workflows/production-promotion.yml").read_text()
        validation, promotion = workflow.split("  production-promotion:\n", 1)
        self.assertIn("needs: release-policy", promotion)
        self.assertIn("needs.release-policy.result == 'success'", promotion)
        self.assertIn("needs.release-policy.outputs.path == 'full'", promotion)
        self.assertIn("github.event.pull_request.merged == true", promotion)

        def run_step(section, name, env, prefix=""):
            step = section.split(f"      - name: {name}\n", 1)[1]
            lines = step.split("        run: |\n", 1)[1].splitlines()
            commands = "\n".join(takewhile(lambda line: not line or line.startswith("          "), lines))
            return self.run_bash(prefix + textwrap.dedent(commands), env)

        for result, path, docs, expected in [
            ("success", "docs", "success", 0),
            ("success", "full", "skipped", 0),
            ("success", "docs", "skipped", 1),
            ("failure", "docs", "failure", 1),
            ("skipped", "", "", 1),
            ("cancelled", "full", "", 1),
            ("success", "", "", 1),
        ]:
            with self.subTest(result=result, path=path, docs=docs):
                run = run_step(validation, "Require a valid release path",
                               {"POLICY_RESULT": result, "RELEASE_PATH": path, "DOCS_RESULT": docs})
                self.assertEqual(run.returncode, expected, run.stderr)

        digest = "sha256:" + "1" * 64
        env = {"PR_BODY": f"<!-- commerce-production-pin:v1 -->\nsource_sha: {SHA}\nrecord_digest: {digest}\n",
               "GITHUB_EVENT_NAME": "pull_request", "GITHUB_OUTPUT": "/dev/null",
               "PROMOTION_RECORD_IMAGE": "records", "TEST_RECORD_DIGEST": digest}
        registry = 'oras() { printf "%s\\n" "$TEST_RECORD_DIGEST"; }\n'
        for section, step, head_var in [
            (validation, "Load the reviewed production artifact pin", "PR_HEAD_SHA"),
            (promotion, "Load the immutable production artifact pin", "MERGED_PR_HEAD_SHA"),
        ]:
            with self.subTest(step=step):
                self.assertEqual(run_step(section, step, {**env, head_var: SHA}, registry).returncode, 0)
                self.assertEqual(run_step(section, step, {**env, head_var: "b" * 40}, registry).returncode, 1)
                self.assertEqual(run_step(section, step, {**env, head_var: SHA, "PR_BODY": ""}, registry).returncode, 1)

    def test_immutable_image_retry_and_conflict(self):
        script = """
            source scripts/ci/images.sh
            image_digest() { printf 'sha256:%064d' 1; }
            docker() {
              case "$1 $2" in
                'pull example@'*) ;;
                'image inspect')
                  if [[ "${!#}" == "example:source" ]]; then echo one; else echo "$REMOTE_ID"; fi ;;
                *) echo unexpected-write >&2; return 9 ;;
              esac
            }
            publish_image example:source example:destination
        """
        same = self.run_bash(script, {"REMOTE_ID": "one"})
        self.assertEqual(same.returncode, 0, same.stderr)
        self.assertTrue(same.stdout.startswith("sha256:"))
        different = self.run_bash(script, {"REMOTE_ID": "two"})
        self.assertNotEqual(different.returncode, 0)
        self.assertIn("Immutable publication conflict", different.stderr)
        self.assertNotIn("unexpected-write", different.stderr)
        unavailable = self.run_bash(script.replace("printf 'sha256:%064d' 1", "return 17"))
        self.assertEqual(unavailable.returncode, 17)

    def test_feature_publisher_uses_trusted_source_and_both_validation_artifacts(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        validation, publish = workflow.split("  publish-feature-candidate:\n", 1)
        validation = validation.split("  deploy-development:\n", 1)[0]
        self.assertIn("github.ref == 'refs/heads/develop'", publish)
        self.assertIn("needs: [classify, test, backend-image-validation, frontend-image-validation]", publish)
        self.assertIn("ref: ${{ github.sha }}", publish)
        self.assertNotIn("packages: write", validation)
        self.assertNotIn("RAILWAY_TOKEN", publish)
        self.assertNotIn("docker run", publish)
        for service in ("backend", "frontend"):
            self.assertIn(f"needs.{service}-image-validation.outputs.artifact-id", publish)
            self.assertIn(f"needs.{service}-image-validation.outputs.image-id", publish)

    def test_feature_publisher_rejects_unvalidated_archive_identity(self):
        script = """
            source scripts/ci/publish-feature-candidate.sh
            docker() {
              if [[ "${!#}" == backend:* ]]; then
                echo "$BACKEND_ID"
              else
                echo "$LOADED_FRONTEND_ID"
              fi
            }
            verify_local_pair
        """
        valid = "sha256:" + "1" * 64
        for loaded, expected in [(valid, 0), ("sha256:" + "2" * 64, 1)]:
            run = self.run_bash(script, {
                "IMAGE_SHA": SHA, "BACKEND_IMAGE": "backend", "FRONTEND_IMAGE": "frontend",
                "BACKEND_ID": valid, "FRONTEND_ID": valid, "LOADED_FRONTEND_ID": loaded,
            })
            self.assertEqual(run.returncode, expected, run.stderr)

    def test_feature_candidate_requires_both_verified_registry_digests(self):
        script = """
            source scripts/ci/publish-feature-candidate.sh
            check_image() {
              case "$SCENARIO:$2" in
                conflict:frontend:*) echo conflict >&2; return 1 ;;
              esac
              if [[ -f "$STATE/${2%%:*}" ]]; then
                if [[ "$SCENARIO:$2" == changed:backend:* ]]; then
                  printf 'sha256:%064d' 2
                else
                  printf 'sha256:%064d' 1
                fi
              fi
            }
            publish_image() {
              [[ "$SCENARIO:$2" != partial:frontend:* ]] || return 1
              touch "$STATE/${2%%:*}"
              printf 'sha256:%064d' 1
            }
            publish_candidate_pair
        """
        for scenario in ("ready", "conflict", "partial", "changed"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as directory:
                summary = Path(directory) / "summary"
                receipt = Path(directory) / "receipt.json"
                config_digest = "sha256:" + "a" * 64
                run = self.run_bash(script, {
                    "SCENARIO": scenario, "STATE": directory, "GITHUB_STEP_SUMMARY": str(summary),
                    "IMAGE_SHA": SHA, "BACKEND_IMAGE": "backend", "FRONTEND_IMAGE": "frontend",
                    "FEATURE_CANDIDATE_RECEIPT": str(receipt), "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "2",
                    "BACKEND_ID": config_digest, "FRONTEND_ID": config_digest,
                })
                if scenario == "ready":
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertIn("backend@sha256:", summary.read_text())
                    self.assertIn("frontend@sha256:", summary.read_text())
                    evidence = json.loads(receipt.read_text())
                    self.assertEqual((evidence["source_sha"], evidence["run_id"], evidence["run_attempt"]), (SHA, 42, 2))
                    for role in ("backend", "frontend"):
                        self.assertEqual(evidence[role], {
                            "image": f"{role}@sha256:{1:064d}", "image_id": config_digest,
                        })
                else:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertFalse(summary.exists())
                    self.assertFalse(receipt.exists())
                self.assertEqual((Path(directory) / "backend").exists(), scenario != "conflict")

    def test_coordinated_deployment_and_record_retry(self):
        script = """
            source scripts/ci/deploy-development.sh
            python3() { :; }
            git() { if [[ $RETRY == stale ]]; then echo newer-sha; fi; }
            check_image() { printf 'sha256:%064d' 1; }
            publish_image() { printf 'sha256:%064d' 1; }
            deploy() {
              echo "deployed $3"
              [[ "$FAIL_SERVICE" != "$3" ]]
            }
            latest_deployment() {
              local repo=$FRONTEND_IMAGE
              if [[ $1 == "$BACKEND_SERVICE" ]]; then repo=$BACKEND_IMAGE; fi
              printf '{"status":"SUCCESS","meta":{"image":"%s@sha256:%064d"}}' "$repo" 1
            }
            verify_public_routes() { echo smoke; }
            oras() {
              case "$1" in
                repo)
                  case "$RETRY" in
                    yes|conflict) echo "$GITHUB_SHA" ;;
                    stale) echo newer-sha ;;
                  esac ;;
                resolve) printf 'sha256:%064d' 2 ;;
                pull)
                  local target=${!#}
                  cp "$record_dir/promotion.json" "$target/promotion.json"
                  if [[ $RETRY == conflict ]]; then echo extra >> "$target/promotion.json"; fi ;;
                push)
                  jq -e --arg sha "$GITHUB_SHA" '.source_sha == $sha and
                    .schema == "commerce-architect-promotion/v1" and
                    .development.deployment_completed == true' promotion.json >/dev/null
                  echo record ;;
              esac
            }
            export GITHUB_STEP_SUMMARY=/dev/null
            main
        """
        env = {"BACKEND_IMAGE": "backend", "FRONTEND_IMAGE": "frontend", "GITHUB_SHA": SHA}
        for retry, fail, status, expected in [
            ("no", "", 0, ["deployed backend", "deployed frontend", "smoke", "record"]),
            ("no", "backend", 1, ["deployed backend"]),
            ("no", "frontend", 1, ["deployed backend", "deployed frontend"]),
            ("yes", "", 0, ["deployed backend", "deployed frontend", "smoke"]),
            ("conflict", "", 1, []),
            ("stale", "", 1, []),
        ]:
            with self.subTest(retry=retry, fail=fail):
                run = self.run_bash(script, {**env, "RETRY": retry, "FAIL_SERVICE": fail})
                self.assertEqual(run.returncode, status, run.stderr)
                lines = [line for line in run.stdout.splitlines() if line in
                         {"deployed backend", "deployed frontend", "smoke", "record"}]
                self.assertEqual(lines, expected)


if __name__ == "__main__":
    unittest.main()
