"""Read a reviewed, single-source extension host policy."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import tomllib

SHA = re.compile(r"[0-9a-f]{40}")
STABLE = re.compile(r"v\d+\.\d+\.\d+")


@dataclass(frozen=True)
class HostPolicy:
    host_ref: str
    required_stable_refs: tuple[str, ...]

    @property
    def registry_claims(self):
        baseline = ("dev:" + self.host_ref if SHA.fullmatch(self.host_ref)
                    else "current-main" if self.host_ref == "main" else self.host_ref[1:])
        return list(dict.fromkeys([baseline, *(ref[1:] for ref in self.required_stable_refs)]))


def read_policy(path: Path) -> HostPolicy:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4096:
        raise ValueError("Missing or invalid reviewed host policy")
    data = tomllib.loads(path.read_text())
    if set(data) != {"host_ref", "required_stable_refs"}:
        raise ValueError("Expected host_ref and required_stable_refs only")
    return policy_from_values(data["host_ref"], data["required_stable_refs"])


def policy_from_values(baseline, stable):
    if not isinstance(baseline, str) or not (SHA.fullmatch(baseline) or STABLE.fullmatch(baseline) or baseline == "main"):
        raise ValueError("host_ref must be a formal tag, full development commit, or explicit main")
    if (not isinstance(stable, list) or len(stable) > 9
            or any(not isinstance(ref, str) or not STABLE.fullmatch(ref) for ref in stable)
            or len(stable) != len(set(stable))):
        raise ValueError("required_stable_refs must contain up to nine unique formal tags")
    return HostPolicy(baseline, tuple(stable))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    policy = read_policy(args.path)
    print("host_ref=" + policy.host_ref)
    print("required_stable_refs=" + " ".join(policy.required_stable_refs))
    print("required_hosts=" + json.dumps(policy.registry_claims, separators=(",", ":")))


if __name__ == "__main__":
    main()
