"""Read a reviewed extension manifest and emit GitHub Actions outputs."""

import json
import re
import sys
from pathlib import Path, PurePosixPath

extension_id = sys.argv[1]
if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", extension_id):
    raise SystemExit("Invalid extension ID")
manifest = json.loads((Path("extensions") / f"{extension_id}.json").read_text())
source = manifest["source"]
repository = manifest["repository"]
if repository != f"deerflow-extension-{extension_id}":
    raise SystemExit("Repository name does not match the extension ID")


def relative_path(value):
    path = PurePosixPath(value)
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", value) or path.is_absolute() or ".." in path.parts:
        raise SystemExit(f"Invalid repository path: {value!r}")
    return str(path)


if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source["repository"]):
    raise SystemExit("Source repository must use owner/name")
if not re.fullmatch(r"[0-9a-f]{40}", source["ref"]):
    raise SystemExit("Source ref must be a full commit SHA")
if not re.fullmatch(r"[A-Za-z0-9._/-]+", manifest["host_ref"]):
    raise SystemExit("Invalid DeerFlow host ref")

license_option = manifest.get("license", "")
if license_option not in ("", "MIT"):
    raise SystemExit("Unsupported license option; use MIT or omit license")

if license_option == "MIT" and source["repository"] != "bytedance/deer-flow":
    raise SystemExit("The bundled MIT notice is only for DeerFlow upstream source")

legacy = manifest.get("legacy_host_test")
outputs = {
    "repository": repository,
    "license": license_option,
    "source_repository": source["repository"],
    "source_ref": source["ref"],
    "source_path": relative_path(source.get("path", ".")),
    "host_ref": manifest["host_ref"],
    "legacy_test_path": relative_path(legacy["path"]) if legacy else "",
    "legacy_test_source": relative_path(legacy["source_path"]) if legacy else "",
}
for key, value in outputs.items():
    print(f"{key}={value}")
