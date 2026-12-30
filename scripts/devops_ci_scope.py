"""Conservative scope for the DevOps repository's always-present PR CI gate."""
import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

SHA = re.compile(r"[0-9a-f]{40}")
ALL = {"python": True, "terraform": True, "release": True, "scheduler": True}

# Only reviewed, lane-local paths can take the reduced route. New or shared
# scripts, templates, tests, and aggregate CI configuration use the full suite.
RELEASE_ONLY = frozenset({
    "scripts/candidate_dependencies.py",
    "scripts/plan_version_hosts.py",
    "scripts/release_candidate.py",
    ".github/workflows/extension-channel-ci-v1.yml",
    ".github/workflows/extension-channel-release-v1.yml",
    ".github/workflows/extension-reusable-candidate-check.yml",
    ".github/workflows/extension-reusable-ci.yml",
    ".github/workflows/extension-reusable-version-ci.yml",
    ".github/workflows/release-dag-simulation.yml",
    ".github/workflows/release-workflow-check.yml",
})
PROVISION_ONLY = frozenset({
    "scripts/check_extensions.py",
    "scripts/codeowners.py",
    "scripts/poll_upstream_proposals.py",
    "scripts/provision_extension.py",
    "scripts/register_extension.py",
    "scripts/wait_for_terraform_apply.py",
    ".github/workflows/seed-after-apply.yml",
    ".github/workflows/track-upstream-proposals.yml",
    ".github/workflows/terraform-check.yml",
})
# Scheduled entry points are also referenced by scheduler/tasks.json.
SCHEDULED_PROVISION = frozenset({
    ".github/workflows/poll-upstream-proposals.yml",
    ".github/workflows/register-extension.yml",
    ".github/workflows/register-extensions.yml",
})
SCHEDULER_ONLY = frozenset({
    "scheduler/.gitignore",
    "scheduler/README.md",
    "scheduler/tasks.json",
    "scheduler/worker.mjs",
    "scheduler/worker.test.mjs",
    "scheduler/wrangler.jsonc",
    ".github/workflows/scheduler-check.yml",
})
# Generated extension declarations are a known path contract, including a
# newly provisioned extension. Other files under those directories are unknown.
PROVISION_DECLARATION = re.compile(r"(?:terraform/[^/]+[.]tf|extensions/[^/]+[.]json)")


def classify(paths):
    result = dict.fromkeys(ALL, False)
    if not paths:
        return dict(ALL)
    for path in paths:
        if path == "README.md" or (path.startswith("docs/") and PurePosixPath(path).suffix.lower() == ".md"):
            continue
        if path in PROVISION_ONLY or PROVISION_DECLARATION.fullmatch(path):
            result["terraform"] = result["python"] = True
        elif path in RELEASE_ONLY:
            result["release"] = result["python"] = True
        elif path in SCHEDULED_PROVISION:
            result["terraform"] = result["python"] = result["scheduler"] = True
        elif path in SCHEDULER_ONLY:
            result["scheduler"] = True
        else:
            # Never assume ownership for new, shared, ambiguous, or unknown paths.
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
