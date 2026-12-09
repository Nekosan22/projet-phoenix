#!/usr/bin/env bash
set -euo pipefail

export KUBECONFIG="${1:?Kubeconfig obligatoire}"
NS="${2:?Namespace obligatoire}"
URL="${3:?URL obligatoire}"

IMAGE_PREFIX="${IMAGE_PREFIX,,}"

case "$NS" in
    phoenix-staging|phoenix-prod) ;;
    *) echo "Namespace interdit"; exit 2 ;;
esac

k() {
    kubectl -n "$NS" "$@"
}

echo "===== VERIFICATIONS ====="

test -s "$KUBECONFIG"

k auth can-i patch deployments --quiet

for app in api web; do
    k get deployment "$app" -o json |
        jq -e --arg app "$app" '
            .spec.template.spec |
            any(.imagePullSecrets[]?; .name == "registry-auth")
            and any(.containers[];
                .name == $app and
                .imagePullPolicy == "IfNotPresent"
            )
        ' >/dev/null
done

old_api=$(k get deploy api \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].image}')

old_web=$(k get deploy web \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="web")].image}')

OLD_SHA=$(curl -fsS --max-time 10 \
    "$URL/api/version" | jq -er .version)

test "${old_api##*:}" = "$OLD_SHA"
test "${old_web##*:}" = "$OLD_SHA"

API="$IMAGE_PREFIX/api:$IMAGE_SHA"
WEB="$IMAGE_PREFIX/web:$IMAGE_SHA"

echo "Ancienne version : $OLD_SHA"
echo "Nouvelle version : $IMAGE_SHA"

bash ci/smoke.sh "$URL" "$OLD_SHA"

rollback() {
    local failed=0

    echo "===== ROLLBACK ====="

    k set image deploy/api api="$old_api" || failed=1
    k set image deploy/web web="$old_web" || failed=1

    k rollout status deploy/api --timeout=180s || failed=1
    k rollout status deploy/web --timeout=180s || failed=1

    bash ci/smoke.sh "$URL" "$OLD_SHA" || failed=1

    return "$failed"
}

release() {
    k set image deploy/api api="$API" || return 1

    k rollout status deploy/api \
        --timeout=180s || return 1

    k set image deploy/web web="$WEB" || return 1

    k rollout status deploy/web \
        --timeout=180s || return 1

    bash ci/smoke.sh "$URL" "$IMAGE_SHA" || return 1
}

echo "===== DEPLOIEMENT $NS ====="

if release; then
    echo "RELEASE VALIDEE : $IMAGE_SHA"
else
    if rollback; then
        echo "ROLLBACK VALIDE : $OLD_SHA"
        exit 1
    else
        echo "ROLLBACK EN ECHEC : INTERVENTION REQUISE"
        exit 2
    fi
fi
