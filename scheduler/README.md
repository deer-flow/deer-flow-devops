# Cloudflare scheduler

This scheduled-only Worker supplements the existing hourly GitHub Actions
schedule for `poll-upstream-proposals.yml`. It does not scan issues, provision
repositories, merge PRs, or change the workflow's human review gate.

Every ten minutes it inspects the recent runs of that exact workflow on
`deer-flow/deer-flow-devops:main`. It skips stale scheduled events, any
observed nonterminal run, and a run already created in the current ten-minute
UTC slot. In dry-run mode it only logs the decision. When explicitly enabled,
it dispatches the fixed workflow on main once and reports the returned run ID.
A request failure or ambiguous dispatch is never retried within the same tick;
the next tick rechecks GitHub. An ephemeral installation token is revoked in
a finally block.

This is best-effort deduplication, not an atomic exactly-once guarantee.
A simultaneous invocation or the native GitHub cron may race between list
and dispatch, and only the latest 10 runs are inspected. The existing
workflow concurrency group and provisioning idempotency remain necessary.
Do not use this implementation for workflows whose duplicate execution has
irreversible effects. Consider durable coordination for stricter requirements.

## Local verification

Run `node --test worker.test.mjs` in this directory (Node.js 22+). Tests use
generated ephemeral keys and a mocked GitHub API, with no live dispatch.
To verify packaging without deploying:

```sh
npx --yes wrangler@4.177.0 deploy --dry-run --outdir dist
```

## Deploy the existing Worker through Workers Builds

Connect the existing private Worker `deerflow-scheduler-probe` to
`deer-flow/deer-flow-devops` using Cloudflare Workers Builds:

- Production branch: `main`; disable non-production branch builds/previews.
- Root directory: `scheduler`; watch path: `scheduler/**` (repository-relative).
- Build command: `node --test worker.test.mjs`.
- Deploy command: `npx --yes wrangler@4.177.0 deploy`.

After connecting the repository, verify the build settings in the Worker's
dashboard. A subsequent push to the production branch affecting `scheduler/`
should create a Workers Builds entry linked to the Git commit. Verify the
build command passed and the deploy command produced a new Worker version in
Deployments. A connection alone is not proof of a successful deployment.
A documentation-only change under this directory can validate the trigger
without modifying the Worker logic or enabling dispatch.

The configuration deliberately retains dashboard variables and disables public
and preview URLs. Do not create a second Cron Worker. Use a dedicated GitHub
App installed only on the DevOps repository with Actions read/write; no
repository contents write, issues write, administration or org permissions
are needed. Configure the following as runtime variables/secrets (not build
variables, repo files or logs):

- `GITHUB_APP_CLIENT_ID`: GitHub App client ID.
- `GITHUB_INSTALLATION_ID`: installation ID.
- `GITHUB_APP_PRIVATE_KEY`: PKCS#8 PEM secret; do not commit it.
- `ENABLE_DISPATCH`: unset or `false` by default; separate operator-controlled
  secret. Only the exact string `true` enables dispatch.

Keep the original GitHub cron. First verify at least three consecutive scheduled
dry-run invocations in Observability: no errors, expected decisions,
latest run IDs, CPU time below the Workers Free limit. Observe CPU headroom
rather than treating an individual success as a guarantee. Only after operator
approval, set `ENABLE_DISPATCH` to `true` in the Worker's runtime secrets.
Check the first returned run ID in GitHub Actions and verify both completion
and CPU time (write-enabled invocations do extra work). If any issue arises,
set the secret to `false` immediately; do not cancel the GitHub fallback.
If necessary remove the Cloudflare Cron trigger (the GitHub schedule remains).

The Worker logs only the decision, fixed workflow, slot and recent run
metadata. No token or private key is logged. No public HTTP handler is defined.

References:
- [Workers Builds configuration](https://developers.cloudflare.com/workers/ci-cd/builds/configuration/)
- [GitHub Actions workflow dispatch API](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10#create-a-workflow-dispatch-event)
