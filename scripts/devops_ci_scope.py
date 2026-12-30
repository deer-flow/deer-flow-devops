"""Conservative scope for the DevOps repository's always-present PR CI gate."""
import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

SHA = re.compile(r"[0-9a-f]{40}")
ALL = {"terraform": True, "release": True, "scheduler": True}


def classify(paths):
    result = dict.fromkeys(ALL, False)
    if not paths:
        return dict(ALL)
    for path in paths:
        if path == "README.md" or (path.startswith("docs/") and PurePosixPath(path).suffix.lower() == ".md"):
            continue
        if path.startswith(("terraform/", "extensions/")):
            result["terraform"] = True
        elif path.startswith("scheduler/"):
            result["scheduler"] = True
        else:
            # Shared scripts, workflow configuration, new/unknown files,
            # templates and tests may affect any validation lane.
            return dict(ALL)
    return result


def changed_paths(base, head):
    if not SHA.fullmatch(base or "") or not SHA.fullmatch(head or "") or base == "0" * 40:
        return []
    try:
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        if actual != head:
            raise ValueError("Checked out commit differs from CI head")
        if subprocess.run(["git", "merge-base", "--is-ancestor", base, head],
                          capture_output=True).returncode:
            return []
        # Count both deletion and addition for renames; never hide a changed
        # executable simply because its new name looks like documentation.
        raw = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, head])
        return [os.fsdecode(path) for path in raw.split(b"\0") if path]
    except subprocess.SubprocessError:
        # Unknown or incomplete diffs run the full suite, never skip checks.
        return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    paths = changed_paths(args.base, args.head)
    result = classify(paths)
    for name, enabled in result.items():
        print(f"{name}={str(enabled).lower()}")
    print(f"DevOps scope: {result} ({len(paths)} paths)", file=sys.stderr)


if __name__ == "__main__":
    main()
