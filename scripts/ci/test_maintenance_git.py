import json
from pathlib import Path
import subprocess
import sys

from changes import git, tree
from maintenance_git import inspect
from test_ci import GitFixture


class MaintenanceGit(GitFixture):
    def setUp(self):
        super().setUp()
        git("branch", "main", self.base)
        self.write("backend/development.py", "unreleased\n")
        self.develop = self.commit()
        git("switch", "-qc", "maintenance/emergency", "main")
        self.write("backend/app.py", "production correction\n")
        self.head = self.commit()

    def merge_commit(self, tree_sha, *parent_shas):
        parent_arguments = [arg for sha in parent_shas for arg in ("-p", sha)]
        return git("commit-tree", tree_sha, *parent_arguments, "-m", "Test merge").decode().strip()

    def test_candidate_and_regular_merge_exclude_divergent_develop(self):
        git("switch", "-q", "main")
        git("merge", "-q", "--no-ff", "--no-edit", self.head)
        merge = git("rev-parse", "HEAD").decode().strip()
        candidate = inspect(self.base, self.head)
        self.assertEqual(candidate, {
            "base": self.base, "head": self.head, "tree": tree(self.head),
        })
        self.assertEqual(
            inspect(self.base, self.head, merge=merge, validated_tree=candidate["tree"]),
            {**candidate, "merge": merge},
        )
        self.assertEqual(git("ls-tree", merge, "--", "backend/development.py"), b"")

    def test_rejects_stale_base_and_empty_contribution(self):
        git("switch", "-q", "main")
        self.write("backend/new-main.py")
        newer_main = self.commit()
        with self.assertRaisesRegex(ValueError, "supplied main commit"):
            inspect(newer_main, self.head)
        with self.assertRaisesRegex(ValueError, "no effective tree change"):
            inspect(self.base, self.base)

    def test_rejects_side_merge_even_when_the_tree_matches(self):
        side_merge = self.merge_commit(tree(self.head), self.head, self.develop)
        with self.assertRaisesRegex(ValueError, "side merge"):
            inspect(self.base, side_merge)

    def test_rejects_wrong_merge_parents_or_tree(self):
        validated_tree = tree(self.head)
        wrong_parents = (
            (self.head, self.base),
            (self.base,),
            (self.base, self.head, self.develop),
            (self.base, self.develop),
        )
        for parent_shas in wrong_parents:
            with self.subTest(parent_shas=parent_shas):
                merge = self.merge_commit(validated_tree, *parent_shas)
                with self.assertRaisesRegex(ValueError, "ordered parents"):
                    inspect(self.base, self.head, merge=merge, validated_tree=validated_tree)
        wrong_tree = self.merge_commit(tree(self.develop), self.base, self.head)
        with self.assertRaisesRegex(ValueError, "match the validated tree"):
            inspect(self.base, self.head, merge=wrong_tree, validated_tree=validated_tree)

    def test_rejects_missing_or_wrong_pinned_tree_and_revision_expressions(self):
        merge = self.merge_commit(tree(self.head), self.base, self.head)
        with self.assertRaisesRegex(ValueError, "both the merge SHA and validated tree"):
            inspect(self.base, self.head, merge=merge)
        with self.assertRaisesRegex(ValueError, "match the validated tree"):
            inspect(self.base, self.head, merge=merge, validated_tree=tree(self.base))
        with self.assertRaisesRegex(ValueError, "comparison SHA"):
            inspect("main", self.head)
        with self.assertRaises(subprocess.CalledProcessError):
            inspect(tree(self.base), self.head)

    def test_command_reports_evidence_from_the_original_commit(self):
        validated_tree = tree(self.head)
        merge = self.merge_commit(validated_tree, self.base, self.head)
        replaced_merge = self.merge_commit(tree(self.develop), self.base, self.head)
        git("replace", merge, replaced_merge)
        command = [
            sys.executable, str(Path(__file__).with_name("maintenance_git.py").resolve()),
            "--base", self.base, "--head", self.head, "--merge", merge,
            "--validated-tree", validated_tree,
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {
            "base": self.base, "head": self.head, "merge": merge, "tree": validated_tree,
        })
