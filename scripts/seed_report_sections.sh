#!/usr/bin/env bash
set -euo pipefail

# Run from a trusted governance checkout with a checked-out DeerFlow source ref.
source_checkout="${1:?DeerFlow checkout required}"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
devops_commit="$(git -C "$script_dir/.." rev-parse HEAD)"
target_repo="deer-flow/deerflow-extension-report-sections"
branch="bootstrap/report-sections"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

test -d "$source_checkout/examples/deerflow-extension-report-sections"
gh auth setup-git
gh repo clone "$target_repo" "$scratch/repository" -- --quiet
cd "$scratch/repository"
if [[ -e pyproject.toml || -e deerflow_extension_report_sections ]]; then
    printf '%s\n' 'Report sections already exists on the target default branch.'
    exit 0
fi
if git ls-remote --exit-code --heads origin "refs/heads/$branch" >/dev/null; then
    printf '%s\n' "Import branch $branch already exists. Review it before retrying."
    exit 0
else
    status=$?
    if [[ "$status" != 2 ]]; then
        exit "$status"
    fi
fi
git switch -c "$branch"
git config user.name 'DeerFlow Extension Provisioner'
git config user.email 'extension-provisioner@users.noreply.github.com'
rm -f README.md
git -C "$source_checkout" archive HEAD:examples/deerflow-extension-report-sections | tar -x -C .
python3 - <<'PY'
import json
from pathlib import Path

readme = Path('README.md')
copy = readme.read_text()
copy = copy.replace('[existing-example guide](../README.md)', '[extension guide](https://github.com/bytedance/deer-flow/blob/main/examples/README.md)')
copy = copy.replace('../examples/deerflow-extension-report-sections', 'deerflow-extension-report-sections==0.1.0')
readme.write_text(copy)
documentation = Path('deerflow_extension_report_sections/deerflow-extension.json')
if documentation.is_file():
    data = json.loads(documentation.read_text())
    data['docs_url'] = 'https://github.com/deer-flow/deerflow-extension-report-sections#readme'
    documentation.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
PY
mkdir -p tests
git -C "$source_checkout" show HEAD:backend/tests/test_report_sections_extension.py > tests/test_report_sections_extension.py
python3 - <<'PY'
from pathlib import Path

suite = Path('tests/test_report_sections_extension.py')
source = suite.read_text()
original = 'Path(__file__).resolve().parents[2] / "examples/deerflow-extension-report-sections"'
if original not in source:
    raise SystemExit('The source ref must contain the bundled report-sections test suite')
suite.write_text(source.replace(original, 'Path(__file__).resolve().parents[1]'))
PY
mkdir -p .github/workflows
cp "$script_dir/../template/extension-ci.yml" .github/workflows/ci.yml
cp "$script_dir/../template/extension-release.yml" .github/workflows/release.yml
python3 - "$devops_commit" <<'PY'
import sys
from pathlib import Path

for path in (Path('.github/workflows/ci.yml'), Path('.github/workflows/release.yml')):
    copy = path.read_text()
    assert '@PINNED_DEVOPS_COMMIT' in copy
    path.write_text(copy.replace('@PINNED_DEVOPS_COMMIT', '@' + sys.argv[1]))
PY
git add -A
git commit -m "Import report sections extension and automation"
git push -u origin "$branch"
gh pr create --draft --repo "$target_repo" --base main --head "$branch" --title "Import report sections extension" --body "Pilot import from bytedance/deer-flow. Review the source, CI workflow and release settings before merging."
