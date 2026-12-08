# Extension repository automation pilot

`deer-flow-devops` manages repository settings and reusable CI. Each extension
owns its source and releases. The first managed repository is
`deerflow-extension-report-sections`.

## Provision

1. Configure an organization GitHub App and remote Terraform state in a protected
   environment. Run `terraform -chdir=terraform init` and
   `terraform -chdir=terraform plan` for review. Edit the GitHub logins in
   `terraform/report-sections.tf` to change the maintainer list.
2. Apply only after review. Terraform initializes the repository and grants the
   maintainer team access. It does not force-push extension source.
3. Run the protected `seed-report-sections` workflow with a reviewed DeerFlow
   commit SHA. It opens an import PR containing the extension and both caller
   workflows. The source checkout remains the historical record of commits.
4. Configure a PyPI Trusted Publisher for the repository and its `release`
   environment before pushing a release tag. Preserve the distribution name
   `deerflow-extension-report-sections`.

The provisioning App needs organization repository administration plus contents
and pull request write access to the new repository. The protected workflow
holds its private key; extension PRs receive no provisioning credentials.

The seed script pins reusable workflow calls to the commit of this DevOps
checkout. The seed workflow's `source_ref` separately selects the DeerFlow
commit to import.
The extension CI checks the wheel and runs the host integration suite at a pinned
DeerFlow ref. A scheduled call tests against `main` to find future breakage.
