"""Include the upstream MIT notice in an explicitly opted-in import."""

import json
import re
import sys
import tomllib
from pathlib import Path

pyproject = Path("pyproject.toml")
if pyproject.is_symlink():
    raise SystemExit("Expected a regular pyproject.toml")
source = pyproject.read_text(encoding="utf-8")
project = tomllib.loads(source)["project"]
if project.get("license") != "MIT":
    raise SystemExit("license: MIT requires the source project to declare license = \"MIT\"")

license_path = Path("LICENSE")
if license_path.is_symlink() or (license_path.exists() and not license_path.is_file()):
    raise SystemExit("Expected LICENSE to be a regular file")

entries = project.get("license-files")
if entries is None:
    # Let the build backend retain its default license file discovery.
    updated = source
elif "LICENSE" in entries:
    updated = source
else:
    project_header = re.search(r"^\s*\[project\][ \t]*(?:#.*)?$", source, re.MULTILINE)
    if not project_header:
        raise SystemExit("Cannot find the [project] table to update license-files")
    start = project_header.end()
    next_table = re.search(r"^[ \t]*\[", source[start:], re.MULTILINE)
    end = start + next_table.start() if next_table else len(source)
    table, count = re.subn(
        r'^([ \t]*license-files[ \t]*=[ \t]*\[)',
        lambda match: match[1] + json.dumps("LICENSE") + (", " if entries else ""),
        source[start:end],
        count=1,
        flags=re.MULTILINE,
    )
    updated = source[:start] + table + source[end:]
    expected = tomllib.loads(source)
    expected["project"]["license-files"] = ["LICENSE", *entries]
    if count != 1 or tomllib.loads(updated) != expected:
        raise SystemExit("Update project.license-files to include LICENSE before seeding")

if not license_path.exists():
    notice = Path(sys.argv[1]).read_bytes()
    if not notice.startswith(b"MIT License\n"):
        raise SystemExit("Expected the pinned DeerFlow source to contain its MIT license")
    license_path.write_bytes(notice)
if updated != source:
    pyproject.write_text(updated, encoding="utf-8")
