#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=.github/scripts/helm_release.sh
source "$(dirname "${BASH_SOURCE[0]}")/helm_release.sh"

release=nextjs-app

if [[ ! "$REVISION" =~ ^[1-9][0-9]*$ ]]; then
  echo "::error::Enter a positive Helm revision number"
  exit 1
fi

history=$(helm history "$release" -n "$NAMESPACE" -o json)
if ! jq -e --argjson revision "$REVISION" '
  any(.[]; .revision == $revision and (.status == "superseded" or .status == "deployed"))
  and ($revision < ([.[].revision] | max))
' <<< "$history" >/dev/null; then
  echo "::error::Select a previously deployed Helm revision"
  exit 1
fi

verified=$(kubectl get secret "sh.helm.release.v1.$release.v$REVISION" -n "$NAMESPACE" \
  -o "jsonpath={.metadata.labels.$rollout_label}")
if [[ "$verified" != "$REVISION" ]]; then
  echo "::error::Select a revision with a verified rollout"
  exit 1
fi

manifest=$(helm get manifest "$release" -n "$NAMESPACE" --revision "$REVISION")
images=$(sed -nE 's/^[[:space:]]*image:[[:space:]]*"?([^"[:space:]]+)"?[[:space:]]*$/\1/p' <<< "$manifest")
if [[ -z "$images" ]]; then
  echo "::error::The revision has no container image"
  exit 1
fi

repository=$(printf '%s' "$GITHUB_REPOSITORY" | tr '[:upper:]' '[:lower:]')
expected="ghcr.io/$repository"
while IFS= read -r image; do
  case "$image" in
    "$expected":* | "$expected"@*) ;;
    *) echo "::error::Unexpected image repository in revision $REVISION"; exit 1 ;;
  esac
  if [[ ! "$image" =~ @sha256:[0-9a-f]{64}$ ]]; then
    echo "::error::Revision $REVISION has no pinned image digest"
    exit 1
  fi
  docker buildx imagetools inspect "$image" >/dev/null
done <<< "$images"

helm rollback "$release" "$REVISION" -n "$NAMESPACE" --server-side=false --wait=legacy --timeout 10m
mark_verified_rollout "$release" "$NAMESPACE"
