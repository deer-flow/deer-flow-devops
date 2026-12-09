"""Read a reviewed extension manifest and emit GitHub Actions outputs."""

import json
import re
import sys
from pathlib import Path, PurePosixPath

extension_id = sys.argv[1]
if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", extension_id):
    raise SystemExit("Invalid extension ID")
manifest = json.loads((Path("extensions") / f"{extension_id}.json").read_text())
source = manifest.get("source")
template = manifest.get("template")
if ("source" in manifest) == ("template" in manifest):
    raise SystemExit("Specify exactly one of source or template")
repository = manifest["repository"]
if repository != f"deerflow-extension-{extension_id}":
    raise SystemExit("Repository name does not match the extension ID")


def relative_path(value):
    path = PurePosixPath(value)
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", value) or path.is_absolute() or ".." in path.parts:
        raise SystemExit(f"Invalid repository path: {value!r}")
    return str(path)


if not re.fullmatch(r"[A-Za-z0-9._/-]+", manifest["host_ref"]):
    raise SystemExit("Invalid DeerFlow host ref")

license_option = manifest.get("license", "")
legacy = manifest.get("legacy_host_test")
if "source" in manifest:
    if not isinstance(source, dict):
        raise SystemExit("source must be an object")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source["repository"]):
        raise SystemExit("Source repository must use owner/name")
    if not re.fullmatch(r"[0-9a-f]{40}", source["ref"]):
        raise SystemExit("Source ref must be a full commit SHA")
    if license_option not in ("", "MIT"):
        raise SystemExit("Upstream imports support license MIT or an omitted license")
    if license_option == "MIT" and source["repository"] != "bytedance/deer-flow":
        raise SystemExit("Only DeerFlow upstream imports can inherit the root MIT notice")
else:
    if template != "python" or license_option not in ("MIT", "Apache-2.0"):
        raise SystemExit("Use template python with license MIT or Apache-2.0")
    if "legacy_host_test" in manifest:
        raise SystemExit("legacy_host_test requires source")
    holder = manifest.get("copyright_holder")
    year = manifest.get("copyright_year")
    if not isinstance(holder, str) or not holder.strip() or not holder.isprintable():
        raise SystemExit("Provide a printable copyright_holder")
    if type(year) is not int or not 1900 <= year <= 9999:
        raise SystemExit("Provide a four-digit copyright_year")
outputs = {
    "repository": repository,
    "license": license_option,
    "template": template or "",
    "source_repository": source["repository"] if source else "",
    "source_ref": source["ref"] if source else "",
    "source_path": relative_path(source.get("path", ".")) if source else "",
    "host_ref": manifest["host_ref"],
    "legacy_test_path": relative_path(legacy["path"]) if legacy else "",
    "legacy_test_source": relative_path(legacy["source_path"]) if legacy else "",
}
for key, value in outputs.items():
    print(f"{key}={value}")
