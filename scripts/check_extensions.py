"""Check each Seed manifest against its Terraform repository declaration."""

import json
import subprocess
import sys
from pathlib import Path

import hcl2


def check_manifest(path):
    subprocess.run(
        [sys.executable, "scripts/resolve_extension.py", path.stem],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    expected = json.loads(path.read_text(encoding="utf-8"))["repository"]
    declaration = Path("terraform") / f"{path.stem}.tf"
    with declaration.open(encoding="utf-8") as stream:
        resources = hcl2.load(stream).get("resource", [])
    names = [
        settings.get("name")
        for resource in resources
        for settings in resource.get("github_repository", {}).values()
    ]
    if names != [expected]:
        raise ValueError(f"{declaration}: expected one github_repository named {expected!r}, found {names}")


def main():
    manifests = sorted(Path("extensions").glob("*.json"))
    failures = 0
    for path in manifests:
        try:
            check_manifest(path)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            failures += 1
    print(f"Checked {len(manifests)} Seed manifests, {failures} failed.")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
