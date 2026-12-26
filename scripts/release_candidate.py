"""Seal and reuse the exact wheel tested in a trusted candidate workflow.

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
except ImportError:
    from plan_version_hosts import resolve

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
WHEEL = re.compile(r"[A-Za-z0-9_.+-]+\.whl")
LABEL = re.compile(r"[A-Za-z0-9-]+")
DEVOPS = "deer-flow/deer-flow-devops"
MAX_JSON = 64 * 1024
MAX_WHEEL = 100 * 1024 * 1024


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


def verify_receipts(targets, receipts, *, repository, version, source_sha, wheel_name,
                    wheel_sha256, event, run_url):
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
    return required


def successful_step(job, name):
    return job.get("conclusion") == "success" and any(
        step.get("name") == name and step.get("conclusion") == "success"
        for step in job.get("steps", [])
    )


def validate_candidate(evidence, run, jobs, *, repository, version, tree,
                       devops_ref, source_tree, wheel, required_hosts):
    require(run.get("repository", {}).get("full_name") == repository
            and run.get("path", "").split("@", 1)[0] == ".github/workflows/ci.yml"
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("event") in {"pull_request", "workflow_dispatch"},
            "candidate did not come from a successful Extension CI run")
    require(evidence.get("schema_version") == 1 and evidence.get("stage") == "release-candidate"
            and evidence.get("run_id") == run["id"] and evidence.get("run_attempt") == run["run_attempt"]
            and evidence.get("event") == run["event"], "candidate run identity mismatch")
    require(evidence.get("source_repository") == repository and evidence.get("version") == version
            and evidence.get("source_tree") == source_tree == tree
            and SHA.fullmatch(evidence.get("source_sha", "")), "candidate source tree or version differs from tag")
    if run["event"] == "workflow_dispatch":
        require(run.get("head_branch") == "main" and run.get("head_sha") == evidence["source_sha"],
                "manual candidate verification must run on main")
    require(evidence.get("devops_ref") == devops_ref and SHA.fullmatch(devops_ref),
            "candidate uses a different DevOps revision")
    workflows = {item.get("path"): item.get("sha") for item in run.get("referenced_workflows", [])}
    for filename in ("extension-reusable-version-ci.yml", "extension-reusable-candidate-check.yml"):
        require(workflows.get(f"{DEVOPS}/.github/workflows/{filename}@{devops_ref}") == devops_ref,
                "candidate did not invoke the pinned DevOps workflow")
    policy_jobs = [job for job in jobs if job.get("name") == "version-compatibility / version-policy"]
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
    for target in targets:
        matches = [job for job in jobs if job.get("name", "").startswith("version-compatibility / compatibility (")
                   and job["name"].endswith(" / Candidate wheel (" + target["label"] + ")")]
        require(len(matches) == 1 and successful_step(matches[0], "Run compatibility tests against the candidate wheel")
                and successful_step(matches[0], "Write successful candidate test receipt"),
                "required candidate job did not pass: " + target["label"])
    name = evidence.get("wheel", "")
    require(WHEEL.fullmatch(name) and DIGEST.fullmatch(evidence.get("wheel_sha256", ""))
            and sha256(wheel) == evidence["wheel_sha256"], "candidate wheel digest mismatch")
    return name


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
    required = verify_receipts(targets, receipts, repository=repo, version=version,
        source_sha=source_sha, wheel_name=wheel.name, wheel_sha256=digest, event=event,
        run_url=f"https://github.com/{owner}/actions/runs/{run_id}")
    require(all(SHA.fullmatch(x) for x in (source_sha, tree, ref)), "invalid candidate commit identity")
    args.output.write_text(json.dumps(dict(schema_version=1, stage="release-candidate",
        source_repository=repo, source_sha=source_sha, source_tree=tree, devops_ref=ref,
        version=version, wheel=wheel.name, wheel_sha256=digest, run_id=run_id,
        run_attempt=attempt, event=event, baseline_ref=baseline,
        required_stable_refs=os.environ["REQUIRED_STABLE_REFS"].split(), required_targets=required), indent=2) + "\n")


def prepare(args):
    repo = os.environ["GITHUB_REPOSITORY"]
    project = tomllib.loads((args.extension / "pyproject.toml").read_text())["project"]
    version = project["version"]
    require(project["name"] == repo.split("/", 1)[1], "package/repository mismatch")
    tree = git(args.extension, "rev-parse", "HEAD^{tree}")
    require(git(args.tools, "rev-parse", "HEAD") == args.devops_ref, "DevOps tool revision mismatch")
    # Search only recent successful runs of the expected caller. Expired or
    # unmatched evidence is a fail-closed condition, repaired by main's
    # explicit no-publish candidate verification.
    candidates = []
    for event in ("pull_request", "workflow_dispatch"):
        runs = github(f"repos/{repo}/actions/workflows/ci.yml/runs?event={event}&status=success&per_page=100")["workflow_runs"]
        candidates.extend(runs)
    candidates.sort(key=lambda run: run["created_at"], reverse=True)
    for run in candidates:
        # Most CI runs do not contain candidate evidence. Do not inspect runs
        # without the reviewed reusable workflow at this exact tool revision.
        expected = f"{DEVOPS}/.github/workflows/extension-reusable-version-ci.yml@{args.devops_ref}"
        if not any(w.get("path") == expected and w.get("sha") == args.devops_ref
                   for w in run.get("referenced_workflows", [])):
            continue
        rid, attempt = run["id"], run["run_attempt"]
        try:
            ev = json.loads(artifact(repo, rid, f"candidate-release-evidence-{attempt}", "release-candidate.json", MAX_JSON))
            if ev.get("source_tree") != tree or ev.get("version") != version:
                continue
            require(SHA.fullmatch(ev.get("source_sha", "")), "invalid evidence source SHA")
            source_tree = github(f"repos/{repo}/git/commits/{ev['source_sha']}")["tree"]["sha"]
            name = ev.get("wheel", "")
            require(WHEEL.fullmatch(name), "invalid candidate wheel name")
            wheel = artifact(repo, rid, f"version-candidate-wheel-{attempt}", name, MAX_WHEEL)
            refs = ev.get("required_stable_refs", [])
            require(isinstance(refs, list) and all(re.fullmatch(r"v\d+\.\d+\.\d+", ref) for ref in refs),
                    "invalid required stable policy")
            required_hosts = {resolve(ref, lambda path: github("repos/bytedance/deer-flow" + path))
                              for ref in [ev["baseline_ref"], *refs]}
            jobs = list(pages(f"repos/{repo}/actions/runs/{rid}/attempts/{attempt}/jobs", "jobs"))
            name = validate_candidate(ev, run, jobs, repository=repo, version=version,
                tree=tree, source_tree=source_tree, devops_ref=args.devops_ref, wheel=wheel,
                required_hosts=required_hosts)
            args.output.mkdir(parents=True, exist_ok=True)
            require(not (args.output / name).exists(), "release wheel already exists")
            (args.output / name).write_bytes(wheel)
            print(f"Reusing exact verified candidate wheel from {repo}/actions/runs/{rid} attempt {attempt}.")
            return
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
            print(f"Candidate run {rid} not eligible: {type(error).__name__}: {error}", file=sys.stderr)
    raise ValueError("No matching trusted candidate evidence. Run Extension CI on main with verify_release_candidate=true, then retry release.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--wheels", type=Path, required=True)
    s.add_argument("--receipts", type=Path, required=True)
    s.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--extension", type=Path, required=True)
    p.add_argument("--tools", type=Path, required=True)
    p.add_argument("--devops-ref", required=True)
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        (seal if args.command == "seal" else prepare)(args)
    except (ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Release candidate verification failed: {error}\n")


if __name__ == "__main__":
    main()
