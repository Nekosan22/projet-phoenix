#!/usr/bin/env bash
set -euo pipefail

URL="$1"
SHA="${2:-}"

# Vérification des endpoints critiques
for path in / /healthz /readyz /api/tickets; do
  curl -fsS --connect-timeout 3 --max-time 8 "$URL$path" >/dev/null
done

# Vérification du commit déployé
actual=$(curl -fsS --max-time 8 "$URL/api/version" | jq -er .version)
if [ -n "$SHA" ] && [ "$actual" != "$SHA" ]; then
  echo "Version inattendue: $actual (attendu: $SHA)" >&2
  exit 1
fi

echo "Smoke OK: $actual"