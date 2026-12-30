"""Seal and reuse exact wheel and sdist from a trusted candidate workflow.

Release-time checks never import or execute downloaded artifacts. A full-tree
match is deliberately conservative: even docs-only changes require a fresh
candidate if a later commit is tagged.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import zipfile

try:
    from .plan_version_hosts import resolve
    from .host_policy import policy_from_values
except ImportError:
    from plan_version_hosts import resolve
    from host_policy import policy_from_values

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
WHEEL = re.compile(r"[A-Za-z0-9_.+-]+\.whl")
SDIST = re.compile(r"[A-Za-z0-9_.+-]+\.tar\.gz")
LABEL = re.compile(r"[A-Za-z0-9-]+")
DEVOPS = "deer-flow/deer-flow-devops"
MAX_JSON = 64 * 1024
MAX_WHEEL = 100 * 1024 * 1024
MAX_SDIST = 100 * 1024 * 1024


class NoCandidate(ValueError):
    """The safe fast path is unavailable, not a publish authorization."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_zip(blob, name, limit):
    require(len(blob) <= limit + 1024 * 1024, "artifact archive too large")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        entries = archive.infolist()
        require(len(entries) == 1 and entries[0].filename == name, "unexpected artifact contents")
        require(entries[0].file_size <= limit, "artifact entry too large")
        return archive.read(entries[0])


