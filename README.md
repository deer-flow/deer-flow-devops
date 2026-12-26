# Extension repository automation pilot

`deer-flow-devops` manages repository settings and reusable CI. Each extension
owns its source and releases. The first managed repository is
`deerflow-extension-report-sections`.

## Generate an extension PR

After the community agrees on hosting in an upstream Extension Proposal,
run the generator on a branch in this repository. For an import, set
`SOURCE_SHA` to the full commit agreed with the author. Choose a DeerFlow
ref compatible with the extension. For example:

```sh
python3 scripts/provision_extension.py --issue 9155 \
  --maintainer zhfeng --collaborator rangeegnar \
  --source-ref "${SOURCE_SHA:?Set the approved source commit}" \
  --host-ref v2.2.0 --dry-run
```

With `--issue`, the GitHub CLI reads the proposal number or URL from
`bytedance/deer-flow`. Check the inferred package ID, description and source
repository. Override them with a positional ID, `--description` and
`--source owner/repo`. Use `--source-path` for a subdirectory (default `.`).
Third-party imports keep their own license files.

For a new project, provide the details directly or use a proposal with
`--template python`:

```sh
python3 scripts/provision_extension.py my-extension \
  --description "My DeerFlow extension" --maintainer alice \
  --template python --license Apache-2.0 --copyright-holder "Example Org" \
  --host-ref v2.2.0 --dry-run
```

Repeat `--maintainer` for organization team maintainers and `--collaborator`
for outside collaborators with repository Maintain access. Remove `--dry-run`
to create `terraform/<id>.tf` and `extensions/<id>.json`. Existing files are
protected. Review both files and open a PR linking the upstream proposal.
The generator validates the manifest locally. Verify the source commit and
host ref before merging.

## Track upstream extension proposals

`Poll upstream extension proposals` runs at minute 17 of each hour.
To run the same poll immediately, select **Run workflow** on `main` in
GitHub Actions. No inputs are required. This can create draft PRs.
The upstream `extension` label classifies extension-related issues; it is
not a provisioning approval. After confirming community agreement and the
proposal details, maintainers explicitly add `extension:provision-approved`
upstream. Every poll checks all open issues with this approval label, regardless
of age or title. The Repository hosting answer must be exactly “Yes, I would
like a repository under deer-flow”. No upstream workflow or secret is required.
The approval label is an explicit maintainer signal, not a separate GitHub
permission boundary; the generated draft still needs human review before merge.

Each matching proposal without a Terraform declaration runs in a separate
checkout. Both scheduled and manual polls recheck the approval label and open state before generation.
Maintainers can still dispatch `Track upstream extension proposals` on
`main` with an `issue` number manually, bypassing the approval label and state checks.
Existing Terraform declarations and downstream issues or PRs referencing
the proposal URL prevent duplicate drafts.

Grant the provisioning GitHub App access to `deer-flow-devops`. The job
uses `PROVISIONING_APP_ID` and `PROVISIONING_APP_PRIVATE_KEY` from the
`provisioning` environment to issue a temporary token scoped to this
repository with Contents and Pull requests write access.

Review the proposed access for the author, the latest host release and the
source repository's default branch commit before merging. Without a matching
repository URL the draft uses the Python starter with MIT licensing. The
`Repository description` proposal field is used verbatim (after trimming
surrounding whitespace) and must be 1–350 printable characters on a single
line. If explicitly provided but invalid, generation fails instead of silently
truncating it. Older proposals without the field still use the
`Description and use case` text, with the existing 350-character truncation
for automatic drafts. Manual generation can still override it with
`--description`. Preview an existing proposal:

```sh
python3 scripts/provision_extension.py --issue 9210 \
  --dry-run --force
```

Run `python3 scripts/provision_extension.py --issue NUMBER` from a clean
main checkout to push a branch to origin and open a draft PR. The default
maintainer is `zhfeng`. Include `--draft` when overriding `--maintainer`
or `--host-ref`. Without it, supplying those options retains manual file
generation. Only previews accept `--force` to bypass duplicate checks.

## Provision

1. Configure an organization GitHub App and remote Terraform state in a protected
   environment. Run `terraform -chdir=terraform init` and
   `terraform -chdir=terraform plan` for review. Edit the GitHub logins in
   `terraform/report-sections.tf` to change the maintainer list.
2. Apply only after review. Terraform initializes the repository and grants the
   maintainer team access. It does not force-push extension source.
3. Run the protected `Seed extension repository` workflow with an extension ID.
   The workflow reads a reviewed declaration from `extensions/<id>.json`. It opens an import PR containing the extension, both caller
   workflows and a `.github/CODEOWNERS` file. The CODEOWNERS entries come from
   `terraform/<id>.tf`: the maintainer team, its maintainers and any outside
   collaborators. The source checkout remains the historical record of commits.
4. Configure a PyPI Trusted Publisher for the repository and its `release`
   environment before pushing a release tag. Preserve the distribution name
   `deerflow-extension-report-sections`.

The provisioning App needs organization repository administration plus contents
and pull request write access to the new repository. The protected workflow
holds its private key; extension PRs receive no provisioning credentials.

