# Reviewed extension migrations

Like repository patch campaigns in [Quarkiverse DevOps](https://github.com/quarkiverse/quarkiverse-devops/tree/main/patches), this is separate from Terraform provisioning.

The initial release-candidate campaign uses the exact merged DevOps #66 revision in `release-candidate.toml`. Every target explicitly identifies its reviewed main commit, current CI and release file Git blob hashes, existing host baseline, optional local hook, verified maintainer login, and optional `review_notes` for extension-specific review instructions. Render the two workflow callers from that immutable revision and a shared host policy; additional files are never changed. Any unreviewed drift or existing conflicting policy/hook stops the migration. Review the actual CI baseline, not the historical Seed manifest (it may be stale). The existing `compatible-release / integration` required check keeps its name.

Dry-run (default; prints diffs from clean clones, no remote writes):

```sh
python3 patches/migrate_release.py
python3 patches/migrate_release.py --target deerflow-extension-opendockit
```

After reviewing the diff, explicitly open Draft PRs with an authorized GitHub CLI login and `actionlint` installed:

```sh
python3 patches/migrate_release.py --create-pr --expected-actor YOUR_GITHUB_LOGIN
```

The push uses the explicitly verified gh CLI account for this command only; it does not change global Git credentials. The command never merges PRs, changes versions, creates tags, or publishes. Existing PRs are reported rather than duplicated; an orphaned branch requires manual inspection. Hook scripts are proposed, not executed by the migration tool. They belong to the extension after migration; maintainers can update them independently. The Notebook Preview proposal uses the existing installed-package Chromium test; the experimental Replay feature is not being imported. OpenDocKit adopts the maintainer's proof-of-concept host dependency checks.

Review each Draft PR and its generated checklist, including README or other documentation that names the old workflow or job. The tool deliberately does not rewrite extension documentation. Verify ordinary CI and the extension-specific check, then merge individually. Run the non-publishing candidate verification on reviewed main if desired. On the next normal release verify candidate provenance, actual PyPI distribution and independent Registry admission before rolling the template out to additional small batches. Keep the config and PR links as the rollout record. No blanket migration or automatic merge.
