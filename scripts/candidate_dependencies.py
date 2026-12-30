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



def candidate_api_applicable(wheel: Path, *, package: str, candidate_version: str,
                             host_api: str, required: bool) -> bool:
    """Only an explicit API version mismatch may make an advisory host inapplicable.

    Missing or malformed metadata is still an error; compatible targets still
    go through the host's full packaging check and real installation/tests.
    """
    from email.parser import Parser
    from pathlib import PurePosixPath, PureWindowsPath
    from zipfile import ZipFile

    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import Version

    with ZipFile(wheel) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or any(
            PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive
            or ".." in PurePosixPath(name).parts or "\\" in name for name in names
        ):
            raise ValueError("Invalid or duplicate wheel paths")
        metadata_paths = [name for name in names if name.endswith(".dist-info/METADATA")]
        if len(metadata_paths) != 1 or archive.getinfo(metadata_paths[0]).file_size > 1024 * 1024:
            raise ValueError("Expected one bounded wheel METADATA")
        metadata = Parser().parsestr(archive.read(metadata_paths[0]).decode("utf-8"))
    if (metadata.defects or len(metadata.get_all("Name", [])) != 1
            or len(metadata.get_all("Version", [])) != 1
            or canonicalize_name(metadata["Name"]) != canonicalize_name(package)
            or Version(metadata["Version"]) != Version(candidate_version)):
        raise ValueError("Candidate wheel METADATA identity mismatch")

    requirements = [Requirement(value) for value in metadata.get_all("Requires-Dist", [])]
    api = [req for req in requirements
           if canonicalize_name(req.name) == "deerflow-extension-api"
           and (req.marker is None or req.marker.evaluate({"extra": ""}))]
    if not api:
        raise ValueError("Candidate wheel must declare an active deerflow-extension-api dependency")
    version = Version(str(host_api))
    if all(version in req.specifier for req in api):
        return True
    if required or any(req.url for req in api):
        raise ValueError(f"Candidate API requirement excludes required host or has ambiguous URL metadata ({version})")
    return False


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
