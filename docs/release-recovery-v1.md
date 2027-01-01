# Release recovery v1 — proposed compatible caller migration

This is an opt-in recovery improvement to the protected channel. Do not
promote ci-v1 or migrate existing consumers before reviewed no-publish
tests. Automated recovery never moves, deletes, or overwrites published
tags or files. Operator-led conflict handling is documented separately below. PyPI Trusted Publishing remains in the repository's own
release.yml, and write permissions remain scoped: the publisher has OIDC + contents:read; a separate caller-side draft-visibility guard and the GitHub Release job have contents:write but no OIDC. The guard itself only reads. The shared workflow only reads and stages verified files.

## Recovery contract

The caller independently verifies the original successful release-assets
attempt, real GitHub run metadata, protected channel ancestry and live tag;
a retained immutable artifact may be used only within the same workflow run
and from an earlier successful release-assets job. No cross-run artifact,
unverified rebuilt bytes, expired artifact, changed tag, or divergent
channel is accepted. Fresh recovery planning must run in each retry attempt.
The central read-only planner checks published PyPI filenames, SHA-256 and
PyPI-provided verified provenance (repository, tag, source commit, workflow
and same run). Every existing file must have a verified attestation from an
attempt no earlier than the selected asset build and no later than the
current attempt (`asset_attempt <= attested_attempt <= current_attempt`).
A full rebuild after partial publication must not reuse a file attested to
an older build, even if its bytes match; a selective retry can complete the
original immutable pair across attempts. It stages only missing filenames. Existing conflicting or
unverifiable files stop recovery. A separate central GitHub Release planning
phase rechecks that PyPI has the complete original pair, then stages only
missing GitHub assets; final read-back requires both registries to contain
the exact original pair. Before the PyPI publisher can run, a separate
caller-side guard enumerates every GitHub release page with draft visibility.
A same-tag draft, duplicate, malformed or failed lookup is a stop condition;
a published release is accepted only if PyPI already contains the full pair.
The guard must be successful in the current attempt, and its observation may
be at most 15 minutes old when the PyPI job reaches upload (including any
environment approval delay); otherwise rerun verify-channel. Before GitHub
Release creation or repair, the caller checks the release list again,
requiring absence for creation and exactly one non-draft release for repair
or a no-op. The read-only planner independently resolves the live tag after
reading both registries in every phase; the caller checks it again before
each publication. The terminal phase prints failed/skipped jobs before checking
the verification attempt. No shared write or OIDC permission is introduced.
No skip-existing or clobber options.

Checks narrow but cannot eliminate the time-of-check/time-of-write window
across two independent services. Protect version tags against moves/deletion
and avoid concurrent manual release mutations while a run is active; if a tag
changes after a check, final read-back fails, but cannot undo an already public
file. A stale pre-upload guard stops without upload; restart at verify-channel,
not an isolated publisher.

## Maintainer procedure

| Failure | What to rerun | Safety |
|---|---|---|
| prepare, candidate compatibility or release-assets before any upload | Re-run all jobs | Fresh same-attempt validation; do not rebuild if any file reached PyPI. |
| verify-channel, recovery plan, publish, GitHub Release or terminal check after release-assets succeeded | Re-run **verify-channel** job (and dependents) | Reuses its original immutable artifact, recomputes PyPI and GitHub plan for the new attempt. |
| Attempt to rerun only publish or GitHub Release, or pre-upload draft guard became stale | Not supported; return to verify-channel | Old plan attempt is rejected; no writes. |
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

## Manual conflict triage

A conflict is a **stop condition**, not permission to replace an asset. Record
the project/version, tag and peeled source SHA, workflow run and attempt,
original successful artifact ID and digest, expected per-file SHA-256 values,
and observed filenames, hashes and provenance in a release incident/PR.
Download the original sealed wheel/sdist and inspect the actual PyPI version
and GitHub Release. Do not guess from the version string, rerun an isolated
publish job, rebuild the old version, or bypass provenance checks.

