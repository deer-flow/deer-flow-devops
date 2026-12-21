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

The `Track upstream extension proposals` workflow opens one draft
provisioning pull request per proposal. `scripts/draft_extension_pr.py`
takes an upstream `bytedance/deer-flow` issue number, keeps only proposals
whose Repository hosting answer names the deer-flow organization, skips
proposals that any terraform declaration, issue or pull request here
already references, and otherwise runs `provision_extension.py` with
provisional defaults — the proposal author as outside collaborator, the
latest DeerFlow release as host ref, the source default branch head as an
unapproved source commit — and opens a draft pull request whose checklist
states every default for reviewer correction.

An upstream relay workflow dispatches this workflow with the proposal
number whenever a new issue there carries the `extension` label or an
`[extension]` title. Dispatch it manually with an issue number, or
preview locally:

```sh
python3 scripts/draft_extension_pr.py --issue 9210 \
  --maintainer zhfeng --dry-run
```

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
