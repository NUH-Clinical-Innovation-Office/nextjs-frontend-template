"""Prune old commit-tagged versions after checking live workloads and Helm history."""

import base64
import gzip
import json
import os
import re
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import islice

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


def inventory(kubeconfig, namespace_args):
    kubectl = ["kubectl", "--kubeconfig", kubeconfig, "--request-timeout=40s"]
    workloads = json_command(*kubectl, "get", WORKLOADS, *namespace_args, "-o", "json")
    secrets = json_command(*kubectl, "get", "secrets", *namespace_args, "-l", "owner=helm", "-o", "json")

    workload_data = json.dumps(workloads["items"])
    manifests = [manifest for secret in secrets["items"] for manifest in release_manifests(secret)]
    return workload_data, manifests


def protected_refs(workload_data, manifests, image):
    # Match complete references, including chart hooks and older tag-only releases.
    reference = re.compile(
        rf"(?<![\w./-]){re.escape(image)}(?::({TAG}))?(?:@({DIGEST}))?(?![\w./:@-])"
    )
    tags = {"latest"}
    digests = set(re.findall(DIGEST, workload_data))
    for document in (workload_data, *manifests):
        for match in reference.finditer(document):
            tag, digest = match.groups()
            if tag:
                tags.add(tag)
            if digest:
                digests.add(digest)
    return tags, digests


@dataclass(frozen=True)
class PackageVersion:
    id: int
    digest: str
    tags: frozenset[str]
    updated_at: datetime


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
    return PackageVersion(identifier, digest, frozenset(tags), updated)


def candidates(versions, protected_tags, protected_digests, now):
    newest_first = sorted(map(parse_version, versions), key=lambda version: version.updated_at, reverse=True)
    # Reserve recent registry versions even if they were never deployed.
    main_versions = (
        version.id for version in newest_first
        if any(tag.startswith("main-") and COMMIT_TAG.fullmatch(tag) for tag in version.tags)
    )
    recent_main = set(islice(main_versions, 3))
    cutoff = now - timedelta(days=31)
    return [
        version for version in reversed(newest_first)
        if version.id not in recent_main
        and version.digest not in protected_digests
        and version.tags.isdisjoint(protected_tags)
        and version.tags
        and all(COMMIT_TAG.fullmatch(tag) for tag in version.tags)
        and version.updated_at < cutoff
    ]


def package_api(owner, repository):
    owner_type = json_command("gh", "api", f"users/{owner}")["type"]
    scope = {"Organization": "orgs", "User": "users"}[owner_type]
    return f"/{scope}/{owner}/packages/container/{repository.lower()}/versions"


def package_candidates(endpoint, protected_tags, protected_digests, now):
    pages = json_command("gh", "api", "--paginate", "--slurp", f"{endpoint}?per_page=100")
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("Unexpected response while listing package versions")
    versions = [version for page in pages for version in page]
    return candidates(versions, protected_tags, protected_digests, now)


def prune_package(endpoint, versions, dry_run):
    for version in versions:
        identifier = version.id
        tags = ", ".join(sorted(version.tags))
        print(f"Cleanup candidate at {endpoint}/{identifier} ({version.digest}): {tags}", flush=True)
        if dry_run:
            continue
        version_endpoint = f"{endpoint}/{identifier}"
        if parse_version(json_command("gh", "api", version_endpoint)) != version:
            raise RuntimeError("Container version changed during cleanup. Run inventory again.")
        subprocess.run(["gh", "api", "--method", "DELETE", version_endpoint], check=True, timeout=30)


def main():
    owner, repository = os.environ["GITHUB_REPOSITORY"].split("/")
    dry_run = os.environ["RETENTION_DRY_RUN"]
    if dry_run not in {"true", "false"}:
        raise ValueError("Expected an explicit registry retention mode")

    namespaces = {
        "production": ["-n", repository],
        "staging": ["-n", f"{repository}-staging"],
        "preview": ["--all-namespaces"],
    }
    configs = {scope: os.environ[f"RETENTION_{scope.upper()}_KUBECONFIG"] for scope in SCOPES}
    packages = (repository, f"{repository}-preview")
    now = datetime.now(timezone.utc)
    with ExitStack() as locks:
        for scope, config in configs.items():
            locks.enter_context(deployment_lock(scope, config))

        inventories = [inventory(config, namespaces[scope]) for scope, config in configs.items()]
        plans = {}
        for package in packages:
            image = f"ghcr.io/{owner.lower()}/{package.lower()}"
            live_tags, live_digests = set(), set()
            for workloads, manifests in inventories:
                tags, digests = protected_refs(workloads, manifests, image)
                live_tags.update(tags)
                live_digests.update(digests)
            endpoint = package_api(owner, package)
            plans[endpoint] = package_candidates(endpoint, live_tags, live_digests, now)

        for endpoint, versions in plans.items():
            prune_package(endpoint, versions, dry_run == "true")


if __name__ == "__main__":
    main()
