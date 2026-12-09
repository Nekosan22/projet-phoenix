#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]]
R=$(cd "$(dirname "$0")/.." && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
D=/opt/phoenix-nexus-v7
S=/etc/systemd/system
STATE=/var/lib/phoenix-nexus-ultimate
systemctl is-active --quiet nexus-v7.service
systemctl is-active --quiet nexus-v7-renew.timer
[[ ! -e "$D/ultimate.py" && ! -e "$S/nexus-v7-ultimate-collect.timer" && ! -e "$S/nexus-v7-ultimate-collect.service" ]] || { echo 'Ultimate already installed: use a reviewed upgrade';exit 1; }
python3 - "$R" "$P" "$D" <<'PY'
import sys,hashlib,json
from pathlib import Path
r,p,d=map(Path,sys.argv[1:]);base=json.loads((r/'ops-nexus-v7/ultimate-base.json').read_text())
for n in ('nexus7.js','nexus7.css'):
    assert hashlib.sha256((p/n).read_bytes()).hexdigest() in base['frontend/'+n],n+' live baseline differs'
assert hashlib.sha256((d/'advanced.py').read_bytes()).hexdigest() in base['ops-nexus-v7/advanced.py']
for n in ('app.js','index.html','nexus4.js','nexus5.js','style.css'):
    assert (p/n).read_bytes()==(r/'frontend'/n).read_bytes(),n+' live baseline differs'
PY
LIVE=/root/phoenix-p1/nexus-v6/gateway/nginx.conf
NAME=phoenix-nexus-v6
docker inspect "$NAME" | python3 -c 'import json,sys; m={x["Destination"]:x["Source"] for x in json.load(sys.stdin)[0]["Mounts"]}; assert m.get("/etc/nginx/conf.d/default.conf")==sys.argv[1] and m.get("/usr/share/nginx/html")==sys.argv[2],m' "$LIVE" "$P"
python3 - "$R" "$LIVE" <<'PYDOC'
import sys
from pathlib import Path
r,live=map(Path,sys.argv[1:]); desired=(r/'gateway/nginx.conf').read_text(); fragment=(r/'ops-nexus-v7/nginx-docs.conf').read_text()
assert desired.count(fragment)==1, 'Documentation fragment missing or duplicated'
assert desired.replace('\n'+fragment,'',1)==live.read_text() or desired==live.read_text(), 'Gateway drift: review before deploying'
PYDOC
python3 "$R/ops-nexus-v7/smoke-docs.py" --web-only
for f in nexus7.js nexus7.css; do
 expected=$(sha256sum "$R/frontend/$f" | cut -d' ' -f1)
 for h in staging.phoenix.lab app.phoenix.lab; do
  actual=$(curl -fsS --max-time 10 "http://$h/$f" | sha256sum | cut -d' ' -f1)
  [[ $expected == "$actual" ]] || { echo "$h/$f not promoted";exit 1; }
 done
done
B=$(mktemp -d /root/phoenix-p1/nexus-v7-ultimate-backup.XXXXXXXX)
cp -p "$P/nexus7.js" "$P/nexus7.css" "$D/advanced.py" "$B/"
cp -p "$LIVE" "$B/nginx.conf"
cat > "$B/rollback.sh" <<'ROLLBACK'
#!/usr/bin/env bash
set -Eeuo pipefail
B=$(cd "$(dirname "$0")" && pwd)
P=/root/phoenix-p1/nexus-v6/gateway/public
D=/opt/phoenix-nexus-v7
systemctl disable --now nexus-v7-ultimate-collect.timer || true
systemctl stop nexus-v7-ultimate-collect.service || true
rm -f /etc/systemd/system/nexus-v7-ultimate-collect.{timer,service}
install -m 644 "$B/advanced.py" "$D/advanced.py"
rm -f "$D/ultimate.py" "$D/ultimate_collect.py"
install -m 644 "$B/nexus7.js" "$B/nexus7.css" "$P/"
systemctl daemon-reload
systemctl restart nexus-v7.service
systemctl is-active --quiet nexus-v7.service
cat "$B/nginx.conf" > /root/phoenix-p1/nexus-v6/gateway/nginx.conf
docker exec phoenix-nexus-v6 nginx -e stderr -t
docker exec phoenix-nexus-v6 nginx -e stderr -s reload
ROLLBACK
chmod 700 "$B/rollback.sh"
trap 'rc=$?;trap - ERR;echo "Rollback Ultimate: $B" >&2;bash "$B/rollback.sh" || echo "ROLLBACK FAILED" >&2;exit "$rc"' ERR
install -d -m 750 -o root -g nexus-v7-reader "$STATE"
install -m 644 "$R/ops-nexus-v7/"{advanced.py,ultimate.py,ultimate_collect.py} "$D/"
install -m 644 "$R/ops-nexus-v7/"nexus-v7-ultimate-collect.{service,timer} "$S/"
systemctl daemon-reload
systemctl start nexus-v7-ultimate-collect.service
systemctl enable --now nexus-v7-ultimate-collect.timer
systemctl restart nexus-v7.service
sleep 2
systemctl is-active --quiet nexus-v7.service
# Preserve bind-mounted configuration inode; rollback restores original bytes.
cat "$R/gateway/nginx.conf" > "$LIVE"
docker exec "$NAME" nginx -e stderr -t
docker exec "$NAME" nginx -e stderr -s reload
install -m 644 "$R/frontend/nexus7.js" "$R/frontend/nexus7.css" "$P/"
for f in nexus7.js nexus7.css; do
 actual=$(curl -fsS --max-time 10 --cacert /root/phoenix-p1/nexus-v6/gateway/tls/ca.crt "https://nexus.phoenix.lab:8443/$f" | sha256sum | cut -d' ' -f1)
 expected=$(sha256sum "$R/frontend/$f" | cut -d' ' -f1)
 [[ $actual == "$expected" ]]
done
mkdir -p /root/phoenix-ci/preuves
python3 "$R/ops-nexus-v7/smoke.py"
python3 "$R/ops-nexus-v7/smoke-advanced.py"
python3 "$R/ops-nexus-v7/smoke-ultimate.py" | tee /root/phoenix-ci/preuves/nexus-v7-ultimate-smoke.txt
python3 "$R/ops-nexus-v7/smoke-docs.py" | tee /root/phoenix-ci/preuves/swagger-final.txt
trap - ERR
printf 'NEXUS V7 ULTIMATE DEPLOYED\nRollback gateway: bash %s/rollback.sh\n' "$B"
