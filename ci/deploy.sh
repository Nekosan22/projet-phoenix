#!/usr/bin/env bash
set -euo pipefail

export KUBECONFIG="$1"
NS="$2"
URL="$3"

case "$NS" in
  phoenix-staging|phoenix-prod) ;;
  *) echo "Namespace invalide: $NS" >&2; exit 2 ;;
esac

k() { kubectl -n "$NS" "$@"; }

# 1. Capture des anciennes images par nom de conteneur avant mutation
old_api=$(k get deploy api -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].image}')
old_web=$(k get deploy web -o jsonpath='{.spec.template.spec.containers[?(@.name=="web")].image}')

if [ -z "$old_api" ] || [ -z "$old_web" ]; then
  echo "Impossible de recuperer les images actuelles de api ou web" >&2
  exit 2
fi

# 2. Nouvelles images publiees sur GitHub Container Registry (ghcr.io)
API="$IMAGE_PREFIX/api:$IMAGE_SHA"
WEB="$IMAGE_PREFIX/web:$IMAGE_SHA"

rollback() {
  echo 'Echec de release : restauration des images precedentes'
  k set image deploy/api api="$old_api" || return 1
  k set image deploy/web web="$old_web" || return 1
  k rollout status deploy/api --timeout=120s || return 1
  k rollout status deploy/web --timeout=120s || return 1
  bash ci/smoke.sh "$URL" || return 1
}

release() {
  k set image deploy/api api="$API" &&
  k set image deploy/web web="$WEB" &&
  k rollout status deploy/api --timeout=120s &&
  k rollout status deploy/web --timeout=120s &&
  bash ci/smoke.sh "$URL" "$IMAGE_SHA"
}

if ! release; then
  if ! rollback; then
    echo 'ROLLBACK EN ECHEC : intervention manuelle requise' >&2
    exit 2
  fi
  echo 'Rollback OK ; release refusee'
  exit 1
fi

echo 'Release validee'