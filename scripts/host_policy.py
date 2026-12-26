"""Read a reviewed, single-source extension host policy."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib

SHA = re.compile(r"[0-9a-f]{40}")
STABLE = re.compile(r"v\d+\.\d+\.\d+")


@dataclass(frozen=True)
class HostPolicy:
    host_ref: str
    required_stable_refs: tuple[str, ...]
    release_check: bool = False

    @property
    def registry_claims(self):
        baseline = ("dev:" + self.host_ref if SHA.fullmatch(self.host_ref)
                    else "current-main" if self.host_ref == "main" else self.host_ref[1:])
        return list(dict.fromkeys([baseline, *(ref[1:] for ref in self.required_stable_refs)]))


def read_policy(path: Path) -> HostPolicy:
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > 4096:
        raise ValueError("Missing or invalid reviewed host policy")
    data = tomllib.loads(path.read_text())
    if not {"host_ref", "required_stable_refs"} <= set(data) <= {"host_ref", "required_stable_refs", "release_check"}:
        raise ValueError("Expected host_ref, required_stable_refs and optional release_check")
    policy = policy_from_values(data["host_ref"], data["required_stable_refs"], data.get("release_check", False))
    if policy.release_check:
        release_check_script(path.parent.parent)
    return policy


def policy_from_values(baseline, stable, release_check=False):
    if not isinstance(baseline, str) or not (SHA.fullmatch(baseline) or STABLE.fullmatch(baseline) or baseline == "main"):
        raise ValueError("host_ref must be a formal tag, full development commit, or explicit main")
    if (not isinstance(stable, list) or len(stable) > 9
            or any(not isinstance(ref, str) or not STABLE.fullmatch(ref) for ref in stable)
            or len(stable) != len(set(stable))):
        raise ValueError("required_stable_refs must contain up to nine unique formal tags")
    if type(release_check) is not bool:
        raise ValueError("release_check must be a boolean")
    return HostPolicy(baseline, tuple(stable), release_check)


def release_check_script(extension: Path) -> Path:
    relative = Path(".github/scripts/release-check.sh")
    script = extension / relative
    if (any((extension / parent).is_symlink() for parent in relative.parents if parent != Path("."))
            or script.is_symlink() or not script.is_file()):
        raise ValueError("Declared .github/scripts/release-check.sh is missing or not a regular file")
    return script.resolve()


def run_release_check(extension: Path, host: Path, wheel: Path, python: Path, host_sha: str):
    script = release_check_script(extension)
    if not SHA.fullmatch(host_sha) or not wheel.is_file() or not python.is_file():
        raise ValueError("Invalid release check inputs")
    host = host.resolve()
    python = python.absolute()  # keep the venv executable path, not its symlink target
    env = dict(os.environ)
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
                "ACTIONS_ID_TOKEN_REQUEST_URL", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH"):
        env.pop(key, None)
    env.update(DEERFLOW_HOST_DIR=str(host), DEERFLOW_EXTENSION_SOURCE=str(extension.resolve()),
               DEERFLOW_WHEEL=str(wheel.resolve()), DEERFLOW_PYTHON=str(python),
               DEERFLOW_HOST_SHA=host_sha, PYTHONPATH=str(host / "backend"),
               VIRTUAL_ENV=str(python.parent.parent),
               PATH=str(python.parent) + os.pathsep + env.get("PATH", ""))
    subprocess.run(["bash", "-e", str(script)], cwd=host / "backend", env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--run-release-check", action="store_true")
    parser.add_argument("--host", type=Path)
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--host-sha")
    args = parser.parse_args()
    policy = read_policy(args.path)
    if args.run_release_check:
        if not policy.release_check or None in (args.host, args.wheel, args.python, args.host_sha):
            parser.error("a declared release check and exact installed-wheel inputs are required")
        run_release_check(args.path.parent.parent, args.host, args.wheel, args.python, args.host_sha)
        return
    print("host_ref=" + policy.host_ref)
    print("required_stable_refs=" + " ".join(policy.required_stable_refs))
    print("release_check=" + str(policy.release_check).lower())
    print("required_hosts=" + json.dumps(policy.registry_claims, separators=(",", ":")))


if __name__ == "__main__":
    main()
