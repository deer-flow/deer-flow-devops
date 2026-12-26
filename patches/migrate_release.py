"""Render reviewed, allowlisted release-workflow migrations as independent Draft PRs."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"[0-9a-f]{40}")
HOST = re.compile(r"(?:[0-9a-f]{40}|v\d+\.\d+\.\d+|main)")
REPO = re.compile(r"deerflow-extension-[a-z0-9]+(?:-[a-z0-9]+)*")
FIELDS = {"repository", "base_sha", "host_ref", "ci_blob", "release_blob", "hook", "maintainer", "review_notes"}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True).strip()


def blob_sha(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def load_config(path):
    config = tomllib.loads(path.read_text())
    if set(config) != {"devops_ref", "targets"} or not SHA.fullmatch(config["devops_ref"]):
        raise ValueError("Expected immutable devops_ref and explicit targets")
    targets = config["targets"]
    if not isinstance(targets, list) or not targets:
        raise ValueError("No migration targets")
    seen = set()
    for entry in targets:
        if not (FIELDS - {"hook", "maintainer", "review_notes"} <= set(entry) <= FIELDS):
            raise ValueError("Unexpected migration target fields")
        name = entry["repository"]
        if not REPO.fullmatch(name) or name in seen:
            raise ValueError("Invalid or duplicate extension repository")
        seen.add(name)
        if any(not SHA.fullmatch(entry[k]) for k in ("base_sha", "ci_blob", "release_blob")):
            raise ValueError("Expected exact base commit and workflow blob hashes")
        if not HOST.fullmatch(entry["host_ref"]):
            raise ValueError("Invalid reviewed host ref")
        if "maintainer" in entry and not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", entry["maintainer"]):
            raise ValueError("Invalid maintainer login")
        if "review_notes" in entry and (not isinstance(entry["review_notes"], str)
                                      or not 1 <= len(entry["review_notes"].strip()) <= 2000):
            raise ValueError("review_notes must be non-empty text of at most 2000 characters")
        if "hook" in entry and not re.fullmatch(r"hooks/[a-z0-9-]+[.]sh", entry["hook"]):
            raise ValueError("Hook must be a reviewed local file under hooks/")
    return config


def regular(path, root):
    if any(p.is_symlink() for p in (path, *path.parents) if p != root and root in p.parents):
        raise ValueError(f"Symlink in managed path: {path}")
    if path.exists() and not path.is_file():
        raise ValueError(f"Not a regular file: {path}")


def changes(root, entry, pin, templates, hook):
    """Plan all writes before applying any; reject unreviewed files or drift."""
    files = {}
    for kind in ("ci", "release"):
        data = templates[kind]
        if b"PINNED_DEVOPS_COMMIT" not in data:
            raise ValueError("Invalid workflow template")
        target = root / f".github/workflows/{kind}.yml"
        files[target] = (data.replace(b"PINNED_DEVOPS_COMMIT", pin.encode()), entry[kind + "_blob"])
    policy = 'host_ref = ' + json.dumps(entry["host_ref"]) + '\nrequired_stable_refs = []\n'
    if hook is not None:
        policy += 'release_check = true\n'
        files[root / ".github/scripts/release-check.sh"] = (hook, None)
    files[root / ".github/deerflow-compatibility.toml"] = (policy.encode(), None)

    result = {}
    for path, (new, old_blob) in files.items():
        regular(path, root)
        old = path.read_bytes() if path.exists() else None
        if old == new:
            continue
        if (old_blob is not None and (old is None or blob_sha(old) != old_blob)) or (old_blob is None and old is not None):
            raise ValueError(f"unexpected existing content: {path.relative_to(root)}")
        result[path] = new
    return result


def apply(plan):
    for path, content in plan.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def show_diff(root, plan):
    for path, new in plan.items():
        old = path.read_text().splitlines(True) if path.exists() else []
        print("".join(difflib.unified_diff(old, new.decode().splitlines(True),
                    fromfile="a/" + str(path.relative_to(root)), tofile="b/" + str(path.relative_to(root)))), end="")


def render_pr_body(entry, pin):
    """Generate one generic review checklist, plus reviewed extension-specific notes."""
    body = (
        f"Pilot migration to [DevOps #66](https://github.com/deer-flow/deer-flow-devops/pull/66), pinned to `{pin}`.\n\n"
        f"Preserves the existing required host baseline `{entry['host_ref']}`, scheduled main monitoring and PyPI release environment. "
        "No version bump, tag or publication. A normal future release will exercise candidate reuse/fallback "
        "and independent Registry admission.\n\n"
        "## Maintainer review checklist\n\n"
        "- [ ] Confirm the host policy and any extension-specific release check.\n"
        "- [ ] Verify the existing required check, scheduled monitoring and release environment remain valid.\n"
        "- [ ] Review README and other extension documentation for obsolete workflow or job names; update any affected instructions in this PR.\n"
        "- [ ] Confirm the required CI passes before merging.\n\n"
        "After merging, track the next normal release’s candidate and Registry admission evidence.\n\n"
    )
    if "review_notes" in entry:
        body += "## Extension-specific review notes\n\n" + entry["review_notes"].strip() + "\n\n"
    if "maintainer" in entry:
        body += f"@{entry['maintainer']}, could you review this draft migration and the extension-specific check?\n\n"
    return body + "AI assistance: ChatGPT helped generate this migration; maintainer review is requested before merging."


def migrate(config_path, publish=False, names=(), actor=None):
    config = load_config(config_path)
    pin = config["devops_ref"]
    templates = {kind: subprocess.check_output(["git", "-C", str(ROOT), "show", f"{pin}:template/extension-{kind}.yml"])
                 for kind in ("ci", "release")}
    targets = [e for e in config["targets"] if not names or e["repository"] in names]
    if names and set(names) != {e["repository"] for e in targets}:
        raise ValueError("Unknown requested migration targets")
    branch = "migration/release-candidate-" + pin[:12]
    if publish and (not actor or gh("api", "user", "--jq", ".login") != actor):
        raise ValueError("--create-pr requires --expected-actor matching the authorized GitHub CLI account")
    results = []
    for entry in targets:
        name = entry["repository"]
        repo = "deer-flow/" + name
        if publish:
            existing = json.loads(gh("pr", "list", "-R", repo, "--state", "all",
                                     "--head", branch, "--json", "url,state"))
            if existing:
                print(f"{repo}: existing migration: {existing}")
                results.extend(e["url"] for e in existing)
                continue
        with tempfile.TemporaryDirectory(prefix="deerflow-patch-") as tmp:
            root = Path(tmp) / name
            subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", "main",
                            "https://github.com/" + repo + ".git", str(root)], check=True)
            if git(root, "rev-parse", "HEAD") != entry["base_sha"]:
                raise ValueError(f"{repo}: main changed; review and update the migration config")
            hook = None
            if "hook" in entry:
                path = config_path.parent / entry["hook"]
                regular(path, config_path.parent)
                hook = path.read_bytes()
            plan = changes(root, entry, pin, templates, hook)
            if not plan:
                print(f"{repo}: already migrated")
                continue
            print(f"\n== {repo} ==\n", flush=True)
            show_diff(root, plan)
            if not publish:
                continue
            if git(root, "ls-remote", "--heads", "origin", branch):
                raise ValueError(f"{repo}: branch exists without a migration PR; inspect manually")
            subprocess.run(["git", "-C", str(root), "switch", "-c", branch], check=True)
            apply(plan)
            subprocess.run(["python3", str(ROOT / "scripts/host_policy.py"),
                            str(root / ".github/deerflow-compatibility.toml")], check=True)
            if hook is not None:
                subprocess.run(["bash", "-n", str(root / ".github/scripts/release-check.sh")], check=True)
            subprocess.run(["actionlint", str(root / ".github/workflows/ci.yml"),
                            str(root / ".github/workflows/release.yml")], cwd=root, check=True)
            subprocess.run(["git", "-C", str(root), "diff", "--check"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "--", *[str(p.relative_to(root)) for p in plan]], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "Adopt verified release candidate workflow"], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "credential.helper=", "-c",
                            "credential.helper=!gh auth git-credential", "push", "-u", "origin", branch], check=True)
            body = render_pr_body(entry, pin)
            url = gh("pr", "create", "--draft", "-R", repo, "--base", "main", "--head", branch,
                     "--title", "Adopt verified release candidate workflow", "--body", body)
            results.append(url)
            print(f"Created Draft PR: {url}", flush=True)
    if results:
        print("\nMigration PRs:\n" + "\n".join(results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "patches/release-candidate.toml")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--create-pr", action="store_true", help="Explicitly push independent branches and open Draft PRs")
    parser.add_argument("--expected-actor", help="Expected authenticated GitHub login; required for --create-pr")
    args = parser.parse_args()
    migrate(args.config.resolve(), args.create_pr, args.target, args.expected_actor)


if __name__ == "__main__":
    main()
