#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID = 0 ]] || exit 1
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BASE=/root/phoenix-p1/nexus-v6/gateway
NAME=phoenix-nexus-v6
LIVE="$BASE/nginx.conf"
PUBLIC="$BASE/public"
DEST=/opt/phoenix-nexus-v7
DROP=/etc/systemd/system/nexus-v7.service.d/20-enterprise.conf
systemctl is-active --quiet nexus-v7.service
systemctl is-active --quiet nexus-v7-renew.timer
[[ -s /etc/phoenix-nexus-v7/token && ! -e "$DROP" && ! -e "$DEST/advanced.py" ]] || { echo 'Already upgraded or prerequisites missing';exit 1; }
docker inspect "$NAME" | python3 -c 'import json,sys; m={x["Destination"]:x["Source"] for x in json.load(sys.stdin)[0]["Mounts"]}; assert m.get("/etc/nginx/conf.d/default.conf")==sys.argv[1] and m.get("/usr/share/nginx/html")==sys.argv[2],m' "$LIVE" "$PUBLIC"
python3 - "$ROOT" "$BASE" "$DEST" <<'PY'
from pathlib import Path
import sys,hashlib
r,b,d=map(Path,sys.argv[1:]); hashes=dict(x.split() for x in (r/'ops-nexus-v7/advanced-base.sha256').read_text().splitlines())
for k,p in [('service.py',d/'service.py'),('nexus7.js',b/'public/nexus7.js'),('nexus7.css',b/'public/nexus7.css')]:
    assert hashlib.sha256(p.read_bytes()).hexdigest()==hashes[k],f'{p} differs from tested V7 baseline; refusing overwrite'
assert (r/'gateway/nginx.conf').read_text().replace('snapshot|history|advanced','snapshot|history',1)==(b/'nginx.conf').read_text(),'Gateway diverged'
for n in ('index.html','app.js','nexus4.js','nexus5.js','style.css'):
    assert (r/'frontend'/n).read_bytes()==(b/'public'/n).read_bytes(),n+' diverged'
PY
BACKUP=$(mktemp -d /root/phoenix-p1/nexus-v7-advanced-backup.XXXXXXXX)
cp -p "$LIVE" "$BACKUP/nginx.conf"
cp -p "$PUBLIC/nexus7.js" "$PUBLIC/nexus7.css" "$DEST/service.py" "$BACKUP/"
cat > "$BACKUP/rollback.sh" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
B=$(cd "$(dirname "$0")" && pwd)
P=/root/phoenix-p1/nexus-v6/gateway
cat "$B/nginx.conf" > "$P/nginx.conf"
install -m 644 "$B/nexus7.js" "$B/nexus7.css" "$P/public/"
install -m 644 "$B/service.py" /opt/phoenix-nexus-v7/service.py
rm -f /opt/phoenix-nexus-v7/advanced.py /etc/systemd/system/nexus-v7.service.d/20-enterprise.conf
systemctl daemon-reload
systemctl restart nexus-v7.service
docker exec phoenix-nexus-v6 nginx -e stderr -t
docker exec phoenix-nexus-v6 nginx -e stderr -s reload
EOF
chmod 700 "$BACKUP/rollback.sh"
trap 'rc=$?;trap - ERR;echo "Rollback baseline V7: $BACKUP" >&2;bash "$BACKUP/rollback.sh" || echo "ROLLBACK FAILED - manual intervention required" >&2;exit "$rc"' ERR
install -d -m 755 "$(dirname "$DROP")"
printf '[Service]\nSupplementaryGroups=nexus-v7-reader\n' > "$DROP"
chmod 644 "$DROP"
install -m 644 "$ROOT/ops-nexus-v7/service.py" "$ROOT/ops-nexus-v7/advanced.py" "$DEST/"
systemctl daemon-reload
systemctl restart nexus-v7.service
sleep 2
systemctl is-active --quiet nexus-v7.service
cat "$ROOT/gateway/nginx.conf" > "$LIVE"
docker exec "$NAME" nginx -e stderr -t
docker exec "$NAME" nginx -e stderr -s reload
install -m 644 "$ROOT/frontend/nexus7.js" "$ROOT/frontend/nexus7.css" "$PUBLIC/"
sleep 2
mkdir -p /root/phoenix-ci/preuves
python3 "$ROOT/ops-nexus-v7/smoke.py" | tee /root/phoenix-ci/preuves/nexus-v7-smoke.txt
python3 "$ROOT/ops-nexus-v7/smoke-advanced.py" | tee /root/phoenix-ci/preuves/nexus-v7-advanced-smoke.txt
trap - ERR
printf 'NEXUS V7 ENTERPRISE DEPLOYED\nRollback: bash %s/rollback.sh\n' "$BACKUP"