def valid_dependency_delta(delta):
    return isinstance(delta, dict) and len(delta) <= 512 and all(
        isinstance(name, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
        and isinstance(change, dict) and set(change) == {"before", "after"}
        and change["before"] != change["after"]
        and all(value is None or (isinstance(value, str) and 0 < len(value) <= 128
                                 and not any(ord(c) < 32 for c in value))
                for value in change.values())
        for name, change in delta.items())


def verify_receipts(targets, receipts, *, repository, version, source_sha, wheel_name,
                    wheel_sha256, event, run_url, release_check=False):
    required = [target for target in targets if target["required"] is True]
    require(required and len({x["label"] for x in required}) == len(required)
            and len({x["host_ref"] for x in required}) == len(required), "invalid candidate policy targets")
    for target in required:
        require(LABEL.fullmatch(target["label"]) and SHA.fullmatch(target["host_ref"]),
                "invalid target identity")
        receipt = receipts.get(target["label"], {})
        expected = dict(schema_version=1, stage="candidate", source_repository=repository,
                        source_sha=source_sha, package=repository.split("/", 1)[1],
                        version=version, host_ref=target["host_ref"], required=True, status="passed",
                        wheel=wheel_name, wheel_sha256=wheel_sha256, event=event, run_url=run_url)
        require(all(receipt.get(key) == value for key, value in expected.items()),
                "missing or mismatched required receipt: " + target["label"])
        require(valid_dependency_delta(receipt.get("dependency_delta")),
                "missing or invalid dependency evidence: " + target["label"])
        require(receipt.get("release_check") == ("passed" if release_check else "not_configured"),
                "missing or invalid release check receipt: " + target["label"])
    return required


def successful_step(job, name):
    return job.get("conclusion") == "success" and any(
        step.get("name") == name and step.get("conclusion") == "success"
        for step in job.get("steps", [])
    )


def validate_assets(evidence, wheel, sdist):
    names = evidence.get("wheel", ""), evidence.get("sdist", "")
    require(WHEEL.fullmatch(names[0]) and SDIST.fullmatch(names[1]), "invalid candidate asset names")
    for kind, data in (("wheel", wheel), ("sdist", sdist)):
        digest = evidence.get(kind + "_sha256", "")
        require(DIGEST.fullmatch(digest) and sha256(data) == digest, "candidate " + kind + " digest mismatch")
    return names


def verify_required_checks(evidence, targets, release_check):
    require(type(release_check) is bool and evidence.get("release_check") is release_check,
            "sealed release-check declaration differs")
    expected = {target["label"]: "passed" if release_check else "not_configured" for target in targets}
    require(evidence.get("required_release_checks") == expected, "missing or invalid required release checks")


def verify_bundle(evidence, directory, expected):
    require(evidence.get("schema_version") == 2 and evidence.get("stage") == "release-candidate"
            and all(evidence.get(key) == value for key, value in expected.items()),
            "sealed candidate bundle identity mismatch")
    policy = policy_from_values(evidence.get("baseline_ref"), evidence.get("required_stable_refs"))
    require(evidence.get("registry_required_hosts") == policy.registry_claims,
            "sealed bundle host declarations differ")
    targets = evidence.get("required_targets")
    require(isinstance(targets, list) and bool(targets) and all(
        isinstance(target, dict) and target.get("required") is True
        and LABEL.fullmatch(target.get("label", "")) and SHA.fullmatch(target.get("host_ref", ""))
        for target in targets), "sealed bundle lacks valid required targets")
    deltas = evidence.get("required_dependency_deltas")
    require(isinstance(deltas, dict) and set(deltas) == {target["label"] for target in targets}
            and all(valid_dependency_delta(delta) for delta in deltas.values()),
            "sealed bundle lacks required dependency evidence")
    verify_required_checks(evidence, targets, expected.get("release_check", False))
    paths = {path.name: path for path in directory.iterdir()}
    names = evidence.get("wheel", ""), evidence.get("sdist", "")
    require(WHEEL.fullmatch(names[0]) and SDIST.fullmatch(names[1])
            and set(paths) == set(names), "bundle contains missing or unexpected assets")
    for name, limit in zip(names, (MAX_WHEEL, MAX_SDIST)):
        require(paths[name].is_file() and not paths[name].is_symlink()
                and paths[name].stat().st_size <= limit, "invalid bundle asset")
    return validate_assets(evidence, *(paths[name].read_bytes() for name in names))


def verify_bundle_command(args):
    require(args.evidence.stat().st_size <= MAX_JSON, "oversized sealed candidate evidence")
    evidence = json.loads(args.evidence.read_text())
    expected = dict(source_repository=args.repository, source_sha=args.source_sha,
                    version=args.version, event=os.environ["GITHUB_EVENT_NAME"],
                    run_id=int(os.environ["GITHUB_RUN_ID"]), run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
                    devops_ref=args.devops_ref, release_check=args.release_check == "true")
    verify_bundle(evidence, args.assets, expected)
    print("Verified both sealed candidate distributions.")


def trusted_candidate_workflows(run, devops_ref, *, channel_v1=False):
    """Bind a candidate to the actual immutable GitHub-resolved workflow revision.

    Legacy SHA-pinned callers retain their exact path contract. Channel callers
    must prove the protected entry ref plus every nested workflow at the same
    SHA; an evidence JSON assertion or a branch name alone is insufficient.
    """
    if not isinstance(devops_ref, str) or not SHA.fullmatch(devops_ref):
        return False
    refs = run.get("referenced_workflows", [])
    if not isinstance(refs, list) or not all(isinstance(item, dict) for item in refs):
        return False
    names = ("extension-reusable-version-ci.yml", "extension-reusable-candidate-check.yml")
    if channel_v1:
        names = ("extension-channel-ci-v1.yml", *names)
    for name in names:
        base = f"{DEVOPS}/.github/workflows/{name}"
        matches = [item for item in refs if isinstance(item.get("path"), str)
                   and item["path"].split("@", 1)[0] == base]
        if len(matches) != 1 or matches[0].get("sha") != devops_ref:
            return False
        entry = matches[0]
        if channel_v1 and name == "extension-channel-ci-v1.yml":
            if (entry["path"] not in {base + "@ci-v1", base + "@refs/heads/ci-v1"}
                    or entry.get("ref") != "refs/heads/ci-v1"):
                return False
        elif channel_v1:
            if (entry["path"] not in {base + "@" + devops_ref, base + "@ci-v1",
                                       base + "@refs/heads/ci-v1"}
                    or entry.get("ref") != "refs/heads/ci-v1"):
                return False
        elif entry["path"] != base + "@" + devops_ref:
            return False
    return True


def validate_candidate(evidence, run, jobs, *, repository, version, tree,
                       devops_ref, source_tree, wheel, sdist, required_hosts,
                       baseline_ref, required_stable_refs, release_check=False, channel_v1=False):
    # Never promote a fork/PR run's artifacts. Green PR CI is useful feedback,
    # but a release only consumes evidence produced by the reviewed main branch.
    require(run.get("repository", {}).get("full_name") == repository
            and run.get("head_repository", {}).get("full_name") == repository
            and run.get("head_branch") == "main"
            and run.get("path", "").split("@", 1)[0] == ".github/workflows/ci.yml"
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("event") in {"push", "workflow_dispatch"},
            "candidate did not come from a successful trusted main Extension CI run")
    require(evidence.get("schema_version") == 2 and evidence.get("stage") == "release-candidate"
            and evidence.get("run_id") == run["id"] and evidence.get("run_attempt") == run["run_attempt"]
            and evidence.get("event") == run["event"], "candidate run identity mismatch")
    require(evidence.get("source_repository") == repository and evidence.get("version") == version
            and evidence.get("source_tree") == source_tree == tree
            and SHA.fullmatch(evidence.get("source_sha", ""))
            and run.get("head_sha") == evidence["source_sha"], "candidate source tree or version differs from tag")
    require(evidence.get("devops_ref") == devops_ref and SHA.fullmatch(devops_ref),
            "candidate uses a different DevOps revision")
    require(evidence.get("baseline_ref") == baseline_ref
            and evidence.get("required_stable_refs") == required_stable_refs,
            "candidate host declarations differ from trusted release caller")
    require(evidence.get("registry_required_hosts") == policy_from_values(baseline_ref, required_stable_refs).registry_claims,
            "candidate registry claims differ from trusted release caller")
    require(trusted_candidate_workflows(run, devops_ref, channel_v1=channel_v1),
            "candidate did not invoke the trusted DevOps workflow revision")
    prefix = "shared-ci / " if channel_v1 else ""
    policy_jobs = [job for job in jobs if job.get("name") == prefix + "version-compatibility / version-policy"]
    require(len(policy_jobs) == 1 and successful_step(policy_jobs[0], "Seal reviewed release candidate evidence"),
            "required version policy did not seal evidence")
    targets = evidence.get("required_targets", [])
    require(targets and all(x.get("required") is True and LABEL.fullmatch(x.get("label", ""))
                            and SHA.fullmatch(x.get("host_ref", "")) for x in targets),
            "invalid required target evidence")
    require({x["host_ref"] for x in targets} == required_hosts
            and len(targets) == len(required_hosts)
            and len({x["label"] for x in targets}) == len(targets),
            "required host policy changed since candidate verification")
    deltas = evidence.get("required_dependency_deltas")
    require(isinstance(deltas, dict) and set(deltas) == {x["label"] for x in targets}
            and all(valid_dependency_delta(delta) for delta in deltas.values()),
            "candidate lacks required dependency evidence")
    verify_required_checks(evidence, targets, release_check)
    for target in targets:
        label, host = target["label"], target["host_ref"]
        expected = f"{prefix}version-compatibility / compatibility ({label}, {host}, true) / Candidate wheel ({label})"
        matches = [job for job in jobs if job.get("name") == expected]
        require(len(matches) == 1 and successful_step(matches[0], "Run compatibility tests against the candidate wheel")
                and successful_step(matches[0], "Write successful candidate test receipt"),
                "required candidate job did not pass: " + label)
        if release_check:
            require(successful_step(matches[0], "Run declared release check"),
                    "required release check did not pass: " + label)
    return validate_assets(evidence, wheel, sdist)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def github(path, *, binary=False):
    result = subprocess.run(["gh", "api", path], capture_output=True, check=True, timeout=90)
    return result.stdout if binary else json.loads(result.stdout)


def pages(path, field):
    for page in range(1, 11):
        data = github(path + ("&" if "?" in path else "?") + f"per_page=100&page={page}")[field]
        yield from data
        if len(data) < 100:
            return
    raise ValueError("GitHub result exceeded bounded pagination")


def artifact(repo, run, name, expected_file, limit):
    artifacts = [a for a in pages(f"repos/{repo}/actions/runs/{run}/artifacts?name={name}", "artifacts")
                 if a["name"] == name and not a["expired"]]
    require(len(artifacts) == 1, "missing or ambiguous candidate artifact: " + name)
    require(artifacts[0]["size_in_bytes"] <= limit + 1024 * 1024, "candidate artifact too large")
    return read_zip(github(f"repos/{repo}/actions/artifacts/{artifacts[0]['id']}/zip", binary=True),
                    expected_file, limit)


def seal(args):
    repo, source_sha, tree, version, ref, baseline = (
        os.environ[key] for key in ("SOURCE_REPOSITORY", "SOURCE_SHA", "SOURCE_TREE",
                                   "CANDIDATE_VERSION", "DEVOPS_REF", "BASELINE_REF"))
    wheel_files = list(args.wheels.glob("*.whl"))
    require(len(wheel_files) == 1 and WHEEL.fullmatch(wheel_files[0].name)
            and wheel_files[0].stat().st_size <= MAX_WHEEL, "expected one bounded candidate wheel")
    wheel = wheel_files[0]
    source_files = list(args.sdists.glob("*.tar.gz"))
    require(len(source_files) == 1 and SDIST.fullmatch(source_files[0].name)
            and source_files[0].stat().st_size <= MAX_SDIST, "expected one bounded candidate sdist")
    source = source_files[0]
    digest = sha256(wheel.read_bytes())
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    run_id = int(os.environ["GITHUB_RUN_ID"])
    event = os.environ["GITHUB_EVENT_NAME"]
    owner = os.environ["GITHUB_REPOSITORY"]
    targets = json.loads(os.environ["MATRIX"])["include"]
    receipts = {}
    for target in targets:
        label = target["label"]
        require(LABEL.fullmatch(label), "invalid target label")
        path = args.receipts / f"candidate-compatibility-{label}-{attempt}" / "compatibility.json"
        if path.is_file():
            require(path.stat().st_size <= MAX_JSON, "oversized receipt")
            receipts[label] = json.loads(path.read_text())
    release_check = os.environ["RELEASE_CHECK"]
    require(release_check in {"true", "false"}, "invalid release-check declaration")
    release_check = release_check == "true"
    required = verify_receipts(targets, receipts, repository=repo, version=version,
        source_sha=source_sha, wheel_name=wheel.name, wheel_sha256=digest, event=event,
        run_url=f"https://github.com/{owner}/actions/runs/{run_id}", release_check=release_check)
    require(all(SHA.fullmatch(x) for x in (source_sha, tree, ref)), "invalid candidate commit identity")
    policy = policy_from_values(baseline, os.environ["REQUIRED_STABLE_REFS"].split())
    args.output.write_text(json.dumps(dict(schema_version=2, stage="release-candidate",
        source_repository=repo, source_sha=source_sha, source_tree=tree, devops_ref=ref,
        version=version, wheel=wheel.name, wheel_sha256=digest,
        sdist=source.name, sdist_sha256=sha256(source.read_bytes()), run_id=run_id,
        run_attempt=attempt, event=event, baseline_ref=baseline,
        required_stable_refs=list(policy.required_stable_refs), required_targets=required,
        registry_required_hosts=policy.registry_claims, release_check=release_check,
        required_release_checks={target["label"]: receipts[target["label"]]["release_check"] for target in required},
        required_dependency_deltas={target["label"]: receipts[target["label"]]["dependency_delta"] for target in required}), indent=2) + "\n")
    require(args.output.stat().st_size <= MAX_JSON, "oversized sealed candidate evidence")


def prepare(args):
    repo = os.environ["GITHUB_REPOSITORY"]
    project = tomllib.loads((args.extension / "pyproject.toml").read_text())["project"]
    version = project["version"]
    require(project["name"] == repo.split("/", 1)[1], "package/repository mismatch")
    tree = git(args.extension, "rev-parse", "HEAD^{tree}")
    require(git(args.tools, "rev-parse", "HEAD") == args.devops_ref, "DevOps tool revision mismatch")
    # Derive the host policy from the trusted tag workflow, never from a receipt.
    refs = args.required_stable_refs.split()
    require(all(re.fullmatch(r"v\d+\.\d+\.\d+", ref) for ref in refs), "invalid required stable policy")
    candidates = []
    for event in ("push", "workflow_dispatch"):
        runs = github(f"repos/{repo}/actions/workflows/ci.yml/runs?event={event}&branch=main&status=success&per_page=100")["workflow_runs"]
        candidates.extend(runs)
    candidates.sort(key=lambda run: run["created_at"], reverse=True)
    for run in candidates:
        # Most CI runs do not contain candidate evidence. Do not inspect runs
        # without the reviewed reusable workflow at this exact tool revision.
        if not trusted_candidate_workflows(run, args.devops_ref,
                                           channel_v1=getattr(args, "channel_v1", False)):
            continue
        if (run.get("head_branch") != "main" or run.get("head_repository", {}).get("full_name") != repo
                or run.get("event") not in {"push", "workflow_dispatch"}):
            continue
        rid, attempt = run["id"], run["run_attempt"]
        try:
            if getattr(args, "channel_v1", False):
                # A listing is a discovery hint, not the final attempt proof.
                # Query the exact attempt before downloading any artifacts.
                exact = github(f"repos/{repo}/actions/runs/{rid}/attempts/{attempt}")
                require(exact.get("id") == rid and exact.get("run_attempt") == attempt
                        and exact.get("head_sha") == run.get("head_sha")
                        and exact.get("head_branch") == "main"
                        and exact.get("event") == run.get("event")
                        and exact.get("status") == "completed"
                        and exact.get("conclusion") == "success"
                        and exact.get("path", "").split("@", 1)[0] == ".github/workflows/ci.yml"
                        and (exact.get("repository") or {}).get("full_name") == repo
                        and (exact.get("head_repository") or {}).get("full_name") == repo
                        and trusted_candidate_workflows(exact, args.devops_ref, channel_v1=True),
                        "candidate attempt metadata differs from trusted channel")
                run = exact
            ev = json.loads(artifact(repo, rid, f"candidate-release-evidence-{attempt}", "release-candidate.json", MAX_JSON))
            if ev.get("source_tree") != tree or ev.get("version") != version:
                continue
            require(SHA.fullmatch(ev.get("source_sha", "")), "invalid evidence source SHA")
            source_tree = github(f"repos/{repo}/git/commits/{ev['source_sha']}")["tree"]["sha"]
            name = ev.get("wheel", "")
            require(WHEEL.fullmatch(name), "invalid candidate wheel name")
            wheel = artifact(repo, rid, f"version-candidate-wheel-{attempt}", name, MAX_WHEEL)
            source_name = ev.get("sdist", "")
            require(SDIST.fullmatch(source_name), "invalid candidate sdist name")
            source = artifact(repo, rid, f"version-candidate-sdist-{attempt}", source_name, MAX_SDIST)
            required_hosts = {resolve(ref, lambda path: github("repos/bytedance/deer-flow" + path))
                              for ref in [args.host_ref, *refs]}
            jobs = list(pages(f"repos/{repo}/actions/runs/{rid}/attempts/{attempt}/jobs", "jobs"))
            name, source_name = validate_candidate(ev, run, jobs, repository=repo, version=version,
                tree=tree, source_tree=source_tree, devops_ref=args.devops_ref, wheel=wheel, sdist=source,
                required_hosts=required_hosts, baseline_ref=args.host_ref, required_stable_refs=refs,
                release_check=args.release_check == "true",
                channel_v1=getattr(args, "channel_v1", False))
            args.output.mkdir(parents=True, exist_ok=True)
            require(not any(args.output.iterdir()), "release output must be empty")
            (args.output / name).write_bytes(wheel)
            (args.output / source_name).write_bytes(source)
            print(f"Reusing exact verified candidate assets from {repo}/actions/runs/{rid} attempt {attempt}.")
            return
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
            print(f"Candidate run {rid} not eligible: {type(error).__name__}: {error}", file=sys.stderr)
    raise NoCandidate("No matching trusted main candidate evidence. Run a fresh candidate build and required host verification on the reviewed tag.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--wheels", type=Path, required=True)
    s.add_argument("--sdists", type=Path, required=True)
    s.add_argument("--receipts", type=Path, required=True)
    s.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--extension", type=Path, required=True)
    p.add_argument("--tools", type=Path, required=True)
    p.add_argument("--devops-ref", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--host-ref", required=True)
    p.add_argument("--required-stable-refs", default="")
    p.add_argument("--release-check", choices=("true", "false"), default="false")
    p.add_argument("--channel-v1", action="store_true", help="Require the ci-v1 entry and exact nested workflow evidence")
    v = sub.add_parser("verify-bundle")
    v.add_argument("--evidence", type=Path, required=True)
    v.add_argument("--assets", type=Path, required=True)
    v.add_argument("--repository", required=True)
    v.add_argument("--source-sha", required=True)
    v.add_argument("--version", required=True)
    v.add_argument("--devops-ref", required=True)
    v.add_argument("--release-check", choices=("true", "false"), default="false")
    args = parser.parse_args()
    try:
        {"seal": seal, "prepare": prepare, "verify-bundle": verify_bundle_command}[args.command](args)
    except NoCandidate as error:
        parser.exit(3, f"Candidate unavailable: {error}\n")
    except (ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Release candidate verification failed: {error}\n")


if __name__ == "__main__":
    main()
