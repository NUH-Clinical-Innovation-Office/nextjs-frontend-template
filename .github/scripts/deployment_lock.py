"""Serialize Helm changes with registry retention for this repository."""

import argparse
import hashlib
import os
import signal
import subprocess

from configmap_lock import configmap_lock


def deployment_lock(scope, kubeconfig=None):
    repository = os.environ["GITHUB_REPOSITORY"].lower()
    suffix = hashlib.sha256(repository.encode()).hexdigest()[:16]
    return configmap_lock(
        f"image-retention-{scope}-{suffix}", "github-deploy-locks", 480, kubeconfig=kubeconfig,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scope", choices=("production", "staging", "preview"))
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error("missing deployment command")

    with deployment_lock(args.scope):
        subprocess.run(args.command, check=True)


if __name__ == "__main__":
    def terminate(_signal, _frame):
        raise SystemExit("Deployment interrupted")

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    main()
