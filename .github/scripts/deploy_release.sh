#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=.github/scripts/helm_release.sh
source "$(dirname "${BASH_SOURCE[0]}")/helm_release.sh"

scope=$1
release=$2
namespace=$3

if [[ ! "$IMAGE_DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "::error::Expected a scanned OCI image digest"
  exit 1
fi

case "$scope" in
  preview)
    overlay=feature
    ;;
  staging | production)
    overlay=$scope
    ;;
  *)
    echo "::error::Unknown deployment scope: $scope"
    exit 1
    ;;
esac

docker buildx imagetools inspect "$IMAGE_REPOSITORY@$IMAGE_DIGEST" >/dev/null
helm upgrade --install "$release" ./helm/nextjs-app \
  -n "$namespace" \
  -f "./helm/nextjs-app/values-$overlay.yaml" \
  --set-string "image.repository=$IMAGE_REPOSITORY" \
  --set-string "image.tag=$IMAGE_TAG" \
  --set-string "image.digest=$IMAGE_DIGEST" \
  --server-side=false --wait=legacy --timeout 10m

if [[ "$scope" == preview ]]; then
  kubectl rollout status "deployment/$release" -n "$namespace" --timeout=1m
else
  mark_verified_rollout "$release" "$namespace"
fi
