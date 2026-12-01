# .github/workflows/AGENTS.md

One entry workflow, `ci.yml`, plus scheduled and manual ones. Everything else
is a reusable workflow called by it. Edit the reusable file to change behaviour
for all callers at once.

## Call Graph

```
ci.yml                    (on: push, all branches)
├── extract-bun-version
├── reusable-build.yml            quality checks
├── reusable-docker.yml           build + push to ghcr.io
├── reusable-security-scan.yml
└── deploy, by branch:
    ├── feature-deploy.yml        if ref != main
    ├── staging-deploy.yml        if ref == main
    └── production-deploy.yml     if ref == main, needs deploy-staging

feature-cleanup.yml       (on: delete)         tears down a branch's namespace
image-cleanup.yml         (cron: Sun 02:00 UTC, + manual)
staging-rollback.yml      (manual / callable)
production-rollback.yml   (manual / callable)
```

Production deploys run on merge to `main` and depend on `deploy-staging`
succeeding first. Staging is a gate, not a parallel target.

## Adding a Pull Request Workflow

There is no PR-triggered workflow today. `ci.yml` runs on push, so branch
pushes are covered but fork PRs are not.

Any workflow added for pull requests uses the `pull_request` trigger. Fork PRs
then run with no access to secrets and a read-only `GITHUB_TOKEN`.
`pull_request_target` runs PR-author-controlled code **with repository secrets
in scope**, which is a compromise path for any fork PR. A PR workflow also
stays free of deploy jobs and deploy credentials for the same reason.

## Bun Version Flow

`packageManager` in `package.json` is the single source of truth. `ci.yml`
has an `extract-bun-version` job that greps it:

```bash
BUN_VERSION=$(grep -o '"packageManager": *"bun@[^"]*"' package.json | sed 's/.*bun@//;s/"//')
```

That value is passed to downstream workflows as the `bun_version` input.
`reusable-docker.yml` then derives the DHI base-image tag by truncating to the
minor series (`1.4.2` → `1.4`), because DHI does not publish every upstream
patch version:

```bash
DHI_BUN_TAG=$(echo "${{ inputs.bun_version }}" | cut -d. -f1,2)
```

Both `BUN_VERSION` and `DHI_BUN_TAG` are passed as Docker build args. Bumping
Bun means editing `package.json` and nothing else. Both the workflows and the
Dockerfile take the version as an input, so it stays correct everywhere.

## Feature Branch Deploys

When `PREVIEW_DEPLOY_ENABLED=true`, each non-`main` branch gets its own preview:

- `.github/scripts/preview_identity.py` derives bounded namespace, release, and
  hostname names from the full repository and branch. Deploy and cleanup call the
  same helper so normalization and truncation cannot target another preview.
- Kubernetes allocates and reserves an available NodePort from its configured
  range. The feature values omit an explicit port (`nodePort: 0`). After Helm
  installs the Service, the workflow reads its allocated port for Cloudflare.
  The Service is the source of truth, so allocation cannot collide with another
  repository's Service. Existing Services keep their ports on redeploy.
- Cloudflare Tunnel routes and DNS records are created or updated per branch.
- Deploy and cleanup share a per-preview concurrency group. Both check the
  live branch before changing infrastructure. Cleanup removes DNS and the
  tunnel route before releasing the Kubernetes NodePort.
- Preview workflows use the dedicated cluster and credentials described in
  `docs/preview-isolation.md`.
- All tunnel writers use `.github/scripts/tunnel_route.py`. Use the same
  coordination cluster and lock namespace for every writer of a given tunnel.
  Failed tunnel updates retain the lock. See `docs/cloudflare-github-setup.md`
  for recovery and migration.

## Credentials and release state

Stable deployment and rollback jobs run on `main` and read secrets from the
protected `staging` and `production` GitHub Environments. Provision their
namespaces and pull Secrets before deploying. See `docs/cloudflare-github-setup.md`
for the environment setup and RBAC. Preview jobs receive explicitly mapped
`PREVIEW_*` credentials. Only read-scoped build and preview credentials belong
in repository or organization secrets accessible from feature branches.

Docker publishes an OCI index. Main builds publish to the stable package with
a credential from the protected `stable-registry` environment. Branch builds
publish to the `-preview` package. Scan both Linux platform digests, then pin
the scanned index digest in each Helm deployment. Stable jobs mark verified
Helm revisions for rollback after the Kubernetes rollout succeeds. Deployments and rollbacks take a
repository and environment lock in `github-deploy-locks` before changing Helm
state. Registry retention takes the same locks while reading current workloads
and Helm revisions and pruning eligible versions. See the retention section
of `docs/cloudflare-github-setup.md` when configuring or recovering cleanup.

## Conventions

- Jobs declare least-privilege `permissions:` explicitly. Keep new jobs narrow.
- Map reusable workflow secrets explicitly. Stable deployment secrets come from their environments.
- Pin actions by major version (`actions/checkout@v6`) consistently with
  existing calls.
- Reusable workflows take a `bun_version` input rather than reading
  `package.json` themselves. Keep that single-extraction pattern.
