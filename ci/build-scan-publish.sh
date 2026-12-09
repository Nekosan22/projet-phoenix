#!/usr/bin/env bash
set -euo pipefail

IMAGE_PREFIX="${IMAGE_PREFIX,,}"

API="$IMAGE_PREFIX/api:$IMAGE_SHA"
WEB="$IMAGE_PREFIX/web:$IMAGE_SHA"

mkdir -p reports
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -rf "$DOCKER_CONFIG"' EXIT

printf '%s' "$REGISTRY_PASSWORD" | docker login "$REGISTRY" -u "$REGISTRY_USER" --password-stdin

docker build --build-arg APP_VERSION="$IMAGE_SHA" -t "$API" backend/
docker build -t "$WEB" frontend/

for component in api web; do
  img="$IMAGE_PREFIX/$component:$IMAGE_SHA"
  trivy image --format json --output "reports/$component.json" "$img"
  trivy image --exit-code 1 --severity CRITICAL "$img"
done

docker push "$API"
docker push "$WEB"