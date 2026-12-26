#!/usr/bin/env bash
# Exercise the current installed viewer. Future Replay tests belong to the extension.
set -euo pipefail
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
# Keep browser-only dependencies out of the locked host environment and receipt.
uv pip install --python "$DEERFLOW_PYTHON" --target "$scratch/deps" playwright==1.66.1
export PYTHONPATH="$scratch/deps:$DEERFLOW_HOST_DIR/backend"
export PLAYWRIGHT_BROWSERS_PATH="$scratch/browsers"
"$DEERFLOW_PYTHON" -m playwright install --with-deps chromium
# The same small valid PNG fixture as tests/parse.test.mjs.
"$DEERFLOW_PYTHON" - "$scratch/plot.png" <<'PY'
import base64
from pathlib import Path
import sys
Path(sys.argv[1]).write_bytes(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2P4//8/AwAI/AL+KDvMbAAAAABJRU5ErkJggg=="
))
PY
"$DEERFLOW_PYTHON" "$DEERFLOW_EXTENSION_SOURCE/tests/browser.py" "$scratch/plot.png"