The seed script pins reusable workflow calls to the commit of this DevOps
checkout. The manifest pins the source repository, commit and directory separately.
The extension CI checks the wheel and runs the host integration suite at a pinned
DeerFlow ref. A scheduled call tests against `main` to find future breakage.

### Compatibility before a version release

The normal integration job still tests every PR against the extension's reviewed
baseline. The scheduled/manual current-main job continues to discover upstream
changes. On pull requests, a separate `version-compatibility` job compares
`project.version` in `pyproject.toml` at the PR base and the candidate merge
commit. It includes the first version when the base has no package metadata.
Unchanged versions skip the additional matrix, even if other metadata changed.

For a version change, the matrix resolves the extension's baseline, the latest
formal DeerFlow release and upstream main to immutable commit SHAs. Targets
with identical commits run once; their labels and required status are combined.
The baseline is required within the workflow. The final stable check name
`version-compatibility / version-policy` is suitable for required status-check
configuration; it succeeds for unchanged versions, and fails if candidate
planning/build or required compatibility checks fail. Do not require dynamic
matrix job names or informational checks. A latest stable host not explicitly supported and
latest main are informational: failures are visible in each target job and
summary but do not block a dev-only extension's version PR. Maintainers can
declare additional required stable host tags via the space-separated
`required_stable_refs` input. Do so only when committing to support that host;
a prior compatibility receipt is not a support policy.

The candidate source distribution and wheel are built together by `uv build`
(the wheel is built from the sdist). The same wheel is installed on each locked
host. Successful checks upload an attempt-scoped `candidate-compatibility`
receipt containing source SHA, version, host SHA/version/API, wheel checksum
and CI run. Failed optional targets do not produce successful receipts. This
is **candidate evidence**, not independent evidence for Registry admission.

### Verify and publish the reviewed candidate

PR runs provide early compatibility feedback but their artifacts are **never**
promoted to PyPI, even if their tree matches the merged commit. A version-change
push to main also produces the two candidate artifacts and the sealed evidence.
A maintainer can pre-verify main via `verify_release_candidate=true`, but this
is optional. The candidate builds and tests use read-only permissions.

The required candidate policy seals an attempt-scoped `candidate-release-evidence`
artifact after verifying every required receipt for the exact wheel. It records
both SHA-256 digests, source repository, commit and Git tree, version, pinned
DevOps workflow revision, explicit required host policy and run attempt. The
sdist is the input to the tested wheel build, not itself a separately installed
integration target.

**Normal release:** a maintainer still pushes the version tag on main. The tag
workflow first checks ancestry and package/version identity. It searches only
successful, same-repository main push/manual Extension CI runs, verifies their
actual GitHub run/job metadata, pinned workflow identity, actual commit/tree,
required host policy from the trusted tag caller (not from candidate metadata),
and both distribution hashes. If valid, the exact pair is promoted unchanged.
If no trustworthy pair is available (including missing/expired artifacts,
changed tree or host policy), the tag automatically invokes the same candidate
build and required compatibility matrix on the reviewed tagged commit, with
read-only permissions. For example, tagging immediately after merging may use
this fallback because the main check is not yet complete. A real preflight or
test failure blocks the release; unexpected API errors fail closed.

A separate job checks the sealed fallback evidence against the tag and attempt,
then uploads only the verified wheel and sdist. The isolated PyPI Trusted
Publishing job downloads these assets and uses OIDC (and publisher attestations)
without checking out or executing extension code. GitHub Release uses the same
artifact, without rebuilding it. If the full candidate attempt fails, rerun the
whole workflow to keep all evidence together, rather than mixing attempts.
If PyPI succeeded but the GitHub Release failed, recover only the GitHub Release
from the verified assets; do not republish the same version.

Previously seeded repositories keep their original workflow until a reviewed
migration adopts the new pinned DevOps revision and identical required host
policy in CI and release. Protect main, release tags, and the publishing
workflow itself; the release job trusts the reviewed source and the trusted
publisher configuration. Registry independently verifies the actual PyPI
wheel and retains human admission review. No registry admission checks are
removed by this change.


#### Migrating an existing extension

Previously generated callers use an immutable DevOps commit. The new jobs
require a reviewed PR in each existing extension repo; merging DevOps alone
does not change those callers. Extend the existing `.github/workflows/ci.yml`
job list (preserving its extension-specific service/browser checks):

```yaml
  version-compatibility:
    if: github.event_name == 'pull_request' || (github.event_name == 'push' && github.ref == 'refs/heads/main')
    uses: deer-flow/deer-flow-devops/.github/workflows/extension-reusable-version-ci.yml@<reviewed-devops-commit>
    with:
      host_ref: <existing-reviewed-host-ref>
      devops_ref: <reviewed-devops-commit>
      # required_stable_refs: 'v2.2.0 v2.3.0' # only explicitly supported stable tags
```

