"""Verify the Git portion of isolated REL-01 maintenance evidence."""

import argparse
import json
import os
import subprocess

from changes import ancestor, commit, git, parents, tree


def inspect(base, head, *, merge=None, validated_tree=None):
    """Inspect explicit commits in a trusted clone using independently obtained inputs."""
    base, head = commit(base), commit(head)
    try:
        ancestor(base, head)
    except subprocess.CalledProcessError as error:
        raise ValueError("The maintenance head is not based on the supplied main commit") from error
    if git("rev-list", "--max-count=1", "--min-parents=2", f"{base}..{head}").strip():
        raise ValueError("The maintenance contribution includes a side merge")

    candidate_tree = tree(head)
    if candidate_tree == tree(base):
        raise ValueError("The maintenance contribution has no effective tree change")
    evidence = {"base": base, "head": head, "tree": candidate_tree}

    if (merge is None) != (validated_tree is None):
        raise ValueError("Merge verification requires both the merge SHA and validated tree")
    if merge is not None:
        merge = commit(merge)
        if parents(merge) != [base, head]:
            raise ValueError("The merge must have the approved base and head as ordered parents")
        if candidate_tree != validated_tree or tree(merge) != validated_tree:
            raise ValueError("The maintenance head and merge must both match the validated tree")
        evidence["merge"] = merge

    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Full SHA of the approved main base")
    parser.add_argument("--head", required=True, help="Full SHA of the maintenance PR head")
    parser.add_argument("--merge", help="Full SHA of the actual regular merge")
    parser.add_argument("--validated-tree", help="Full tree SHA from validation evidence")
    args = parser.parse_args()
    os.environ["GIT_NO_REPLACE_OBJECTS"] = "1"
    try:
        evidence = inspect(
            args.base, args.head, merge=args.merge, validated_tree=args.validated_tree
        )
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Maintenance Git verification failed: {error}\n")
    print(json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
