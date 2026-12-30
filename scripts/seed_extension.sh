#!/usr/bin/env bash
set -euo pipefail

source_checkout="${1:?Source checkout required}"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target_repo="deer-flow/${REPOSITORY:?Repository required}"
branch="bootstrap/import-source"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

gh auth setup-git
gh repo clone "$target_repo" "$scratch/repository" -- --quiet
cd "$scratch/repository"
if [[ "$(git ls-files)" != README.md ]]; then
    printf '%s\n' 'Target must contain only the initial README. Skipping import.'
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

# Terraform may have provisioned this repository before the Seed deployment.
# Honor the live rule, not the current generator template's assumption.
required_gate="$(python3 "$script_dir/select_seed_gate.py" "$target_repo")"
git switch -c "$branch"
git config user.name 'DeerFlow Extension Provisioner'
git config user.email 'extension-provisioner@users.noreply.github.com'
if [[ "${EXTENSION_TEMPLATE:-}" == python ]]; then
    python3 "$script_dir/render_extension.py" "$script_dir/../extensions/$EXTENSION_ID.json"
elif [[ "$SOURCE_PATH" == . ]]; then
    git -C "$source_checkout" archive HEAD | tar -x -C .
else
    git -C "$source_checkout" archive "HEAD:$SOURCE_PATH" | tar -x -C .
fi
test -f pyproject.toml

if [[ -z "${EXTENSION_TEMPLATE:-}" && "${EXTENSION_LICENSE:-}" == MIT ]]; then
    git -C "$source_checkout" show HEAD:LICENSE > "$scratch/upstream-license"
    python3 "$script_dir/include_mit_license.py" "$scratch/upstream-license"
fi

if [[ -n "$LEGACY_TEST_PATH" ]]; then
    mkdir -p tests
    suite="tests/${LEGACY_TEST_PATH##*/}"
    git -C "$source_checkout" show "HEAD:$LEGACY_TEST_PATH" > "$suite"
    python3 - "$suite" "$LEGACY_TEST_SOURCE" <<'PY'
import sys
from pathlib import Path

suite = Path(sys.argv[1])
source = suite.read_text()
original = f'Path(__file__).resolve().parents[2] / "{sys.argv[2]}"'
if original not in source:
    raise SystemExit("Legacy test suite does not match the expected source layout")
suite.write_text(source.replace(original, 'Path(__file__).resolve().parents[1]'))
PY
fi

# Never follow imported symlinks into paths that the Seed owns.
for directory in .github .github/workflows; do
    if [[ -L "$directory" ]]; then
        echo "Source already provides symlink $directory; review before importing."
        exit 1
    fi
done
mkdir -p .github/workflows
policy=".github/deerflow-compatibility.toml"
if [[ -e "$policy" || -L "$policy" ]]; then
    echo "Source already provides $policy; review the host declaration before importing."
    exit 1
fi
sed -e "s#host_ref = \"v2.2.0\"#host_ref = \"$HOST_REF\"#g" \
    "$script_dir/../template/extension-host-policy.toml" > "$policy"
python3 "$script_dir/host_policy.py" "$policy"
for workflow in ci release; do
    destination=".github/workflows/$workflow.yml"
    if [[ -e "$destination" || -L "$destination" ]]; then
        echo "Source already provides $destination"
        exit 1
    fi
    cp "$script_dir/../template/extension-$workflow-channel-v1.yml" "$destination"
    if [[ "$workflow" == ci ]]; then
        # For previously provisioned repos, keep exactly the old check name
        # without changing their active rules or introducing a duplicate job.
        if [[ "$required_gate" == 'compatible-release / integration' ]]; then
            sed 's#^    name: extension-required$#    name: compatible-release / integration#' \
                "$destination" > "$scratch/legacy-ci.yml"
            mv "$scratch/legacy-ci.yml" "$destination"
        fi
        grep -Fxq "    name: $required_gate" "$destination"
    fi
done

if [[ -e .github/CODEOWNERS || -L .github/CODEOWNERS ]]; then
    echo "Source already provides .github/CODEOWNERS"
    exit 1
fi
printf '* %s\n' "${CODEOWNERS:?Code owners required}" > .github/CODEOWNERS
git add -A
if [[ "${EXTENSION_TEMPLATE:-}" == python ]]; then
    title="Initialize extension repository"
else
    title="Import extension source"
fi
git commit -m "$title"
# Fail closed if a rule was changed while the source and caller were rendered.
if [[ "$(python3 "$script_dir/select_seed_gate.py" "$target_repo")" != "$required_gate" ]]; then
    echo "Required CI check changed during Seed; review the target rules and retry." >&2
    exit 1
fi
git push -u origin "$branch"
gh pr create --draft --repo "$target_repo" --base main --head "$branch" \
    --title "$title" --body 'Review the extension source, integration checks, license, code owners and release configuration.'
