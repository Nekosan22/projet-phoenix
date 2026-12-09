#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT=$(cd "$(dirname "$0")" && pwd)
P=/root/sre-preparation/monitoring/alerts.yml
C=monitoring-prometheus-1
[[ $EUID == 0 && -f "$P" ]]
docker inspect "$C" | python3 -c 'import json,sys; assert any(x["Source"]==sys.argv[1] and x["Destination"]=="/etc/prometheus/alerts.yml" for x in json.load(sys.stdin)[0]["Mounts"]),"Montage alerts.yml inattendu"' "$P"
if grep -q 'name: phoenix-sre-advanced' "$P"; then echo 'SRE rules already present; inspect before replacing'; exit 1; fi
python3 - "$P" <<'PY'
import sys,re
from pathlib import Path
s=Path(sys.argv[1]).read_text()
assert re.findall(r'^[^\s#][^\n]*',s,re.M)==['groups:'],'Structure alerts.yml inattendue'
PY
B=$(mktemp /root/phoenix-p1/alerts-before-twin.XXXXXXXX)
cp -p "$P" "$B"
rollback(){ cat "$B" > "$P"; docker kill --signal=HUP "$C" >/dev/null; }
trap 'rc=$?;trap - ERR;rollback || echo "Rollback a verifier" >&2;exit "$rc"' ERR
printf '\n' >> "$P"; cat "$ROOT/sre-rules.yaml" >> "$P"
docker exec "$C" promtool check config /etc/prometheus/prometheus.yml
docker kill --signal=HUP "$C" >/dev/null
ok=0
for i in {1..15}; do
 if curl -fsS --max-time 3 http://127.0.0.1:9090/api/v1/rules | jq -e 'any(.data.groups[]; .name=="phoenix-sre-advanced" and (.rules|length)==6)' >/dev/null; then ok=1;break;fi
 sleep 2
done
[[ $ok == 1 ]]
trap - ERR
mkdir -p /root/phoenix-ci/preuves
curl -fsS http://127.0.0.1:9090/api/v1/rules | jq '.data.groups[] | select(.name=="phoenix-sre-advanced")' > /root/phoenix-ci/preuves/sre-alert-rules.json
printf '6 SRE RULES LOADED. Backup: %s\n' "$B"
