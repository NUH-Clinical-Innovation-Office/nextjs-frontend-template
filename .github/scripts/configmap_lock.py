"""Coordinate operations that share a Kubernetes cluster."""

import json
import os
import subprocess
import time
from contextlib import contextmanager


@contextmanager
def configmap_lock(name, namespace, timeout, *, kubeconfig=None, retain_on_error=False):
    kubectl = ["kubectl", "--kubeconfig", kubeconfig] if kubeconfig else ["kubectl"]
    manifest = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": namespace},
        "data": {
            "run": f"{os.environ.get('GITHUB_REPOSITORY', 'local')}/{os.environ.get('GITHUB_RUN_ID', 'local')}",
        },
    }
    deadline = time.monotonic() + timeout
    while True:
        result = subprocess.run(
            [*kubectl, "create", "-f", "-", "--request-timeout=15s"],
            input=json.dumps(manifest), text=True, capture_output=True, timeout=20,
        )
        if result.returncode == 0:
            break
        if "AlreadyExists" not in result.stderr:
            raise RuntimeError(f"Could not acquire lock {namespace}/{name}. Check ConfigMap permissions.")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Lock {namespace}/{name} is held. Check its run before recovering it.")
        time.sleep(1)

    release = True
    try:
        yield
    except BaseException:
        release = not retain_on_error
        if not release:
            print(f"Retaining lock {namespace}/{name}. Verify the owning run has stopped before recovery.")
        raise
    finally:
        if release:
            subprocess.run(
                [*kubectl, "delete", "configmap", name, "-n", namespace, "--request-timeout=15s"],
                check=True, capture_output=True, text=True, timeout=20,
            )
