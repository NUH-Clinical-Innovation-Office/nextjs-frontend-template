# Preview isolation

Preview jobs execute code from pushed branches. Anyone who can push a branch can
change that code and use the preview credentials. Treat the entire preview
cluster, image pull credential, tunnel and DNS zone as accessible to branch
writers. Never use production or staging credentials, workloads, secrets,
network access, tunnel, or DNS zone for previews. A separate namespace is not a
security boundary for this deployer: it can create namespaces, write workloads,
and read Helm release secrets across the cluster.

Provision a dedicated disposable cluster with its own API endpoint, nodes and
network isolation from sensitive services. Install a dedicated remotely managed
Cloudflare tunnel whose connector reaches only the preview cluster NodePorts.
Use a dedicated DNS zone for preview hostnames and scope its Cloudflare token to
that zone and preview tunnel account permissions. The token must not be able to
manage the production tunnel or zone. If Cloudflare cannot scope tunnel access
sufficiently within your account, use a separate account. Give the preview
cluster no sensitive workloads or credentials.

Apply [the preview deployer manifest](k8s/preview-deployer.yaml) to the preview cluster. Its cluster-wide
permissions support dynamically created namespaces, Helm's Secret storage,
Services, deployments, the tunnel lock in `default`, and the image coordination
lock in `github-deploy-locks`. The identity has broad
access within this cluster, including reading all Secrets. Provision a
ServiceAccount token using your cluster's supported token issuance and rotation
mechanism. Restrict API access to GitHub Actions as your infrastructure allows.
Use a dedicated GHCR credential with only the package read access needed to pull
images from `ghcr.io/OWNER/REPOSITORY-preview`. It must not have package write
access or access to sensitive packages. The workflow creates or updates the pull secret in each preview
namespace.

Configure these GitHub Actions repository secrets:

- `PREVIEW_KUBECONFIG_SERVER` and `PREVIEW_KUBECONFIG_TOKEN` for that cluster.
- `PREVIEW_CLOUDFLARE_API_TOKEN`, `PREVIEW_CLOUDFLARE_ACCOUNT_ID`, and
  `PREVIEW_CLOUDFLARE_TUNNEL_ID` for the dedicated Cloudflare resources.
- `PREVIEW_GHCR_USERNAME` and `PREVIEW_GHCR_TOKEN` for the read-only package credential.

Set the repository variable `PREVIEW_CLOUDFLARE_DOMAIN` to the dedicated zone
name. Set `PREVIEW_DEPLOY_ENABLED=true` after provisioning the preview resources
and configuring these credentials. Until then, CI still builds and scans preview
images. Production and staging credentials must be environment secrets protected by
branch rules, never repository secrets available to preview workflows.

Cleanup removes the tunnel route and DNS record before deleting the namespace.
This preserves the NodePort if Cloudflare cleanup fails. Investigate and rerun a
failed cleanup before manually deleting the namespace. Tunnel update failures
retain a lock for recovery. Follow the tunnel lock recovery instructions in
`cloudflare-github-setup.md` before retrying. A cleanup skips a recreated branch,
and a deploy skips when its commit is no longer the branch head.
