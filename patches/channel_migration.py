"""Fail-closed migration to the protected, moving ci-v1 workflow channel.

Only the reviewed template family is supported. A human must explicitly review
any additional job and all source/workflow hashes before creating a PR.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib
from urllib.parse import quote

from patches.migrate_release import ROOT, SHA, HOST, REPO, blob_sha, gh, git, regular, apply, show_diff
from scripts.host_policy import read_policy

CENTER = "deer-flow/deer-flow-devops"
LEGACY_CHECK = "compatible-release / integration"
CANONICAL_CHECK = "extension-required"
ACTIONS_APP = 15368
CI_PATH = ".github/workflows/ci.yml"
RELEASE_PATH = ".github/workflows/release.yml"
POLICY_PATH = ".github/deerflow-compatibility.toml"
HOOK_PATH = ".github/scripts/release-check.sh"
BASE_JOBS = {"host-policy", "compatible-release", "version-compatibility", "current-main"}
REQUIRED = {"repository", "base_sha", "ci_blob", "release_blob", "previous_devops_ref",
            "policy_blob", "host_ref", "current_main_on_pr", "required_checks"}
OPTIONAL = {"hook_blob", "extra_jobs", "independent_host_policy_jobs", "existing_pr",
            "existing_head_sha", "existing_ci_blob"}
RECORD = {"existing_pr", "existing_head_sha", "existing_ci_blob"}
BRIDGE = b'''
  # Keep the existing required GitHub check identity while the reusable CI
  # now nests the integration job beneath shared-ci. A skipped, failed or
  # cancelled shared workflow must not satisfy the legacy branch gate.
  compatible-release-gate:
    name: compatible-release / integration
    needs: shared-ci
    if: ${{ always() && (github.event_name == 'pull_request' || (github.event_name == 'push' && github.ref == 'refs/heads/main')) }}
    runs-on: ubuntu-latest
    permissions: {}
    steps:
      - name: Require successful shared CI
        env:
          SHARED_CI_RESULT: ${{ needs.shared-ci.result }}
        run: test "$SHARED_CI_RESULT" = success
'''


def load_channel_config(path):
    data = tomllib.loads(path.read_text())
    if set(data) != {"mode", "template_ref", "targets"} or data["mode"] != "ci-v1" or not is_sha(data["template_ref"]):
        raise ValueError("Expected ci-v1 mode, immutable template_ref and reviewed targets")
    if not isinstance(data["targets"], list) or not data["targets"]:
        raise ValueError("No reviewed targets")
    seen = set()
    for entry in data["targets"]:
        if not isinstance(entry, dict) or not REQUIRED <= set(entry) <= REQUIRED | OPTIONAL:
            raise ValueError("Unexpected target fields")
        name = entry["repository"]
        if not isinstance(name, str) or not REPO.fullmatch(name) or name in seen:
            raise ValueError("Invalid or duplicate repository")
        seen.add(name)
        for key in ("base_sha", "ci_blob", "release_blob", "previous_devops_ref", "policy_blob", "hook_blob"):
            if key in entry and not is_sha(entry[key]):
                raise ValueError(f"Invalid immutable value: {key}")
        if not isinstance(entry["host_ref"], str) or not HOST.fullmatch(entry["host_ref"]) or type(entry["current_main_on_pr"]) is not bool:
            raise ValueError("Expected reviewed host and current-main policy")
        for key in ("required_checks", "extra_jobs", "independent_host_policy_jobs"):
            values = entry.get(key, [])
            if (not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values)
                    or len(set(values)) != len(values)):
                raise ValueError(f"Invalid or duplicate {key}")
        extras = set(entry.get("extra_jobs", []))
        if (any(not re.fullmatch(r"[A-Za-z0-9_-]+", job) for job in extras)
                or extras & (BASE_JOBS | {"shared-ci", "compatible-release-gate", "extension-required", "extension-required-gate"})
                or not set(entry.get("independent_host_policy_jobs", [])) <= extras):
            raise ValueError("Invalid extra job allowlist")
        if not set(entry["required_checks"]) <= {LEGACY_CHECK, CANONICAL_CHECK, "shared-ci / compatible-release / integration", *extras}:
            raise ValueError("Unknown required status check: inspect manually")
        if RECORD & entry.keys():
            if not RECORD <= entry.keys() or type(entry["existing_pr"]) is not int or entry["existing_pr"] < 1 or not all(is_sha(entry[k]) for k in RECORD - {"existing_pr"}):
                raise ValueError("Incomplete immutable rollout PR record")
    return data


def is_sha(value):
    return isinstance(value, str) and bool(SHA.fullmatch(value))


def api(path):
    return json.loads(gh("api", path))


def pages(path):
    # GitHub CLI follows Link headers and returns an array of page arrays.
    result = json.loads(gh("api", "--paginate", "--slurp", path))
    if not isinstance(result, list) or any(not isinstance(page, list) for page in result):
        raise ValueError("Incomplete GitHub pagination")
    return [item for page in result for item in page]


def protected_tip(name):
    branch = api(f"repos/{CENTER}/branches/{name}")
    tip = branch.get("commit", {}).get("sha")
    if branch.get("name") != name or branch.get("protected") is not True or not is_sha(tip):
        raise ValueError(f"Missing protected center branch: {name}")
    return tip


def verify_channel(pin):
    tip, main = protected_tip("ci-v1"), protected_tip("main")
    if tip != pin:
        raise ValueError("ci-v1 moved: review new immutable template_ref before migrating")
    tags = api(f"repos/{CENTER}/git/matching-refs/tags/ci-v1")
    if not isinstance(tags, list) or any(t.get("ref") == "refs/tags/ci-v1" for t in tags):
        raise ValueError("Same-name tag shadows protected ci-v1")
    protection = api(f"repos/{CENTER}/branches/ci-v1/protection")
    if (protection.get("enforce_admins", {}).get("enabled") is not True
            or protection.get("allow_force_pushes", {}).get("enabled") is not False
            or protection.get("allow_deletions", {}).get("enabled") is not False):
        raise ValueError("ci-v1 does not enforce immutable fast-forward promotion")
    if tip != main:
        compare = api(f"repos/{CENTER}/compare/{tip}...{main}")
        if compare.get("status") != "ahead" or compare.get("merge_base_commit", {}).get("sha") != tip:
            raise ValueError("ci-v1 is not an ancestor of protected main")


def required_checks(repo):
    rules = api(f"repos/{repo}/rules/branches/main")
    if not isinstance(rules, list):
        raise ValueError("Cannot inspect effective rulesets")
    checks = []
    for rule in rules:
        if rule.get("type") == "required_status_checks":
            entries = rule.get("parameters", {}).get("required_status_checks")
            if not isinstance(entries, list):
                raise ValueError("Malformed required checks ruleset")
            checks.extend((item.get("context"), item.get("integration_id")) for item in entries)
    # Classic protection may coexist with rulesets. Do not treat an auth or
    # unrecognized API error as absence of protection.
    classic = subprocess.run(["gh", "api", f"repos/{repo}/branches/main/protection"],
                             capture_output=True, text=True)
    try:
        data = json.loads(classic.stdout)
    except ValueError as error:
        raise ValueError("Cannot inspect classic branch protection") from error
    if classic.returncode:
        if data.get("message") != "Branch not protected":
            raise ValueError("Cannot inspect classic branch protection")
    elif (status := data.get("required_status_checks")):
        entries = status.get("checks")
        if not isinstance(entries, list):
            raise ValueError("Malformed classic required status checks")
        checks.extend((x.get("context"), x.get("app_id")) for x in entries)
        checks.extend((x, None) for x in status.get("contexts", []) if x not in {n for n, _ in checks})
    # An identically-named check from a different integration must not be
    # treated as an Actions gate or silently downgraded.
    if any(not isinstance(name, str) or app not in (None, -1, ACTIONS_APP)
           or (name in {LEGACY_CHECK, CANONICAL_CHECK} and app != ACTIONS_APP) for name, app in checks):
        raise ValueError("Unknown required-check integration: inspect manually")
    return {name for name, _ in checks}


def template(ref, kind, channel=False):
    suffix = "-channel-v1" if channel else ""
    data = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{ref}:template/extension-{kind}{suffix}.yml"])
    if channel:
        reference = (f"uses: {CENTER}/.github/workflows/extension-channel-{kind}-v1.yml@ci-v1\n").encode()
        if data.count(reference) != 1 or b"PINNED_DEVOPS_COMMIT" in data:
            raise ValueError("Unexpected reviewed channel template")
        return data
    if b"PINNED_DEVOPS_COMMIT" not in data:
        raise ValueError("Unsupported legacy template family")
    return data.replace(b"PINNED_DEVOPS_COMMIT", ref.encode())


def split_jobs(data):
    if data.count(b"\njobs:\n") != 1:
        raise ValueError("Unsupported workflow jobs layout")
    prefix, jobs = data.split(b"\njobs:\n", 1)
    starts = list(re.finditer(rb"(?m)^  ([A-Za-z0-9_-]+):\n", jobs))
    if not starts or jobs[:starts[0].start()].strip():
        raise ValueError("Unrecognized workflow before jobs")
    blocks = {}
    for i, start in enumerate(starts):
        id_ = start[1].decode()
        block = jobs[start.start():starts[i + 1].start() if i + 1 < len(starts) else len(jobs)].rstrip(b"\n") + b"\n"
        if id_ in blocks or any(line.strip() and not line.startswith(b"    ") for line in block.splitlines()[1:]):
            raise ValueError("Unsupported job layout or duplicate job")
        blocks[id_] = block
    return prefix, blocks


def reviewed_job_migration(old_ci, old_template, new_template, entry):
    old_prefix, old_jobs = split_jobs(old_ci)
    prefix, baseline = split_jobs(old_template)
    new_prefix, new_jobs = split_jobs(new_template)
    if old_prefix != prefix or prefix != new_prefix or set(baseline) != BASE_JOBS or set(new_jobs) != {"shared-ci"}:
        raise ValueError("Unsupported caller header or baseline template")
    if entry["current_main_on_pr"]:
        before = b"if: github.event_name == 'schedule' ||"
        after = b"if: github.event_name == 'pull_request' || github.event_name == 'schedule' ||"
        if baseline["current-main"].count(before) != 1 or new_template.count(b"current_main_on_pr: false") != 1:
            raise ValueError("Unsupported current-main template")
        baseline["current-main"] = baseline["current-main"].replace(before, after)
        new_template = new_template.replace(b"current_main_on_pr: false", b"current_main_on_pr: true")
    if any(old_jobs.get(key) != value for key, value in baseline.items()):
        raise ValueError("Unrecognized or modified legacy reusable workflow job")
    extras = entry.get("extra_jobs", [])
    if set(old_jobs) - BASE_JOBS != set(extras):
        raise ValueError("Unknown or missing extra workflow jobs: inspect manually")
    blocks = []
    independent = set(entry.get("independent_host_policy_jobs", []))
    for job in old_jobs:
        if job not in extras:
            continue
        block = old_jobs[job]
        dependency = b"    needs: host-policy\n"
        if job in independent:
            if block.count(dependency) != 1:
                raise ValueError("Reviewed independent job no longer has expected host-policy dependency")
            # The explicitly reviewed job independently validates the host and
            # has no need for host-policy outputs. It may still run on failure;
            # the main shared CI and required bridge continue to fail closed.
            block = block.replace(dependency, b"", 1)
        if re.search(rb"(?m)^    needs:", block) or re.search(rb"\bneeds\s*(?:\.|\[)", block):
            raise ValueError("Extra job dependency is not independently supported")
        blocks.append(block)
    if blocks:
        new_template = new_template.replace(b"\njobs:\n", b"\njobs:\n" + b"\n".join(blocks) + b"\n", 1)
    for check, bridge in (
        (LEGACY_CHECK, BRIDGE),
        (CANONICAL_CHECK, BRIDGE.replace(b"compatible-release-gate:", b"extension-required-gate:")
                             .replace(b"name: compatible-release / integration", b"name: extension-required")),
    ):
        if check in entry["required_checks"]:
            new_template = new_template.rstrip(b"\n") + b"\n" + bridge
    return new_template


def read_blob(root, relative, expected):
    path = root / relative
    regular(path, root)
    if not path.is_file() or blob_sha(data := path.read_bytes()) != expected:
        raise ValueError(f"Unreviewed content or missing: {relative}")
    return data


def plan_channel(root, entry, pin):
    """Never change host policy, hook, source, package version or other files."""
    ci = read_blob(root, CI_PATH, entry["ci_blob"])
    release = read_blob(root, RELEASE_PATH, entry["release_blob"])
    read_blob(root, POLICY_PATH, entry["policy_blob"])
    policy = read_policy(root / POLICY_PATH)
    if policy.host_ref != entry["host_ref"]:
        raise ValueError("Host baseline changed")
    if policy.release_check != ("hook_blob" in entry):
        raise ValueError("Release check must be explicitly reviewed")
    if "hook_blob" in entry:
        read_blob(root, HOOK_PATH, entry["hook_blob"])
    # Never rewrite a caller already using the protected moving channel. A
    # reviewed config must still pin both caller blobs, policy and live checks.
    ci_ref = f"uses: {CENTER}/.github/workflows/extension-channel-ci-v1.yml@ci-v1\n".encode()
    release_ref = f"uses: {CENTER}/.github/workflows/extension-channel-release-v1.yml@ci-v1\n".encode()
    if ci_ref in ci or release_ref in release:
        if ci.count(ci_ref) == release.count(release_ref) == 1:
            return {}
        raise ValueError("Partially migrated ci-v1 caller: inspect manually")
    if release != template(entry["previous_devops_ref"], "release"):
        raise ValueError("Unsupported custom legacy release workflow: inspect manually")
    return {root / CI_PATH: reviewed_job_migration(ci, template(entry["previous_devops_ref"], "ci"),
                                                   template(pin, "ci", channel=True), entry),
            root / RELEASE_PATH: template(pin, "release", channel=True)}


def pr_files(repo, pr):
    n = pr["number"]
    files = pages(f"repos/{repo}/pulls/{n}/files?per_page=100")
    if len(files) != pr.get("changed_files"):
        raise ValueError("Incomplete PR changed files")
    return files


def verify_existing(repo, pr, entry, ci_blob, release_blob, exact_head=None):
    head, base = pr["head"], pr["base"]
    if (not head.get("repo") or head["repo"]["full_name"] != repo or not base.get("repo")
            or base["repo"]["full_name"] != repo or base["ref"] != "main"
            or base["sha"] != entry["base_sha"] or (exact_head is not None and head["sha"] != exact_head)
            or not (pr["state"] == "open" or pr.get("merged") is True)):
        raise ValueError("Existing migration PR drift or mismatched identity: inspect manually")
    files = pr_files(repo, pr)
    expected = {CI_PATH: ci_blob, RELEASE_PATH: release_blob}
    if len(files) != 2 or {x["filename"]: x["sha"] for x in files} != expected or any(x["status"] != "modified" for x in files):
        raise ValueError("Existing migration diff does not match reviewed files")
    print(f"{repo}: existing reviewed migration PR: {pr['html_url']} (head {head['sha']}, {pr['state']}); no write", flush=True)
    return pr["html_url"]


def existing_or_conflict(repo, entry, branch, ci_blob, release_blob):
    if "existing_pr" in entry:
        pr = api(f"repos/{repo}/pulls/{entry['existing_pr']}")
        return verify_existing(repo, pr, entry, entry["existing_ci_blob"], release_blob, entry["existing_head_sha"])
    prior = pages(f"repos/{repo}/pulls?state=all&head={quote('deer-flow:' + branch, safe='')}&per_page=100")
    if prior:
        if len(prior) != 1:
            raise ValueError("Ambiguous migration history: inspect manually")
        return verify_existing(repo, api(f"repos/{repo}/pulls/{prior[0]['number']}"), entry, ci_blob, release_blob)
    for item in pages(f"repos/{repo}/pulls?state=open&base=main&per_page=100"):
        pr = api(f"repos/{repo}/pulls/{item['number']}")
        files = pr_files(repo, pr)
        if any(x["filename"] in (CI_PATH, RELEASE_PATH, POLICY_PATH, HOOK_PATH)
               or x.get("previous_filename") in (CI_PATH, RELEASE_PATH, POLICY_PATH, HOOK_PATH) for x in files):
            raise ValueError(f"Open PR overlaps migration-owned files: {pr['html_url']}")
    return None


def body(entry, pin):
    return (f"Adopt the protected [ci-v1 workflow channel](https://github.com/{CENTER}/pull/76) "
            f"using the reviewed template revision `{pin}` (the runner resolves the branch at execution time).\n\n"
            f"Previous workflow pin: `{entry['previous_devops_ref']}`. Preserve host policy `{entry['host_ref']}`, "
            "reviewed release check, existing required-check names, scheduled/current-main monitoring, and release OIDC. "
            "No source, package version, tag, publication, or repository-rule change.\n\n"
            "Review CI and the release checklist before merging; validate the next normal publication independently. "
            "This is a Draft PR; no automatic merge or release.")


def migrate_channel(config_path, publish=False, names=(), actor=None):
    config = load_channel_config(config_path)
    pin = config["template_ref"]
    targets = [entry for entry in config["targets"] if not names or entry["repository"] in names]
    if names and {entry["repository"] for entry in targets} != set(names):
        raise ValueError("Unknown requested migration target")
    if publish and (not names or not actor or gh("api", "user", "--jq", ".login") != actor):
        raise ValueError("--create-pr requires explicit --target and matching --expected-actor")
    if publish and any(RECORD & set(entry) for entry in targets):
        raise ValueError("Existing rollout records are read-only; no new PR will be created")
    verify_channel(pin)
    branch = "migration/ci-v1-" + pin[:12]
    for entry in targets:
        repo = "deer-flow/" + entry["repository"]
        if required_checks(repo) != set(entry["required_checks"]):
            raise ValueError(f"{repo}: required status checks changed; inspect manually")
        with tempfile.TemporaryDirectory(prefix="deerflow-ci-v1-") as tmp:
            root = Path(tmp) / entry["repository"]
            subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", "main", f"https://github.com/{repo}.git", str(root)], check=True)
            if git(root, "rev-parse", "HEAD") != entry["base_sha"]:
                if RECORD <= set(entry):
                    pr = api(f"repos/{repo}/pulls/{entry['existing_pr']}")
                    if pr.get("merged") is not True:
                        raise ValueError(f"{repo}: main changed; review and update config")
                    # For a merged historical record, report only the exact
                    # already-reviewed PR; never reapply to a changed main.
                    verify_existing(repo, pr, entry, entry["existing_ci_blob"],
                                    blob_sha(template(pin, "release", channel=True)), entry["existing_head_sha"])
                    continue
                raise ValueError(f"{repo}: main changed; review and update config")
            plan = plan_channel(root, entry, pin)
            if not plan:
                print(f"{repo}: already references ci-v1; no automatic rewrite", flush=True)
                continue
            ci_blob = blob_sha(plan[root / CI_PATH])
            release_blob = blob_sha(plan[root / RELEASE_PATH])
            if existing_or_conflict(repo, entry, branch, ci_blob, release_blob):
                continue
            print(f"\n== {repo} ==\n", flush=True)
            show_diff(root, plan)
            if not publish:
                continue
            if git(root, "ls-remote", "--heads", "origin", f"refs/heads/{branch}"):
                raise ValueError("Branch exists without migration PR; inspect manually")
            subprocess.run(["git", "-C", str(root), "switch", "-c", branch], check=True)
            apply(plan)
            subprocess.run(["actionlint", CI_PATH, RELEASE_PATH], cwd=root, check=True)
            subprocess.run(["git", "-C", str(root), "diff", "--check"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "--", CI_PATH, RELEASE_PATH], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "ci: migrate to protected ci-v1"], check=True)
            verify_channel(pin)
            if (api(f"repos/{repo}/branches/main").get("commit", {}).get("sha") != entry["base_sha"]
                    or required_checks(repo) != set(entry["required_checks"]) or gh("api", "user", "--jq", ".login") != actor):
                raise ValueError("Repository or actor changed before push; inspect manually")
            if existing_or_conflict(repo, entry, branch, ci_blob, release_blob):
                continue
            # Never update an existing remote branch; a non-forced push with an
            # empty explicit lease requires the migration ref to be absent.
            subprocess.run(["git", "-C", str(root), "-c", "credential.helper=", "-c",
                            "credential.helper=!gh auth git-credential", "push", "origin",
                            f"--force-with-lease=refs/heads/{branch}:", f"HEAD:refs/heads/{branch}"], check=True)
            url = gh("pr", "create", "--draft", "-R", repo, "--base", "main", "--head", branch,
                     "--title", "ci: migrate to protected ci-v1", "--body", body(entry, pin))
            print(f"Created Draft PR: {url}", flush=True)