Use the same full reviewed DevOps commit for the workflow and planner checkout.
Once the new PR check is in place and verified, adapt the existing release
workflow to the gated template and keep `RELEASE_HOST_REF` and
`RELEASE_REQUIRED_STABLE_REFS` aligned with CI, preserving any extension-specific
packaging/publishing requirements. Do not remove the ordinary compatibility
job or scheduled main check. Candidate results are useful before merging a
version PR; after publishing, the Registry record for the exact version is
opened automatically, as described next.

## Register published releases

`Register published extensions` runs at minute 41 of each hour and opens a
draft pull request in `deer-flow/deer-flow-registry` for every extension
release the Registry does not record yet. Select **Run workflow** on `main` to
check the same work immediately; the `extension` input limits it to one Seed
manifest, and `dry_run` reports the changes without opening anything.

The Registry records one compatibility entry per published version, so
registering a release used to be manual work for the author: open a Registry
pull request, copy the catalog record into `catalog/extensions/<name>.json`,
wait for the published-wheel verification, and merge the result. The
automation finds the newest published wheel on PyPI, writes the catalog
record and opens the draft. The Registry compatibility CI still tests that
published wheel and records the verified hosts in the pull request, and a
maintainer still reviews and merges it.

```sh
python3 scripts/register_extension.py --discover
python3 scripts/register_extension.py --extension trajectory --dry-run
```

A new record uses the extension's packaged `deerflow-extension.json` manifest
when it ships one, so the Registry derives the display name, summary and icon
from the extension itself. Without a manifest the record carries the PyPI
summary and the repository README. An existing record keeps its category,
maintainers and earlier verified hosts; only the new version is added.

The draft mentions individual maintainers from the existing Registry record.
For a first registration (or when no individual is recorded), it uses the
reviewed Terraform/Seed CODEOWNERS declarations instead. It never guesses
from the release publisher, mentions organization teams, assigns review
permissions, or changes catalog maintainer metadata. A dry run previews the
mentions without sending a notification.

Review the category and the maintainers under `support.maintainers` before
merging the draft. Check this package version's `verified_hosts` against the
passing host rows in the bot's Extension Compatibility Report: a successful
overall workflow does not mean every host passed. Leave `requires_deerflow`
unset unless a host version range is explicitly supported.

An organization administrator has to install the provisioning GitHub App on
`deer-flow/deer-flow-registry` once, with Contents and Pull requests write
access. The job then mints a short-lived token scoped to that repository
only, using `PROVISIONING_APP_ID` and `PROVISIONING_APP_PRIVATE_KEY` from the
`provisioning` environment. The job never changes the App installation, and
a dry run only reads.

A version is registered only when the extension published both a GitHub
release and a matching PyPI wheel. The release tag is resolved to an
immutable commit, the documentation manifest is read at that tag rather than
at the default branch, and the pull request records the release, the commit
and the wheel digest.

## Extension seed manifests

Use `extensions/report-sections.json` as an example. Set the destination repository,
a full source commit SHA, the source package directory (`.` for the root), and
`host_ref` for the DeerFlow compatibility check. Include tests under `tests/` in the
source package. The optional `legacy_host_test` mapping migrates a bundled test
that still refers to the host's examples directory. Provision the destination
repository through Terraform and grant the App access before running Seed.

### License for migrated extensions

Set `"license": "MIT"` at the top level of an extension manifest to include the
upstream DeerFlow MIT notice from the root of the pinned source commit. This option applies to `bytedance/deer-flow` source that already declares
`license = "MIT"` in `pyproject.toml`. Seed preserves an existing `LICENSE` and
adds it to an explicit `project.license-files` list while preserving third-party
notices. Leave the manifest field out to import the license files as supplied
by the source repository.

### Start a new extension

Add a manifest alongside its Terraform repository declaration. Use either
`source` to import an existing package or `template` to scaffold a new one.

```json
{
  "repository": "deerflow-extension-my-extension",
  "host_ref": "v2.2.0",
  "template": "python",
  "license": "Apache-2.0",
  "copyright_holder": "Your name or organization",
  "copyright_year": 2026
}
```

The Python starter supports `MIT` and `Apache-2.0`. It generates a package,
entry point, smoke test, README, LICENSE, and the existing CI/release workflows.
It leaves feature implementation to the extension author. Review third-party
notices before adding bundled dependencies.

## Check a provisioning PR

The Terraform checks workflow runs on relevant pull requests to main and
supports manual runs. It checks formatting, initializes providers with the
backend disabled, validates Terraform and exercises the generator in a
temporary runner checkout. A separate job runs the Seed resolver on all
manifests and checks each destination against its matching Terraform file, including
its code owner entries.
Terraform-only repositories can omit the Seed manifest.

From the repository root, use a Python virtual environment and run:

```sh
python3 -m pip install python-hcl2==7.3.1
python3 scripts/check_extensions.py
terraform -chdir=terraform fmt -check -diff -recursive
terraform -chdir=terraform init -backend=false -input=false
terraform -chdir=terraform validate
```

These checks need access to package and provider downloads. HCP Terraform
handles the separate plan and apply stages.

## External extension workflow scheduler

See [Cloudflare scheduler](scheduler/README.md) for the optional configurable
Cron integration, dry-run setup, and operational safeguards. The existing
GitHub Actions schedule remains the fallback.
