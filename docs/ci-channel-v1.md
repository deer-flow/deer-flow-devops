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
  actual run-attempt workflow metadata, rejects tag shadowing, wrong SHA and
  stale artifact names before enabling publication. No secrets are inherited.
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

This PR does not create or change the production `ci-v1` branch, rules,
permissions, Seed defaults, or any existing extension caller. The short branch name is used because an actual Actions pilot rejected the
full refs/heads selector at workflow scheduling; verify the resolved ref and
prevent a same-name tag. Activate only
after review, no-publish real Actions results, and explicit maintainer approval.

1. Protect the new `ci-v1` branch and prevent a same-name tag from shadowing it:
   disallow deletion/force push; restrict updates to designated maintainers or
   a dedicated promotion identity. Ensure untrusted PRs cannot modify the
   channel directly. Review the repository rules/branch protection before
   enrolling a consumer.
2. Promote only a reviewed, tested commit reachable from DevOps main. Verify
   the SHA and current branch tip, and use a normal fast-forward update; never
   point at moving main implicitly, a fork, or an unreviewed PR head.
3. Pilot one existing extension with both templates, preserving its host
   declarations, release hooks, advisory settings, schedule, PyPI environment
   and repository status-check configuration. The job paths gain the
   `shared-ci /` prefix; inventory required checks before activation.
4. Run a real version candidate and a no-publish tag-path rehearsal; check
   actual shared revision, required/advisory compatibility, exact assets,
   intentional skipped fallback, and failure/cancellation blocks. Then the
   maintainer may perform a normal release and verify PyPI/Registry.
5. For subsequent compatible changes one reviewed DevOps change and channel
   promotion suffice. Existing callers receive it at their next execution.
   Promotion does not automatically rerun every consumer; selectively rerun
   critical pilots as needed. Roll back by reviewing a normal revert on main
   and fast-forwarding the channel to that revert commit. Do not move tags or
   force-push backwards.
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
