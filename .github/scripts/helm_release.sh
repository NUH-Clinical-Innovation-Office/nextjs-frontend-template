#!/usr/bin/env bash

rollout_label=ci-rollout-verified

mark_verified_rollout() {
  local release=$1 target_namespace=$2 deployed_revision
  kubectl rollout status "deployment/$release" -n "$target_namespace" --timeout=1m
  deployed_revision=$(helm status "$release" -n "$target_namespace" -o json |
    jq -er 'select(.info.status == "deployed") | .version')
  # Helm copies labels during rollback. Bind verification to the revision.
  kubectl label secret "sh.helm.release.v1.$release.v$deployed_revision" -n "$target_namespace" "$rollout_label=$deployed_revision" --overwrite
}
