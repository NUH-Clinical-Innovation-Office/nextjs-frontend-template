# Cloudflare and GitHub CI/CD Setup Guide

This guide configures staging and production deployments through Cloudflare Tunnel and GitHub Actions. Set up feature branches separately using [Preview isolation](preview-isolation.md).

## 📚 Table of Contents

- [Overview](#-overview)
- [What is Cloudflare Tunnel?](#-what-is-cloudflare-tunnel)
- [Architecture](#-architecture)
- [Prerequisites](#-prerequisites)
- [Part 1: Cloudflare Configuration](#-part-1-cloudflare-configuration)
- [Part 2: Kubernetes Service Account Setup](#-part-2-kubernetes-service-account-setup)
- [Part 3: GitHub Environments](#-part-3-github-environments)
- [Registry retention](#registry-retention)
- [Part 4: Verification](#-part-4-verification)
- [Troubleshooting](#-troubleshooting)
- [Security Best Practices](#-security-best-practices)
- [Additional Resources](#-additional-resources)

---

## 🎯 Overview

This setup enables:

- ✅ **Automatic deployments** from GitHub to Kubernetes
- ✅ **Feature branch previews** with unique URLs (e.g., `xyz-dev.yourdomain.com`)
- ✅ **Secure tunnel** connections without exposing your Kubernetes cluster directly
- ✅ **Dynamic port allocation** for concurrent deployments
- ✅ **DNS automation** via Cloudflare API

---

## 🌐 What is Cloudflare Tunnel?

**Cloudflare Tunnel** (formerly Argo Tunnel) creates a secure, outbound-only connection from your infrastructure to Cloudflare's network without opening inbound ports.

### How It Works

```
┌─────────────────┐         ┌──────────────────┐         ┌─────────────────┐
│   User Browser  │────────▶│  Cloudflare Edge │────────▶│  Your Server    │
│                 │  HTTPS  │   (DNS Proxy)    │  Tunnel │  (K8s Cluster)  │
└─────────────────┘         └──────────────────┘         └─────────────────┘
                                      │                            │
                                      │    No inbound ports!       │
                                      │    Outbound connection     │
                                      └────────────────────────────┘
```

### Key Benefits

1. **No Firewall Configuration Required** - No need to open ports 80/443
2. **DDoS Protection** - Cloudflare absorbs attacks before reaching your server
3. **Built-in SSL/TLS** - Automatic HTTPS certificates
4. **Zero Trust Security** - Add authentication policies if needed
5. **Dynamic Routing** - Update routes via API without server changes

**Learn More:**

- [Cloudflare Tunnel Documentation](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
- [How Cloudflare Tunnel Works](https://blog.cloudflare.com/tunnel-for-everyone/)

---

## 🏗️ Architecture

GitHub Actions runs the quality checks, builds the image, and scans both Linux
architectures. Staging and production use the stable GHCR package. Feature
branches use the preview package and, when enabled, deploy to a dedicated
cluster where Kubernetes assigns the NodePort.

```mermaid
graph TD
    A[Push] --> B[Quality checks]
    B --> C{Main branch?}
    C -->|Yes| D[Publish to stable GHCR package]
    C -->|No| E[Publish to preview GHCR package]
    D --> F[Scan AMD64 and ARM64]
    E --> G[Scan AMD64 and ARM64]
    F --> H[Deploy scanned digest to staging]
    H --> I[Deploy the same digest to production]
    G --> J{Previews enabled?}
    J -->|Yes| K[Deploy scanned digest to preview cluster]
    K --> L[Read Kubernetes-assigned NodePort]
    L --> M[Update preview tunnel and DNS]
```

---

## 📋 Prerequisites

Before starting, ensure you have:

- ✅ **Cloudflare Account** - [Sign up here](https://dash.cloudflare.com/sign-up)
- ✅ **Domain with Cloudflare DNS** - Your domain's nameservers must point to Cloudflare
  - [How to add a domain to Cloudflare](https://developers.cloudflare.com/fundamentals/setup/account-setup/add-site/)
- ✅ **GitHub Repository** - For your Next.js application
- ✅ **Kubernetes Cluster Access** - K3s or any Kubernetes cluster with `kubectl` configured
- ✅ **SSH Access to Server** - To install and configure Cloudflare Tunnel daemon

---

## 🔷 Part 1: Cloudflare Configuration

### Step 1: Create Cloudflare Tunnel

A tunnel creates a persistent connection between your server and Cloudflare.

#### Option A: Via Cloudflare Dashboard (Recommended)

1. Log in to [Cloudflare Zero Trust Dashboard](https://one.dash.cloudflare.com/)
2. Navigate to **Networks** → **Tunnels**
3. Click **Create a tunnel**
4. Select **Cloudflared** as the connector type
5. Name your tunnel (e.g., `nextjs-deployment`)
6. Click **Save tunnel**
7. **Important:** Copy and save the **Tunnel ID**
   - Found in the URL: `https://one.dash.cloudflare.com/.../tunnels/<TUNNEL_ID>`
   - Or in tunnel details page

**Note:** Don't configure routes yet - the CI/CD pipeline will manage routes automatically.

#### Option B: Via CLI

```bash
# Install cloudflared
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
chmod +x /usr/local/bin/cloudflared

# Authenticate
cloudflared tunnel login

# Create tunnel
cloudflared tunnel create nextjs-deployment

# List tunnels to get ID
cloudflared tunnel list
```

**Learn More:**

- [Cloudflare Tunnel Setup Guide](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/get-started/create-remote-tunnel/)

---

### Step 2: Get Cloudflare API Token

The API token allows GitHub Actions to update tunnel routes programmatically.

1. Go to [Cloudflare API Tokens](https://dash.cloudflare.com/profile/api-tokens)
2. Click **Create Token**
3. Select **Edit Cloudflare Zero Trust** template OR create custom token:

   **Permissions Required:**

   ```
   Account → Cloudflare Tunnel → Edit
   Zone    → DNS               → Edit
   ```

4. **Account Resources:**
   - Include → Your Account

5. **Zone Resources:**
   - Include → Your specific domain (e.g., `yourdomain.com`)

6. Click **Continue to summary** → **Create Token**
7. **Copy the token immediately** - You won't be able to see it again!

⚠️ **Security Note:** This token grants significant permissions. Store it securely in GitHub Secrets (next section).

**Learn More:**

- [Creating API Tokens](https://developers.cloudflare.com/fundamentals/api/get-started/create-token/)
- [API Token Permissions](https://developers.cloudflare.com/fundamentals/api/reference/permissions/)

---

### Step 3: Get Cloudflare Account ID

1. Go to [Cloudflare Dashboard](https://dash.cloudflare.com)
2. Select any domain
3. Scroll down the right sidebar to find **Account ID**
   - Alternatively, check the URL: `dash.cloudflare.com/{account-id}/`
4. Copy the Account ID (format: `a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6`)

---

### Step 4: Install Cloudflare Tunnel Daemon on Your Server

SSH into your Kubernetes server and install the tunnel connector.

#### Install cloudflared

```bash
# Download cloudflared
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
chmod +x /usr/local/bin/cloudflared

# Verify installation
cloudflared --version
```

#### Get Tunnel Installation Token

1. Return to [Cloudflare Zero Trust Dashboard](https://one.dash.cloudflare.com/)
2. Navigate to **Networks** → **Tunnels**
3. Click on your tunnel name
4. Click **Configure**
5. Under "Install and run a connector", you'll see a command like:

   ```bash
   sudo cloudflared service install eyJhIjoiY...
   ```

6. Copy the **token portion** (long string after `install`)

#### Install as System Service

```bash
# Run the install command with your token
sudo cloudflared service install eyJhIjoiY...

# This will:
# - Create a systemd service
# - Start the tunnel automatically
# - Configure auto-restart on failure
```

#### Verify Tunnel is Running

```bash
# Check service status
sudo systemctl status cloudflared

# Expected output: "active (running)"

# Check tunnel connectivity
cloudflared tunnel info <your-tunnel-id>

# View live logs
sudo journalctl -u cloudflared -f
```

✅ **Success indicators:**

- Status shows "active (running)"
- Logs show "Registered tunnel connection"
- `tunnel info` shows "Connectors: 1"

**Learn More:**

- [Run as a service](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/configure-tunnels/local-management/as-a-service/)

---

## 🔷 Part 2: Kubernetes Service Account Setup

### Why Use a Service Account?

Pre-create both application namespaces with an administrator identity. Configure
each environment with its own deployer ServiceAccount. The Role allows Helm to
manage chart resources and release Secrets in that application namespace. A
separate Role grants ConfigMap access in `default` for Cloudflare tunnel locks.

```bash
REPO_NAME=your-repository-name

for app_namespace in "$REPO_NAME-staging" "$REPO_NAME"; do
  kubectl create namespace "$app_namespace"
  sed "s/APP_NAMESPACE/$app_namespace/g" docs/k8s/github-deployer-serviceaccount.yaml |
    kubectl apply -f -
done
```

On an existing cluster, reuse these namespaces. Provision a `ghcr-secret` in
each application namespace using a dedicated read-only registry credential.
For a private package, use a dedicated Docker config containing only that
credential.

```bash
kubectl -n "$REPO_NAME" create secret generic ghcr-secret \
  --type=kubernetes.io/dockerconfigjson \
  --from-file=.dockerconfigjson=/path/to/dedicated-ghcr-config.json
```

Repeat for the staging namespace. Use your cluster's ServiceAccount token
issuance and rotation process to supply a token for each `github-deployer`.
For a short-lived token, run `kubectl -n "$app_namespace" create token github-deployer`
and replace it before expiry. The workflow uses the Cloudflare-proxied API
hostname and verifies its public TLS certificate.

Verify the identity can list Helm Secrets in its own namespace and cannot
write workloads in the other environment or create namespaces.

```bash
kubectl auth can-i list secrets -n "$REPO_NAME-staging" \
  --as="system:serviceaccount:$REPO_NAME-staging:github-deployer"
kubectl auth can-i create deployments.apps -n "$REPO_NAME" \
  --as="system:serviceaccount:$REPO_NAME-staging:github-deployer"
kubectl auth can-i create namespaces \
  --as="system:serviceaccount:$REPO_NAME-staging:github-deployer"
```

### Kubernetes API audit policy

Record metadata for Secrets, TokenRequests, and CI service accounts. Kubernetes
applies the first matching rule, so put the credential rules above any existing
request or response body logging.

```yaml
apiVersion: audit.k8s.io/v1
kind: Policy
omitStages: ["RequestReceived"]
rules:
  - level: Metadata
    resources:
      - group: ""
        resources: ["secrets", "serviceaccounts/token"]
      - group: "authentication.k8s.io"
        resources: ["tokenreviews"]
  - level: Metadata
    userGroups: ["system:serviceaccounts"]
  - level: Metadata
    verbs: ["create", "update", "patch", "delete", "deletecollection"]
```

Save the policy to `/etc/kubernetes/audit-policy.yaml` and configure K3s:

```yaml
kube-apiserver-arg:
  - "audit-policy-file=/etc/kubernetes/audit-policy.yaml"
  - "audit-log-path=/var/log/kubernetes/audit.log"
  - "audit-log-maxage=30"
  - "audit-log-maxbackup=10"
  - "audit-log-maxsize=100"
```

Restart K3s during a maintenance window and verify the audit log contains the
expected actor, namespace, verb, and resource. If an older policy captured
Secret bodies, restrict access to those logs and rotate the affected credentials.

## 🔷 Part 3: GitHub Environments

Create `staging` and `production` under **Settings → Environments**. Restrict
both environments to branch `main` and protect that branch with required review.
Configure required reviewers for production and enable prevention of self-review.

Set these **environment secrets** independently for each environment:

| Secret | Value |
|---|---|
| `KUBECONFIG_SERVER` | HTTPS API URL for the target cluster |
| `KUBECONFIG_TOKEN` | Token for the target namespace's deployer ServiceAccount |
| `CLOUDFLARE_API_TOKEN` | Token scoped to the stable deployment tunnel and DNS zone |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account ID for the stable deployment tunnel |
| `CLOUDFLARE_TUNNEL_ID` | Stable deployment tunnel ID |

Set `CLOUDFLARE_DOMAIN` as a GitHub variable. Keep DHI pull credentials in
repository secrets, since the build runs on feature branches. Use the separate
preview credential names and resources in [Preview isolation](preview-isolation.md).

For migration, move stable credentials into the protected environments and
remove all corresponding repository and organization secrets accessible to
feature workflows. Issue fresh scoped credentials, revoke the old shared
Kubernetes and Cloudflare tokens, and remove the old cluster-wide deployer
binding after the scoped identities are working. Pause old tunnel writers
before changing the lock namespace and verify no write is still in flight.
Coordinate the lock namespace change with every repository sharing the tunnel.

### Stable registry access

The stable GHCR package is `ghcr.io/OWNER/REPOSITORY`. Branch builds publish
to `ghcr.io/OWNER/REPOSITORY-preview` using their workflow token. In the stable
package settings, disable inherited repository permissions and set this
repository's **Manage Actions access** entry to **Read**. Remove any existing
write or admin grants for this repository on the stable package. The scan,
deploy, and rollback workflows use this read access.

Create a `stable-registry` GitHub Environment restricted to branch `main`.
Set the `STABLE_GHCR_USERNAME` environment variable and add the
`STABLE_GHCR_PUBLISH_TOKEN` environment secret. Use a dedicated account with
write access to the stable package and a classic token with `write:packages`.
Keep the token in this environment. The preview workflow uses a separate
package and does not need this credential.

Complete the package permission change when switching to the new workflows.
The old main workflow uses its default token to publish, so it cannot publish
after its package access drops to Read.

### Rollback targets

The deploy job labels a Helm revision after Kubernetes confirms the rollout.
The rollback job requires that label and the image digest saved in the revision,
then verifies and labels the restored revision. Older unverified or tag-only
revisions are ineligible. For those releases, redeploy a trusted image digest
through the stable deployment flow to establish a verified revision.

## Registry retention

Enable the weekly cleanup once staging, production, and preview deployments
use the new workflows and any legacy previews on the stable cluster are gone.
Create the `github-deploy-locks` namespace on the stable cluster. Apply
[the stable reader](k8s/image-retention-reader.yaml) to each of the two
stable app namespaces after applying its deployer manifest. It grants lock access
to the deployer and retention reader. Replace
`APP_NAMESPACE` as in the stable setup. Apply
[the preview reader](k8s/preview-image-retention-reader.yaml) to the dedicated
preview cluster after the preview deployer manifest.

Create a `registry-retention` GitHub Environment restricted to `main`. Add
`RETENTION_PRODUCTION_KUBE_SERVER`, `RETENTION_STAGING_KUBE_SERVER`, and
`RETENTION_PREVIEW_KUBE_SERVER` with the respective HTTPS API endpoints.
Set the matching `RETENTION_PRODUCTION_KUBE_TOKEN`,
`RETENTION_STAGING_KUBE_TOKEN`, and `RETENTION_PREVIEW_KUBE_TOKEN` to credentials
for the corresponding `image-retention-reader` identities. These identities can
list Helm release Secrets, so protect them as you would stable deploy credentials.

Add the `REGISTRY_RETENTION_TOKEN` environment secret. Use a dedicated account
with admin access to both GHCR packages and a classic token with
`read:packages` and `delete:packages`. Keep the default repository workflow
token at Read on the stable package.

Run the workflow manually with `dry_run` selected and verify the plan for
both packages. Wait for any in-flight deployments and rollbacks to finish, then
set `REGISTRY_RETENTION_ENABLED=true` as a repository variable to enable deletion
and require stable deployments and rollbacks to take the same locks. Use the
repository value across environments. Cleanup preserves live and
Helm revision images, the newest three registry versions with `main-<sha>` tags,
untagged versions, and versions with mutable tags. It only considers versions
with commit tags that have been untouched for more than 31 days. All three
cluster inventories and both registry inventories must succeed before deletion.

Use the repository workflows for deployments and rollbacks while cleanup is
enabled. If you manage this package's images from another cluster, add that
cluster to the protected inventory before enabling cleanup. Pause the workflow
before making manual changes outside its coordination locks. If an interrupted
run leaves an `image-retention-*` ConfigMap in `github-deploy-locks`, verify its
owning run has stopped before removing the lock on the affected cluster.
Check that all writers have migrated before enabling the schedule.

## 🔷 Part 4: Verification

### Test Feature Branch Deployment

1. **Create a test feature branch:**

```bash
git checkout -b test-deployment
git push -u origin test-deployment
```

2. **Monitor GitHub Actions:**
   - Go to **Actions** tab in your repository
   - Watch the "Feature Branch Deploy" workflow
   - Expected steps:
     - ✅ Checkout code
     - ✅ Build and test
     - ✅ Build Docker image
     - ✅ Allocate port (e.g., 3100)
     - ✅ Deploy to Kubernetes
     - ✅ Configure Cloudflare tunnel route
     - ✅ Comment deployment URL on PR (if PR exists)

3. **Check deployment URL:**
   - Find the URL in workflow logs or PR comment
   - Format: `https://test-deployment.yourdomain.com`

---

### Verify Cloudflare Tunnel Routes

Check that your tunnel routes are configured correctly:

```bash
# Using curl with your credentials
curl -X GET \
  "https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/cfd_tunnel/<TUNNEL_ID>/configurations" \
  -H "Authorization: Bearer <API_TOKEN>" \
  -H "Content-Type: application/json" | jq '.result.config.ingress'
```

**Expected output:**

```json
[
  {
    "hostname": "test-deployment.yourdomain.com",
    "service": "http://localhost:3100"
  },
  {
    "service": "http_status:404"
  }
]
```

---

### Test Application Access

Open your browser to:

```
https://test-deployment.yourdomain.com
```

✅ **Success:** Your Next.js application loads
❌ **Failure:** See [Troubleshooting](#-troubleshooting) section

---

### Verify Port Allocation

Read the NodePort from the preview Service in the dedicated preview cluster.
The deploy job reports the preview namespace, release and URL.

```bash
kubectl -n "$PREVIEW_NAMESPACE" get service "$PREVIEW_RELEASE" \
  -o jsonpath='{.spec.ports[?(@.name=="http")].nodePort}'
```

## 🔧 Troubleshooting

If the workflow reports a missing credential, check the exact name and scope
in [GitHub Environments](#-part-3-github-environments) or
[Preview isolation](preview-isolation.md).

### Preview names and migration

Deploy and cleanup use `.github/scripts/preview_identity.py`. It derives namespace,
release, and hostname names from the full repository name and the original branch
name. A hash keeps names distinct after case conversion or truncation. The deploy
job reports the resulting preview URL.

Existing previews keep their old resources until they are removed. After updating
the workflows, redeploy active branches to create previews under the new names.
Verify ownership of each old Helm release, namespace, route, and DNS record before
removing it. Old branch-only namespace names can be shared by multiple repositories,
so the new cleanup workflow deliberately leaves them alone.

### Concurrent tunnel updates and lock recovery

Every tunnel update and removal runs through `.github/scripts/tunnel_route.py`.
The helper locks each tunnel while reading and writing its configuration. It
uses a ConfigMap in `default` on the stable or dedicated preview cluster. All
writers for the same tunnel must use the same cluster and namespace. Coordinate
the switch back to `default` if any writers already use `github-deploy-locks`.

Update every repository writing to the same tunnel to use this helper and the same
cluster. GitHub concurrency groups alone cannot coordinate different repositories.
Dashboard edits and other external writers also need coordination.

A failed or interrupted update retains its lock because the remote write outcome
may be uncertain. The workflow logs the lock name. Before recovering it, stop the
owning run and confirm no request from that run can still complete. Inspect the
current tunnel configuration, then remove that specific lock and rerun the job.

```bash
kubectl get configmap "$LOCK_NAME" -n "$LOCK_NAMESPACE" -o yaml
kubectl delete configmap "$LOCK_NAME" -n "$LOCK_NAMESPACE"
```

### Issue: Cloudflare tunnel not connecting

**Symptom:** Tunnel status shows as "down" or "inactive"

**Solution:**

```bash
# Check service status on your server
sudo systemctl status cloudflared

# View recent logs
sudo journalctl -u cloudflared -n 50

# Restart tunnel
sudo systemctl restart cloudflared

# Check tunnel info
cloudflared tunnel info <tunnel-id>
```

**Common causes:**

- Token expired or invalid
- Network connectivity issues
- Tunnel not started as service

---

### Issue: "Connection refused" when accessing deployed app

**Symptom:** Browser shows connection error or 502 Bad Gateway

**Possible causes:**

1. NodePort not accessible on Kubernetes node
2. Cloudflare tunnel pointing to wrong port
3. Application pod not running

**Solution:**

```bash
# 1. Check pod is running
kubectl get pods -n nextjs-<branch-name>

# Expected: STATUS = Running

# 2. Check service and nodePort
kubectl get svc -n nextjs-<branch-name>

# Note the NodePort (e.g., 3100)

# 3. Test port locally on K8s node
curl http://localhost:<nodePort>

# Should return HTML or JSON

# 4. Check Cloudflare tunnel configuration
curl -X GET \
  "https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/cfd_tunnel/<TUNNEL_ID>/configurations" \
  -H "Authorization: Bearer <API_TOKEN>" | jq
```

---

### Issue: DNS not resolving

**Symptom:** `nslookup` or `dig` fails to resolve subdomain

**Solution:**

1. **Verify Cloudflare manages DNS:**
   - Go to Cloudflare Dashboard → Select domain → DNS
   - Ensure nameservers point to Cloudflare

2. **Wait for propagation:**
   - DNS changes can take 1-5 minutes
   - Use `dig @1.1.1.1 feature-branch.yourdomain.com` to query Cloudflare directly

3. **Check CNAME record:**
   - DNS → Records
   - Should see CNAME for `feature-branch` pointing to `<tunnel-id>.cfargotunnel.com`

---

### Kubernetes API or NodePort failure

Check that the workflow's API endpoint has a valid public TLS certificate and
that its environment token is current. For port allocation, inspect the
Service and cluster events. Kubernetes releases a preview NodePort when the
Service is deleted. Confirm the tunnel route is gone before deleting the Service
during recovery.

## 🔒 Security Best Practices

### 1. Rotate API Tokens Regularly

- Create new Cloudflare API token every **90 days**
- Update GitHub secret immediately
- Revoke old token after verification

### 2. Use Least Privilege Principle

- Cloudflare token should **only** have:
  - `Account → Cloudflare Tunnel → Edit`
  - `Zone → DNS → Edit`
- Don't use Global API Key (too permissive)

### 3. Enable GitHub Environment Protection

- Require manual approval for production
- Restrict deployment branches
- Use wait timers for critical changes

### 4. Backup Critical Configuration

Store securely (e.g., password manager):

- Cloudflare Tunnel ID
- Cloudflare Account ID
- Tunnel installation token (for disaster recovery)

### 5. Monitor Tunnel Health

- Set up Cloudflare alerts for tunnel disconnections
- Monitor systemd service: `sudo systemctl status cloudflared`
- Check Cloudflare audit logs regularly

### 6. Secure Kubernetes Access

- Use service accounts with minimal RBAC permissions
- Rotate kubeconfig certificates periodically
- Consider using short-lived tokens instead of static kubeconfig

### 7. Audit Access Logs

- Review GitHub Actions logs regularly
- Check Cloudflare audit logs for API usage
- Monitor unexpected tunnel route changes

**Learn More:**

- [Cloudflare Security Best Practices](https://developers.cloudflare.com/fundamentals/basic-tasks/protect-your-origin-server/)
- [GitHub Security Hardening](https://docs.github.com/en/actions/security-guides/security-hardening-for-github-actions)

---

## 📚 Additional Resources

### Cloudflare Resources

- [Cloudflare Tunnel Documentation](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
- [Tunnel Configuration](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/configure-tunnels/)
- [API Documentation](https://developers.cloudflare.com/api/)
- [Zero Trust Dashboard](https://one.dash.cloudflare.com/)

### GitHub Actions Resources

- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [Encrypted Secrets](https://docs.github.com/en/actions/security-guides/encrypted-secrets)
- [Environment Variables](https://docs.github.com/en/actions/learn-github-actions/variables)
- [Workflow Syntax](https://docs.github.com/en/actions/using-workflows/workflow-syntax-for-github-actions)

### Kubernetes Resources

- [Kubernetes ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)
- [Services and NodePorts](https://kubernetes.io/docs/concepts/services-networking/service/)
- [kubectl Cheat Sheet](https://kubernetes.io/docs/reference/kubectl/cheatsheet/)

### Related Documentation

- [Vault Secrets Management](./VAULT_SECRETS_MANAGEMENT.md) - For production secret management
- [CI/CD Pipeline Overview](../README.md) - Project overview and architecture

---

## 🎉 Next Steps

After completing this setup:

1. ✅ Test feature branch deployment
2. ✅ Verify application is accessible via Cloudflare subdomain
3. ✅ Set up production environment with reviewers
4. ✅ Configure Vault for production secrets (see VAULT_SECRETS_MANAGEMENT.md)
5. ✅ Test full CI/CD pipeline with a pull request
6. ✅ Document your specific domain and tunnel configuration for team members

---

## 💬 Support

If you encounter issues:

1. Check the [Troubleshooting](#-troubleshooting) section
2. Review GitHub Actions logs for error messages
3. Check Cloudflare Tunnel logs: `sudo journalctl -u cloudflared -f`
4. Verify all secrets and variables are configured correctly

For Cloudflare-specific issues, consult the [Cloudflare Community](https://community.cloudflare.com/).
