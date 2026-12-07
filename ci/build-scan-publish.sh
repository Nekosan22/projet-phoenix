#!/usr/bin/env bash
set -euo pipefail

API="$CI_REGISTRY_IMAGE/api:$CI_COMMIT_SHA"
WEB="$CI_REGISTRY_IMAGE/web:$CI_COMMIT_SHA"

mkdir -p reports

# Isolation des identifiants Docker (nettoyage automatique à la sortie du script)
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -rf "$DOCKER_CONFIG"' EXIT

printf '%s' "$CI_REGISTRY_PASSWORD" | docker login \
  "$CI_REGISTRY" -u "$CI_REGISTRY_USER" --password-stdin

# Build des deux images avec injection du SHA dans l'API
docker build --build-arg APP_VERSION="$CI_COMMIT_SHA" -t "$API" backend/
docker build -t "$WEB" frontend/

# Scan de sécurité Trivy avant publication
for component in api web; do
  img="$CI_REGISTRY_IMAGE/$component:$CI_COMMIT_SHA"
  # 1. Génération du rapport complet (inclut HIGH/CRITICAL) pour l'artifact GitLab
  trivy image --format json --output "reports/$component.json" "$img"
  # 2. Blocage strict si une faille CRITICAL est présente
  trivy image --exit-code 1 --severity CRITICAL "$img"
done

# Publication uniquement si les scans passent
docker push "$API"
docker push "$WEB"