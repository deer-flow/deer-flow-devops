# Central extension CI channel v1 — opt-in pilot

## Goal and design

Ordinary shared fixes should need one DevOps change, not a fleet of extension PRs.
Consumers migrate once to the two opt-in channel templates:

- `template/extension-ci-channel-v1.yml` calls the single read-only
  `extension-channel-ci-v1.yml@ci-v1` entry (job ID `shared-ci`).
  Keep each extension's reviewed host TOML and optional PR advisory setting.
- `template/extension-release-channel-v1.yml` calls read-only
  `extension-channel-release-v1.yml@ci-v1` for exact tag
  validation and candidate reuse/fallback. PyPI OIDC, GitHub Release contents
  write and the terminal publication gate remain in the reviewed caller
  workflow. A separate caller-local read-only verification queries GitHub's
  actual run-attempt workflow metadata and checks the source repo/tag SHA,
  protected main and ci-v1 branch indicators, live release tag commit (including
  annotated tags), absence of any same-name tag,
  ancestry, and exact artifact attempt before enabling publication. No secrets are inherited.
  The shared workflow never publishes.

Nested workflow calls use relative paths, so every job in one top-level
invocation executes the same centrally selected revision. The host-policy job
uses GitHub's `job.workflow_repository` and `job.workflow_sha` to check out
exact helper code, verifies its SHA and passes it to the existing internal
workflows. Do not use `github.workflow_sha` for the shared revision: it refers
to the caller. Never check out the moving channel again mid-run.

Release candidate evidence remains schema v2. The channel gate requires the
actual GitHub run's `referenced_workflows` entry for protected `ci-v1` and
the nested version/candidate jobs at the **same actual SHA** as release
validation. It also verifies exact source tree, host policy, attempts, job
success, wheel and sdist hashes. A new promotion or rollback commit makes
old receipts ineligible; only a fresh verified candidate, not an unchecked
rebuild, can then be published. Legacy SHA-pinned callers remain compatible
and do not opt in by accident. Partial reruns may retain the original
referenced workflow; always use a whole-run retry when regenerating artifacts.

## Activation and promotion (maintainer controlled)

The production `ci-v1` branch and its rules are maintained separately from this
code. The new-Seed default belongs in a separately reviewed change, after a
successful real release canary; it must not rewrite existing callers or alter
rules. Seed validates the protected branch, main ancestry, no same-name tag,
and both workflow files before provisioning. The short branch name is used because an actual Actions pilot rejected the
full refs/heads selector at workflow scheduling; verify the resolved ref and
prevent a same-name tag. Activate only
after review, no-publish real Actions results, and explicit maintainer approval.

1. Configure three active repository rulesets before enrolling a consumer:
   - **main**: reviewed PRs only (at least one independent approval, stale
     approvals dismissed on new pushes, resolved conversations), no deletes
     or force pushes, and a reliable required CI gate. Existing workflows
     have path filters: use an always-triggered aggregate required gate with
     validated scope/required checks, not unconditional per-job requirements
     for workflows that might not run. Require the unique `devops-required`
     check after it has run successfully on main; documentation-only changes
     still get the terminal gate while executable/unknown changes fail closed
     or exercise all relevant validation lanes. Restrict or document emergency bypass.
   - **ci-v1**: restrict branch creation and updates to approved promotion
     maintainers or a dedicated identity; prohibit deletes and force pushes
     in an independent no-bypass ruleset. Do not require a second PR merge to
     ci-v1, because promotion must preserve the tested main commit SHA.
   - **tag ci-v1**: prohibit creation of the exact same-name tag; protect
     against changes/deletion if it ever exists. GitHub tag-name precedence
     would otherwise undermine channel resolution.
   Runtime verification additionally rejects unprotected main/ci-v1,
   divergent tips and any same-name tag, but the boolean branch protection
   indicator does not prove all rules exist; inspect the actual rules before
   activation.
2. Promote only a reviewed, tested commit reachable from DevOps main. Verify
   the SHA and current branch tip, and use a normal fast-forward update; never
   point at moving main implicitly, a fork, or an unreviewed PR head.
3. Pilot one existing extension with both templates, preserving its host
   declarations, release hooks, advisory settings, schedule, PyPI environment
   and repository status-check configuration. Protect the extension's release
   tags against updates/deletion as well; the runtime check catches observed
   tag moves but is not a substitute for preventing a concurrent rewrite. The job paths gain the
   `shared-ci /` prefix. New repository Terraform templates require
   `extension-required`; the new-Seed caller is a success-only bridge from
   the whole `shared-ci` job. Seed checks effective main-branch rules at the
   target and renders the legacy name `compatible-release / integration` if
   the target was provisioned before the template change. Missing or other
   required checks, wrong GitHub App or conflicting gate names stop Seed
   before pushing. Existing repository rulesets are not changed. Inventory
   any additional consumer-specific required checks before migrating an
   existing caller.
4. Run a real version candidate and a no-publish tag-path rehearsal; check
   actual shared revision, required/advisory compatibility, exact assets,
   intentional skipped fallback, and failure/cancellation blocks. Then the
   maintainer may perform a normal release and verify PyPI/Registry.
5. For subsequent compatible changes one reviewed DevOps change and channel
   promotion suffice. Existing callers receive it at their next execution.
   Promotion does not automatically rerun every consumer; selectively rerun
   critical pilots as needed. Roll back by reviewing a normal revert on main
   and fast-forwarding the channel to that revert commit. Do not move tags or
   force-push backwards. Runs already started use their reviewed snapshot;
   promotion does not revoke them. In an emergency cancel affected in-flight
   release jobs and block publication through the release environment until
   reviewed remediation is active.
   If a release is cancelled or fails after PyPI upload, first check actual
   PyPI version/artifact hashes; do not rerun blindly. Recover only a missing
   GitHub Release from the verified original attempt if PyPI already has the
   exact assets. If nothing reached PyPI, retry the whole workflow rather
   than mixing partial reruns or attempt-specific artifacts.
6. A breaking caller contract or new publishing authority requires a separate
   major channel and explicit migration review. Keep the existing migration
   utility for one-time adoption or major changes rather than mass updates.

## Acceptance boundary

No production publication credentials are used in the engineering pilot.
Existing SHA-pinned templates, tests and candidate policy remain unchanged
outside the proof helper. A cross-repository test of the actual read-only
entry and a real safe tag-path pilot are distinct from merely checking YAML
or mocking the GitHub API. Do not enroll official consumers before protected
channel activation and successful canary acceptance.
