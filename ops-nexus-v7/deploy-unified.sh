#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]] || { echo 'Run as root'; exit 1; }
R=$(cd "$(dirname "$0")/.." && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
CA=/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt
URL=https://nexus.phoenix.lab:8443
NAME=phoenix-nexus-v6
exec 9>/run/lock/phoenix-nexus-unified.lock
flock -n 9 || { echo 'Concurrent deployment';exit 1; }
systemctl is-active --quiet phoenix-nexus.service
systemctl is-active --quiet nexus-v7.service
docker inspect "$NAME" | python3 -c 'import json,sys; m={x["Destination"]:x["Source"] for x in json.load(sys.stdin)[0]["Mounts"]}; assert m.get("/usr/share/nginx/html")==sys.argv[1],"Unexpected gateway mount"' "$P"
python3 - "$R" "$P" <<'PY'
import sys,json,hashlib
from pathlib import Path
r,p=map(Path,sys.argv[1:]);base=json.loads((r/'ops-nexus-v7/unified-base.json').read_text())
for name,expected in base.items():
    assert hashlib.sha256((p/name).read_bytes()).hexdigest()==expected,name+' differs from deployed Ultimate baseline; abort'
for name in ['index.html','app.js','style.css','nexus4.js','nexus5.js']:
    assert (p/name).read_bytes()==(r/'frontend'/name).read_bytes(),name+' drift; abort'
PY
for f in nexus7.js nexus7.css; do
 expected=$(sha256sum "$R/frontend/$f" | awk '{print $1}')
 for h in staging.phoenix.lab app.phoenix.lab; do
  actual=$(curl -fsS --max-time 10 "http://$h/$f" | sha256sum | awk '{print $1}')
  [[ $expected == "$actual" ]] || { echo "$h/$f not promoted; gateway unchanged";exit 1; }
 done
done
python3 "$R/ops-nexus-v7/smoke-docs.py" --web-only
B=$(mktemp -d /root/phoenix-p1/nexus-v7-unified-backup.XXXXXXXX)
cp -p "$P/nexus7.js" "$P/nexus7.css" "$B/"
cat > "$B/rollback.sh" <<'ROLLBACK'
#!/usr/bin/env bash
set -Eeuo pipefail
B=$(cd "$(dirname "$0")" && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
for f in nexus7.css nexus7.js;do
 tmp=$(mktemp "$P/.restore-XXXXXX");install -m 644 "$B/$f" "$tmp";mv -f "$tmp" "$P/$f"
done
echo 'Previous Ultimate interface restored. Browser: Ctrl+F5.'
ROLLBACK
chmod 700 "$B/rollback.sh"
trap 'rc=$?;trap - ERR;echo "Rollback frontend: $B" >&2;bash "$B/rollback.sh" || echo "ROLLBACK FAILED" >&2;exit "$rc"' ERR
for f in nexus7.css nexus7.js; do
 tmp=$(mktemp "$P/.unified-XXXXXX");install -m 644 "$R/frontend/$f" "$tmp";mv -f "$tmp" "$P/$f"
 expected=$(sha256sum "$R/frontend/$f" | awk '{print $1}')
 actual=$(curl -fsS --max-time 10 --cacert "$CA" "$URL/$f" | sha256sum | awk '{print $1}')
 [[ $expected == "$actual" ]]
done
mkdir -p /root/phoenix-ci/preuves
# All original smoke tests remain valid, as the legacy module labels are retained.
(
 python3 "$R/ops-nexus-v7/smoke.py" &&
 python3 "$R/ops-nexus-v7/smoke-advanced.py" &&
 python3 "$R/ops-nexus-v7/smoke-ultimate.py" &&
 python3 "$R/ops-nexus-v7/smoke-docs.py"
) | tee /root/phoenix-ci/preuves/nexus-unified-smoke.txt
trap - ERR
printf 'NEXUS UNIFIED DEPLOYED\nRollback gateway: bash %s/rollback.sh\n' "$B"
