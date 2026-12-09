#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID = 0 ]] || { echo 'Run on DevOps01 as root'; exit 1; }
ROOT=$(cd "$(dirname "$0")/.." && pwd)
[[ ! -f "$ROOT/ops-nexus-v7/advanced.py" ]] || { echo "Enterprise checkout: install baseline V7 first, then prepare-advanced.sh and upgrade-advanced.sh"; exit 1; }
BASE=/root/phoenix-p1/nexus-v6/gateway
NAME=phoenix-nexus-v6
LIVE="$BASE/nginx.conf"
PUBLIC="$BASE/public"
DEST=/opt/phoenix-nexus-v7
UNIT=/etc/systemd/system/nexus-v7.service
[[ ! -e "$UNIT" && ! -e "$DEST" ]] || { echo 'V7 already installed; stop and inspect before updating'; exit 1; }
[[ -f "$LIVE" && -f "$PUBLIC/index.html" ]] || exit 1
[[ ! -e "$PUBLIC/nexus7.js" && ! -e "$PUBLIC/nexus7.css" ]] || exit 1
# Verify actual container bind mounts before changing any host files.
docker inspect "$NAME" | python3 -c 'import json,sys; m={x["Destination"]:x["Source"] for x in json.load(sys.stdin)[0]["Mounts"]}; assert m.get("/etc/nginx/conf.d/default.conf")==sys.argv[1] and m.get("/usr/share/nginx/html")==sys.argv[2],m' "$LIVE" "$PUBLIC"
# Refuse to overwrite divergent V6 assets or configuration.
python3 - "$ROOT" "$BASE" <<'PY'
import sys,re
from pathlib import Path
root,base=map(Path,sys.argv[1:]); repo=(root/'frontend/index.html').read_text(); actual=(base/'public/index.html').read_text()
repo=re.sub(r'<!-- BEGIN NEXUS V7 CSS -->\n.*?<!-- END NEXUS V7 CSS -->\n','',repo,flags=re.S)
repo=re.sub(r'<!-- BEGIN NEXUS V7 JS -->\n.*?<!-- END NEXUS V7 JS -->\n','',repo,flags=re.S)
assert repo==actual,'V6 index diverged: refusing overwrite'
repo=(root/'gateway/nginx.conf').read_text(); actual=(base/'nginx.conf').read_text()
fragment=(root/'ops-nexus-v7/nginx-location.conf').read_text()
assert repo.replace('\n'+fragment,'',1)==actual,'V6 gateway diverged: refusing overwrite'
for n in ['app.js','nexus4.js','nexus5.js']:
    assert (root/'frontend'/n).read_bytes()==(base/'public'/n).read_bytes(),n+' diverged'
PY
BACKUP=$(mktemp -d /root/phoenix-p1/nexus-v7-backup.XXXXXXXX)
cp -p "$LIVE" "$BACKUP/nginx.conf"
cp -p "$PUBLIC/index.html" "$BACKUP/index.html"
rollback(){
    echo "Restoring V6 from $BACKUP" >&2
    cat "$BACKUP/nginx.conf" > "$LIVE"
    install -m 644 "$BACKUP/index.html" "$PUBLIC/index.html"
    rm -f "$PUBLIC/nexus7.js" "$PUBLIC/nexus7.css"
    docker exec "$NAME" nginx -e stderr -t && docker exec "$NAME" nginx -e stderr -s reload || true
    systemctl disable --now nexus-v7.service || true
    rm -f "$UNIT"; rm -rf "$DEST"
    systemctl daemon-reload || true
}
trap 'rc=$?; trap - ERR; rollback; exit "$rc"' ERR
install -d -m 755 "$DEST"
install -m 644 "$ROOT/ops-nexus-v7/service.py" "$DEST/service.py"
install -m 644 "$ROOT/ops-nexus-v7/nexus-v7.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now nexus-v7.service
sleep 2
systemctl is-active --quiet nexus-v7.service
curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:8766/snapshot | grep -qx 401
install -m 644 "$ROOT/frontend/nexus7.js" "$PUBLIC/nexus7.js"
install -m 644 "$ROOT/frontend/nexus7.css" "$PUBLIC/nexus7.css"
# Existing nginx.conf is an individual bind mount; retain inode.
cat "$ROOT/gateway/nginx.conf" > "$LIVE"
docker exec "$NAME" nginx -e stderr -t
docker exec "$NAME" nginx -e stderr -s reload
install -m 644 "$ROOT/frontend/index.html" "$PUBLIC/index.html"
sleep 2
mkdir -p /root/phoenix-ci/preuves
python3 "$ROOT/ops-nexus-v7/smoke.py" | tee /root/phoenix-ci/preuves/nexus-v7-smoke.txt
trap - ERR
echo "V7 deployed. V6 backup: $BACKUP"
