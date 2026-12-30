# Reviewed extension migrations

Like repository patch campaigns in [Quarkiverse DevOps](https://github.com/quarkiverse/quarkiverse-devops/tree/main/patches), this is separate from Terraform provisioning. No blanket migration or automatic merge.

## Protected `ci-v1` workflow channel

The [central CI channel](https://github.com/deer-flow/deer-flow-devops/pull/76) keeps workflow fixes in a single reviewed repository. `ci-v1-pilot.toml` is the immutable rollout record for the five existing pilot/migration PRs opened in December 2026. Running the tool with no options is a **read-only dry-run**: verify the protected center branch and template revision, original target main and workflow blobs, host policy and optional release hook, current required checks, and the recorded PR's exact head and two-file diff. Report the existing PR instead of creating another one. A changed head/base/rule or channel tip needs a new review; it is never overwritten.

```sh
python3 patches/migrate_release.py
python3 patches/migrate_release.py --target deerflow-extension-opendockit
```

The migration supports the reviewed, pinned release-candidate caller family, with the known current-main-on-PR option and explicitly reviewed extra jobs. A reviewed caller already using both `@ci-v1` workflows is never regenerated. Other caller layouts, new/custom publisher steps, unknown required checks, and dependencies on a replaced job's outputs require manual migration. It preserves existing host policy and hook bytes, package/build/source files, schedules, publish environment/OIDC and the current-main option. When the repository requires the old `compatible-release / integration` or canonical `extension-required` Actions check, add a local bridge that carries its exact name and succeeds only when the called shared CI succeeds; the bridge runs after shared CI even on failure. It deliberately does not alter branch protection or rulesets. Extra jobs are preserved byte-for-byte apart from explicitly reviewed removal of a sole `needs: host-policy` dependency where the job independently verifies its own host and references no replaced output (e.g. Research Evidence's `locked-host`).

For a new target, prepare a separate reviewed TOML config (not the rollout record). Use `mode = "ci-v1"`, `template_ref` as the full current protected `ci-v1` commit, and explicit `[[targets]]` with these fields:

| Field | Review requirement |
| --- | --- |
| `repository` | `deerflow-extension-*` in the official `deer-flow` organization |
| `base_sha`, `ci_blob`, `release_blob` | Exact target main commit and original caller Git blob hashes |
| `previous_devops_ref` | Exact immutable previous central template snapshot; old callers must match that template family |
| `policy_blob`, `host_ref` | Exact existing compatibility TOML Git blob and reviewed host baseline |
| `hook_blob` | Exact existing release-check script Git blob, required if `release_check = true` |
| `current_main_on_pr` | Must match whether the old caller runs current-main on PRs |
| `required_checks` | Actual expected check names (rulesets and classic protection); only supported, retained Actions checks are accepted; the legacy and canonical gates must be pinned to GitHub Actions (app 15368) |
| `extra_jobs` | Optional exact list of additional job IDs reviewed for preservation |
| `independent_host_policy_jobs` | Optional subset of extra jobs confirmed to have no dependence on prior `host-policy` outputs; only the exact `needs: host-policy` line may be removed |

Use a full checkout containing the previous and current template commits (`git show <sha>:template/extension-<kind>.yml`); if history is shallow, fetch reviewed revisions before running. To obtain immutable target Git blob hashes from a reviewed local main checkout, use `git rev-parse HEAD:path/to/file`. The new callers use `@ci-v1`, **not** the configured template SHA; that SHA identifies the exact caller template bytes reviewed by the migration. The tool refuses to render if the actual `ci-v1` branch no longer names that exact commit, if protection is absent, if a same-name tag exists, or if the channel has diverged from protected main. The release caller independently revalidates the runtime-resolved revision before publication.

Run a dry-run first; it prints changes to the two workflows only. Re-read the actual repo's checks, current branch state, and any open PRs. An overlapping PR or orphaned migration branch stops the migration. A previous exact migration PR is reported rather than duplicated. Existing pilot records are intentionally read-only, even with `--create-pr`.

```sh
python3 patches/migrate_release.py --config /path/to/reviewed-ci-v1.toml --target deerflow-extension-example
# Only after human review and explicit authorization:
python3 patches/migrate_release.py --config /path/to/reviewed-ci-v1.toml --target deerflow-extension-example --create-pr --expected-actor YOUR_GITHUB_LOGIN
```

`--create-pr` requires an explicit config, target, matching verified GitHub CLI login, and `actionlint` installed. Before creating a new branch, recheck center/main and expected required checks and check again for overlapping PRs. A branch-creation lease requires the destination ref to be absent; it cannot overwrite an existing branch. Auth uses the explicitly verified GitHub CLI credential helper only for the push and never changes global credentials or tokens. Verify that account already has workflow-write access; the tool never expands scopes. A midway failure after pushing but before PR creation is deliberately blocked as an orphaned branch: review it manually rather than overwrite it. The tool does not run release hooks, change versions, create tags, publish, request reviewers, modify permissions, or merge PRs.

Review each Draft PR and any documentation naming the previous checks. Verify normal PR CI, the exact legacy required check if applicable, and extension-specific extra checks. A real future release (not the dry-run) must validate publication and independent Registry admission before broad rollout.

## Historical pinned release-candidate campaign

`release-candidate.toml` and `hooks/` preserve the original [DevOps #66](https://github.com/deer-flow/deer-flow-devops/pull/66) pilot. Its source commits and old workflow blobs are historical; OpenDocKit and Notebook Preview have already adopted those changes. It is not the default configuration and cannot create PRs through the CLI. Use an explicit historical config only to examine the older renderer; current main drift is expected to stop it instead of replaying stale patches.

The Notebook Preview legacy hook exercised the installed-package Chromium test, not the experimental Replay implementation. The OpenDocKit hook adapted the maintainer's proof-of-concept host dependency checks. Host policy and hooks now belong to the extensions and are not rewritten by the central-channel migration.
