#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]] || exit 1
R=$(cd "$(dirname "$0")/.." && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
C=/root/phoenix-p1/nexus-v6/gateway/nginx.conf
CA=/root/phoenix-p1/nexus-v6/gateway/tls/ca.crt
URL=https://nexus.phoenix.lab:8443
N=phoenix-nexus-v6
exec 9>/run/lock/nexus-v8.lock;flock -n 9
[[ ! -e /etc/systemd/system/nexus-v8.service ]] || { echo 'Already installed; stop';exit 1; }
docker inspect "$N" | python3 -c 'import json,sys;m={x["Destination"]:x["Source"] for x in json.load(sys.stdin)[0]["Mounts"]};assert m.get("/etc/nginx/conf.d/default.conf")==sys.argv[1] and m.get("/usr/share/nginx/html")==sys.argv[2]' "$C" "$P"
for f in nexus7.js nexus7.css;do
 expected=$(sha256sum "$R/frontend/$f"|cut -d' ' -f1)
 for h in staging.phoenix.lab app.phoenix.lab;do
  [[ $(curl -fsS --max-time 10 "http://$h/$f"|sha256sum|cut -d' ' -f1) == "$expected" ]] || { echo "$h not promoted";exit 1; }
 done
 # New source must be a strict append of live Unified, so no overwritten customisations.
 python3 - "$P/$f" "$R/frontend/$f" <<'PY'
import sys
from pathlib import Path
old,new=map(lambda x:Path(x).read_bytes(),sys.argv[1:]);assert new.startswith(old+b'\n'), 'Gateway asset differs from Unified'
PY
done
B=$(mktemp -d /root/phoenix-p1/nexus-v8-backup.XXXXXXXX)
cp -p "$C" "$B/nginx.conf";cp -p "$P/nexus7.js" "$P/nexus7.css" "$B/"
cat > "$B/rollback.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
B=$(cd "$(dirname "$0")" && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
C=/root/phoenix-p1/nexus-v6/gateway/nginx.conf
cat "$B/nginx.conf" > "$C"
for f in nexus7.js nexus7.css;do t=$(mktemp "$P/.v8-XXXXXX");install -m 644 "$B/$f" "$t";mv "$t" "$P/$f";done
docker exec phoenix-nexus-v6 nginx -e stderr -t
docker exec phoenix-nexus-v6 nginx -s reload
systemctl disable --now nexus-v8.service || true
rm -f /etc/systemd/system/nexus-v8.service
systemctl daemon-reload
echo 'Unified restored; Infinity database retained.'
EOF
chmod 700 "$B/rollback.sh"
trap 'rc=$?;trap - ERR;bash "$B/rollback.sh" || echo "ROLLBACK FAILED" >&2;exit "$rc"' ERR
id nexus-v8 >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin nexus-v8
install -d -m 755 /opt/nexus-v8 /etc/nexus-v8
install -d -m 700 -o nexus-v8 -g nexus-v8 /var/lib/nexus-v8
install -m 644 "$R/ops-nexus-v8/service.py" /opt/nexus-v8/service.py
install -m 644 "$R/ops-nexus-v8/nexus-v8.service" /etc/systemd/system/nexus-v8.service
systemctl daemon-reload;systemctl enable --now nexus-v8.service
python3 - "$C" "$R/ops-nexus-v8/nginx-v8.conf" <<'PY'
from pathlib import Path
import sys,re
p,f=map(Path,sys.argv[1:]);s=p.read_text();assert 'BEGIN NEXUS INFINITY' not in s
s,n=re.subn(r'(?m)^(\s*server\s*\{)',lambda m:m.group(1)+'\n'+f.read_text(),s,count=1);assert n==1;p.write_text(s)
PY
docker exec "$N" nginx -e stderr -t;docker exec "$N" nginx -s reload
for f in nexus7.js nexus7.css;do t=$(mktemp "$P/.v8-XXXXXX");install -m 644 "$R/frontend/$f" "$t";mv "$t" "$P/$f";done
sleep 2
[[ $(curl -sS --cacert "$CA" -o /dev/null -w '%{http_code}' "$URL/nexus-v8/state") == 401 ]]
[[ $(curl -sS --cacert "$CA" -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{}' "$URL/nexus-v8/login") == 403 ]]
for f in nexus7.js nexus7.css;do [[ $(curl -fsS --cacert "$CA" "$URL/$f"|sha256sum|cut -d' ' -f1) == $(sha256sum "$R/frontend/$f"|cut -d' ' -f1) ]];done
for s in smoke.py smoke-advanced.py smoke-ultimate.py smoke-docs.py;do python3 "$R/ops-nexus-v7/$s";done
trap - ERR
printf 'NEXUS V8 INSTALLED — create individual accounts before login\nRollback: bash %s/rollback.sh\n' "$B"
