#!/usr/bin/env bash
set -euo pipefail

if [[ ! "$REVISION" =~ ^[1-9][0-9]*$ ]]; then
  echo "::error::Enter a positive Helm revision number"
  exit 1
fi

history=$(helm history nextjs-app -n "$NAMESPACE" -o json)
if ! jq -e --argjson revision "$REVISION" '
  any(.[]; .revision == $revision and (.status == "superseded" or .status == "deployed"))
  and ($revision < ([.[].revision] | max))
' <<< "$history" >/dev/null; then
  echo "::error::Select a previously deployed Helm revision"
  exit 1
fi

manifest=$(helm get manifest nextjs-app -n "$NAMESPACE" --revision "$REVISION")
images=$(sed -nE 's/^[[:space:]]*image:[[:space:]]*"?([^"[:space:]]+)"?[[:space:]]*$/\1/p' <<< "$manifest")
if [[ -z "$images" ]]; then
  echo "::error::The revision has no container image"
  exit 1
fi

repository=$(printf '%s' "$GITHUB_REPOSITORY" | tr '[:upper:]' '[:lower:]')
expected="ghcr.io/$repository"
while IFS= read -r image; do
  case "$image" in
    "$expected":* | "$expected"@sha256:*) ;;
    *) echo "::error::Unexpected image repository in revision $REVISION"; exit 1 ;;
  esac
  docker buildx imagetools inspect "$image" >/dev/null
done <<< "$images"

helm rollback nextjs-app "$REVISION" -n "$NAMESPACE" --server-side=false --wait=legacy --timeout 10m
