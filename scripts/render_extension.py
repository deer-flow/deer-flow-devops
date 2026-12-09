"""Render a new Python extension from a validated Seed manifest."""

import json
import sys
from pathlib import Path

manifest_path = Path(sys.argv[1])
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
templates = Path(__file__).resolve().parents[1] / "template" / "licenses"
name = manifest["repository"]
extension_id = manifest_path.stem
module = name.replace("-", "_")
license_id = manifest["license"]
holder = manifest["copyright_holder"]
year = manifest["copyright_year"]
notice = f"Copyright (c) {year} {holder}"
license_text = (templates / f"{license_id}.txt").read_text(encoding="utf-8")
if license_id == "MIT":
    license_text = license_text.replace(
        "Copyright (c) <year> <copyright holders>", notice
    )
Path("LICENSE").write_text(license_text, encoding="utf-8")

Path("pyproject.toml").write_text(
    f"""[project]
name = "{name}"
version = "0.1.0"
description = "A DeerFlow extension"
readme = "README.md"
requires-python = ">=3.12"
license = "{license_id}"
license-files = ["LICENSE"]
dependencies = ["deerflow-extension-api>=0.2,<0.3"]

[project.entry-points."deerflow.extensions"]
{extension_id} = "{module}:install"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["{module}"]
""",
    encoding="utf-8",
)
Path("README.md").write_text(
    f"# {name}\n\nA DeerFlow extension starter. Implement contributions in "
    f"`{module}:install`.\n\nRun `python -m pytest tests -q` in a DeerFlow test "
    "environment with this checkout on the Python path.\n",
    encoding="utf-8",
)

package = Path(module)
package.mkdir()
(package / "__init__.py").write_text(
    f'# {notice}\n# SPDX-License-Identifier: {license_id}\n\n'
    'from deerflow_extension_api import extension\n\n\n'
    f'@extension(api="0.2.0", name="{extension_id}")\n'
    'def install(registry, config):\n'
    '    """Register this extension\'s contributions."""\n',
    encoding="utf-8",
)
Path("tests").mkdir()
Path("tests/test_registration.py").write_text(
    f"from {module} import install\n\n\n"
    "def test_starter_installs_without_contributions():\n"
    "    assert install(object(), {}) is None\n",
    encoding="utf-8",
)
