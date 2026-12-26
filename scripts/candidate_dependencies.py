"""Capture installed dependency changes from the locked host environment."""
from __future__ import annotations

import argparse
from importlib.metadata import distributions
import json
from pathlib import Path
import re


def snapshot():
    packages = {}
    for dist in distributions():
        name = re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()
        version = dist.version
        if name in packages and packages[name] != version:
            raise ValueError(f"Conflicting installed metadata for {name}")
        packages[name] = version
    return packages


def dependency_delta(before, after):
    return {name: {"before": before.get(name), "after": after.get(name)}
            for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    current = snapshot()
    result = dependency_delta(json.loads(args.before.read_text()), current) if args.before else current
    args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
