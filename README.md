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
After reviewing a proposal, maintainers add the `extension` label upstream.
Every poll checks all open issues with that label, regardless of age or
title. The Repository hosting answer must be exactly “Yes, I would like a
repository under deer-flow”. No upstream workflow or secret is required.

Each matching proposal without a Terraform declaration runs in a separate
checkout. Both scheduled and manual polls recheck the label and open state before generation.
Maintainers can still dispatch `Track upstream extension proposals` on
`main` with an `issue` number manually, bypassing the label and state checks.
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

### Release compatibility gate

Newly seeded release callers build distributions once and upload the immutable
`distributions` artifact. Before publishing, they resolve the configured
`host_ref` and the latest formal DeerFlow release to exact commit SHAs. The
configured baseline remains required; a different latest stable commit is an
additional non-blocking discovery target until the extension explicitly adopts
it. Identical commits are tested only once. This allows a dev-only extension
with a reviewed pinned snapshot to continue releasing while checking new stable
hosts rather than silently claiming compatibility with them.

Each matrix job checks, installs and tests the same built wheel against the
locked host, without rebuilding it. Tests run in a separate staging directory
using installed wheel package files, as in Registry's compatibility CI. Only
successful tests produce a `compatibility-<target>` artifact with the package
version, exact host commit and version, API version, wheel SHA-256 and CI run.
A failed required target blocks the PyPI publish job; an optional failure never
produces a successful compatibility receipt. PyPI and GitHub Release download
the same original distributions after the required verification succeeds.

Existing extension repositories pin their caller workflow to a reviewed DevOps
commit and are not changed by this template update. Migrate their release
caller in a reviewed PR. The ordinary PR CI and weekly current-main check retain
their existing behavior, including extension-specific integration jobs. The
receipt is a basis for a future, separately authorized Registry PR automation;
this change does not grant cross-repository write permissions or modify Registry.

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

## External extension proposal scheduler

See [Cloudflare scheduler](scheduler/README.md) for the optional ten-minute
Cron integration, dry-run setup, and operational safeguards. The existing
GitHub Actions schedule remains the fallback.
