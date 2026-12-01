"""Prune old commit-tagged versions after checking live workloads and Helm history."""

import base64
import gzip
import json
import os
import re
import subprocess
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone

from deployment_lock import deployment_lock


DIGEST = r"sha256:[0-9a-f]{64}"
TAG = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
COMMIT_TAG = re.compile(r"[a-z0-9_.-]+-[0-9a-f]{40}")
WORKLOADS = "pods,deployments,replicasets,statefulsets,daemonsets,replicationcontrollers,jobs,cronjobs"
SCOPES = ("production", "staging", "preview")


def json_command(*command):
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True, timeout=90)
    return json.loads(result.stdout)


def release_manifests(secret):
    # Kubernetes stores base64 fields, and Helm adds its own base64 + gzip encoding.
    encoded = base64.b64decode(secret["data"]["release"], validate=True)
    payload = base64.b64decode(encoded, validate=True)
    release = json.loads(gzip.decompress(payload) if payload.startswith(b"\x1f\x8b") else payload)
    return [release["manifest"], *[hook["manifest"] for hook in (release.get("hooks") or [])]]


def protected_refs(kubeconfig, namespace_args, image):
    kubectl = ["kubectl", "--kubeconfig", kubeconfig, "--request-timeout=40s"]
    workloads = json_command(*kubectl, "get", WORKLOADS, *namespace_args, "-o", "json")
    secrets = json_command(*kubectl, "get", "secrets", *namespace_args, "-l", "owner=helm", "-o", "json")

    # Match complete references, including chart hooks and older tag-only releases.
    reference = re.compile(
        rf"(?<![\w./-]){re.escape(image)}(?::({TAG}))?(?:@({DIGEST}))?(?![\w./:@-])"
    )
    workload_data = json.dumps(workloads["items"])
    documents = [workload_data]
    for secret in secrets["items"]:
        documents.extend(release_manifests(secret))

    tags = {"latest"}
    digests = set(re.findall(DIGEST, workload_data))
    for document in documents:
        for match in reference.finditer(document):
            tag, digest = match.groups()
            if tag:
                tags.add(tag)
            if digest:
                digests.add(digest)
    return tags, digests


def parse_version(version):
    tags = version["metadata"]["container"]["tags"]
    digest = version["name"]
    identifier = version["id"]
    if not isinstance(identifier, int) or identifier < 1 or not re.fullmatch(DIGEST, digest):
        raise ValueError("Unexpected container package version format")
    if not isinstance(tags, list) or any(not re.fullmatch(TAG, tag) for tag in tags):
        raise ValueError("Unexpected container package tag format")
    updated = datetime.fromisoformat(version["updated_at"])
    if updated.tzinfo is None:
        raise ValueError("Container version timestamp has no timezone")
    return identifier, digest, frozenset(tags), updated


def candidates(versions, protected_tags, protected_digests, now):
    newest_first = sorted(map(parse_version, versions), key=lambda item: item[3], reverse=True)
    # Reserve recent registry versions even if they were never deployed.
    recent_main = [version[0] for version in newest_first
                   if any(tag.startswith("main-") and COMMIT_TAG.fullmatch(tag) for tag in version[2])][:3]
    cutoff = now - timedelta(days=31)
    return [
        version for version in reversed(newest_first)
        if version[0] not in recent_main
        and version[1] not in protected_digests
        and version[2].isdisjoint(protected_tags)
        and version[2]
        and all(COMMIT_TAG.fullmatch(tag) for tag in version[2])
        and version[3] < cutoff
    ]


def package_api(owner, repository):
    owner_type = json_command("gh", "api", f"users/{owner}")["type"]
    scope = {"Organization": "orgs", "User": "users"}[owner_type]
    return f"/{scope}/{owner}/packages/container/{repository.lower()}/versions"


def main():
    owner, repository = os.environ["GITHUB_REPOSITORY"].split("/")
    image = f"ghcr.io/{owner.lower()}/{repository.lower()}"
    endpoint = package_api(owner, repository)
    dry_run = os.environ["RETENTION_DRY_RUN"]
    if dry_run not in {"true", "false"}:
        raise ValueError("Expected an explicit registry retention mode")
    live_tags, live_digests = set(), set()
    with ExitStack() as locks:
        for scope in SCOPES:
            config = os.environ[f"RETENTION_{scope.upper()}_KUBECONFIG"]
            locks.enter_context(deployment_lock(scope, config))

        for scope, namespace_args in (
            ("production", ["-n", repository]),
            ("staging", ["-n", f"{repository}-staging"]),
            ("preview", ["--all-namespaces"]),
        ):
            config = os.environ[f"RETENTION_{scope.upper()}_KUBECONFIG"]
            tags, digests = protected_refs(config, namespace_args, image)
            live_tags.update(tags)
            live_digests.update(digests)

        pages = json_command("gh", "api", "--paginate", "--slurp", f"{endpoint}?per_page=100")
        if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
            raise ValueError("Unexpected response while listing package versions")
        versions = [version for page in pages for version in page]
        for version in candidates(versions, live_tags, live_digests, datetime.now(timezone.utc)):
            identifier, digest, tags, _updated = version
            print(f"Cleanup candidate {identifier} {digest}: {', '.join(sorted(tags))}", flush=True)
            if dry_run == "true":
                continue
            version_endpoint = f"{endpoint}/{identifier}"
            if parse_version(json_command("gh", "api", version_endpoint)) != version:
                raise RuntimeError("Container version changed during cleanup. Run inventory again.")
            subprocess.run(["gh", "api", "--method", "DELETE", version_endpoint], check=True, timeout=30)


if __name__ == "__main__":
    main()
