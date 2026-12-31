# Release recovery v1 — proposed compatible caller migration

This is an opt-in recovery improvement to the protected channel. Do not
promote ci-v1 or migrate existing consumers before reviewed no-publish
tests. Existing published tags and files are never moved, deleted, or
overwritten. PyPI Trusted Publishing remains in the repository's own
release.yml, and write permissions remain scoped to the publisher and GitHub
Release jobs. The shared workflow only reads and stages verified files.

## Recovery contract

The caller independently verifies the original successful release-assets
attempt, real GitHub run metadata, protected channel ancestry and live tag;
a retained immutable artifact may be used only within the same workflow run
and from an earlier successful release-assets job. No cross-run artifact,
unverified rebuilt bytes, expired artifact, changed tag, or divergent
channel is accepted. Fresh recovery planning must run in each retry attempt.
The central read-only planner checks published PyPI filenames, SHA-256 and
PyPI-provided verified provenance (repository, tag, source commit, workflow
and same run). It stages only missing filenames. Existing conflicting or
unverifiable files stop recovery. A separate central GitHub Release planning
phase rechecks that PyPI has the complete original pair, then stages only
missing GitHub assets; final read-back requires both registries to contain
the exact original pair. No skip-existing or clobber options.

## Maintainer procedure

| Failure | What to rerun | Safety |
|---|---|---|
| prepare, candidate compatibility or release-assets before any upload | Re-run all jobs | Fresh same-attempt validation; do not rebuild if any file reached PyPI. |
| verify-channel, recovery plan, publish, GitHub Release or terminal check after release-assets succeeded | Re-run **verify-channel** job (and dependents) | Reuses its original immutable artifact, recomputes PyPI and GitHub plan for the new attempt. |
| Attempt to rerun only publish or GitHub Release | Not supported; return to verify-channel | Old plan attempt is rejected; no writes. |
| PyPI already contains one exact file | Re-run verify-channel | Only missing verified dist is staged; existing file must match trusted provenance. |
| PyPI both exact, GitHub Release missing/partial | Re-run verify-channel | Do not upload PyPI again; create missing release or upload only missing files. |
| Conflicting bytes, missing provenance, an existing draft GitHub Release, moved tag, expired artifact, dependency/revision mismatch, permission/API failure | Stop. Investigate manually | No arbitrary skip, no tag rewrite, no guessing. For irrecoverable artifacts, prepare a separately reviewed new release version. |

Use GitHub Actions > completed workflow run > Jobs > verify-channel > Re-run
job. GitHub also reruns dependent jobs. With the CLI: `gh run rerun --job
<verify-channel-job-id> -R deer-flow/<extension-repository>`. The run's tag,
commit and run ID stay unchanged; attempt increases. Original caller must
already contain this recovery contract; old tagged workflows cannot be
retroactively upgraded. Re-run within GitHub's available period and while
the original artifacts remain accessible. For a release using the old
caller, do not rerun a partially published workflow; have a maintainer
verify exact original assets before manual repair.

See [GitHub rerun semantics](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)
and [PyPI Trusted Publishing restrictions](https://docs.pypi.org/trusted-publishers/troubleshooting/).

## Evidence and rollout

Read-only rehearsal: Bots v0.1.1 run 52904077171, source ac5b5d58, original
release-assets-1 artifact 18303789764 (ZIP SHA-256
737661b4313cdba43becb1e3c25f76732bc083f37fe828e5ba7684f298b362a6). Simulated
attempt 2 downloaded and verified exactly the original artifact; actual PyPI
wheel/sdist SHA-256, verified publisher certificate claims (including commit,
tag and run), and GitHub Release asset digests matched. The plan returned no
missing files and performed no publication. This verifies recovery decisions,
not live GitHub Actions rerun scheduling or PyPI partial publication. The
remaining pre-promotion gate is a real no-write Actions job-rerun experiment.
