#!/usr/bin/env bash
set -euo pipefail

URL="${1:?URL obligatoire}"
URL="${URL%/}"
EXPECTED="${2:-}"

SUCCESS=0
DEADLINE=$((SECONDS + 120))

smoke_once() {
    local endpoint actual

    for endpoint in / /healthz /readyz /api/tickets; do
        curl -fsS --max-time 5 \
            "$URL$endpoint" >/dev/null || return 1
    done

    actual=$(curl -fsS --max-time 5 \
        "$URL/api/version" | jq -er .version) || return 1

    if [[ -n "$EXPECTED" && "$actual" != "$EXPECTED" ]]; then
        echo "Version incorrecte : $actual"
        return 1
    fi

    return 0
}

while (( SECONDS < DEADLINE )); do
    if smoke_once; then
        SUCCESS=$((SUCCESS + 1))
        echo "Smoke test OK : $SUCCESS/3"

        if (( SUCCESS >= 3 )); then
            echo "SERVICE VALIDE : $URL"
            exit 0
        fi
    else
        SUCCESS=0
        echo "Nouvelle tentative..."
    fi

    sleep 5
done

echo "ECHEC SMOKE TEST : $URL" >&2
exit 1