- **PyPI bytes or provenance conflict.** Stop all automated publication.
  First determine whether the retained artifact/evidence is wrong or an
  incorrect distribution has already been published. If the conflict is
  only a temporary read/API problem, restore a verified view before restarting
  at verify-channel. PyPI does not permit replacing an uploaded distribution
  filename, even after deletion. Never delete and re-upload under the same
  version or change its tag. If the published release is confirmed incorrect,
  unsafe or unusable, an authorized PyPI maintainer should assess downstream
  impact, [yank the release](https://docs.pypi.org/project-management/yanking/)
  when warranted, and record the reason. Yanking is a manual decision for
  the entire version, not a file replacement or a guarantee that existing
  pins stop installing it. Prepare a corrected version in a separately
  reviewed release-prep PR, pass compatibility CI, then create a new version
  tag and publish normally. If the published files are actually correct but
  the original provenance cannot be established, do not overwrite or yank
  them merely to make recovery green; document the incident and use a new
  reviewed version if a complete verifiable release is required.
- **Only a GitHub Release asset conflicts.** If PyPI's complete original pair,
  SHA-256 and publisher provenance match the sealed artifact, leave PyPI and
  the version tag untouched. An authorized maintainer may repair a mutable
  GitHub Release only after independent review confirms the conflicting asset
  is erroneous. Preserve the old asset and its observed digest as incident
  evidence; explicitly authorize removal of that asset and upload only the
  corresponding exact original verified file. Document the correction and
  read back all hashes before returning to verify-channel. Never use an
  automatic overwrite flag. If the release is
  [immutable](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)
  or policy prohibits modification, do not bypass protection: document the
  discrepancy in release notes and use a new reviewed release version if
  corrected downloadable assets are required. A verified, correct PyPI release
  need not be yanked for a GitHub-only discrepancy.
- **No conflicting bytes; some files are missing.** With the original
  successful artifact still available, the tag unchanged, and all existing
  files and provenance verified, use the normal verify-channel rerun. Upload
  only missing files; nothing already published is overwritten, and no new
  version or tag is needed. If the original artifact cannot be recovered or
  another invariant is unverifiable, stop rather than guess.

A manual repair does not imply the previous workflow succeeded. Record the
operator decision and final PyPI/GitHub read-back in the incident, and only
report a successful recovery after the terminal release check passes. If
incorrect published bytes may have reached users, notify them through the
normal project release/security communication process.

See [PyPI's filename reuse policy](https://docs.pypi.org/publishing/troubleshooting/)
and [GitHub Release management](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository).

## Evidence and rollout

Read-only rehearsal: Bots v0.1.1 run 52904077171, source ac5b5d58, original
release-assets-1 artifact 18303789764 (ZIP SHA-256
737661b4313cdba43becb1e3c25f76732bc083f37fe828e5ba7684f298b362a6). Simulated
attempt 2 downloaded and verified exactly the original artifact; actual PyPI
wheel/sdist SHA-256, verified publisher certificate claims (including commit,
tag and run), and GitHub Release asset digests matched. The plan returned no
missing files and performed no publication. This verifies recovery decisions, not an actual partial PyPI publication.

Real GitHub Actions selective rerun rehearsal: [run 52906477534, attempt 2](https://github.com/deer-flow/deer-flow-devops/actions/runs/52906477534/attempts/2)
on draft PR #81 at 603268e. Attempt 1 deliberately failed verify-channel
job 163793474293 after fixture-assets succeeded. Re-ran only that job.
Attempt 2 succeeded, including recovery-readback job 163793836852; the API
listed exactly one retained artifact, release-recovery-fixture-1, with
SHA256 052534208f83abd3f278e60d91872d7af142efbf245fa9d6e519821f67c78a41.
The script verified the downloaded ZIP digest and simulated a partial PyPI
state, staged only the missing sdist, and verified the no-upload decision
for a complete publication. No publishing credentials or writes. The
rehearsal is now a manual workflow_dispatch only, so normal PRs do not incur
intentional failures or extra runs. Actual partial publication and promoted
reusable workflow in a consumer remain acceptance tests before broad rollout.
