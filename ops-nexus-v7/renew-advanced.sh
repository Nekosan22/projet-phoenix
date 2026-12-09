#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
D=/etc/phoenix-nexus-v7
# Root-only environment: existing admin kubeconfig, never copied into service.
source /etc/phoenix-nexus-v7-renew.env
K=("$KUBECTL" --kubeconfig "$ADMIN_KUBECONFIG" --context "$ADMIN_CONTEXT")
rotate(){
    local dst=$1 account=$2 group=$3 tmp
    if python3 - "$dst" <<'PYEXP'
import sys,json,time,base64
try:
    p=open(sys.argv[1]).read().strip().split('.')[1]
    exp=json.loads(base64.urlsafe_b64decode(p+'='*(-len(p)%4)))['exp']
    sys.exit(0 if exp-time.time()>86400 else 1)
except Exception:sys.exit(1)
PYEXP
    then return 0; fi
    tmp=$(mktemp "$(dirname "$dst")/.token.XXXXXXXX")
    if ! "${K[@]}" create token "$account" -n phoenix-monitoring --duration=72h > "$tmp" || ! test -s "$tmp"; then rm -f "$tmp"; return 1; fi
    chown root:"$group" "$tmp"; chmod 640 "$tmp"; mv -f "$tmp" "$dst"
}
rotate "$D/token" nexus-enterprise nexus-v7-reader
# Existing Prometheus directory mount permits atomic replacement of the token file.
if [[ -f /etc/phoenix-prometheus/token && ! -L /etc/phoenix-prometheus/token ]]; then
    rotate /etc/phoenix-prometheus/token prometheus "$(stat -c %g /etc/phoenix-prometheus/token)"
fi
python3 - <<'PY'
import os,json,time,base64,hashlib,tempfile,grp
from pathlib import Path
root=Path('/etc/phoenix-nexus-v7')
paths={'Enterprise':root/'token','Prometheus':Path('/etc/phoenix-prometheus/token'),'Nexus Agent':Path('/etc/phoenix-nexus/token')}
def expiry(p):
    try:
        part=p.read_text().strip().split('.')[1]; d=json.loads(base64.urlsafe_b64decode(part+'='*(-len(part)%4))); return int(d['exp'])
    except Exception:return None
allowed=['versions-finales.txt','phoenix-staging-final.txt','phoenix-prod-final.txt','monitoring-final.json','api-monitoring.json','nexus-security.txt','nexus-v7-smoke.txt','rollback-test.log','monitoring-validation.json','staging.txt','production.txt','nexus-v7-advanced-smoke.txt']
files=[]
for n in allowed:
    p=Path('/root/phoenix-ci/preuves')/n
    if not p.is_file() or p.is_symlink():continue
    st=p.stat()
    if st.st_size>20_000_000:continue
    files.append(dict(name=n,size=st.st_size,mtime=int(st.st_mtime),sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
d={'generated_at':int(time.time()),'expiry':{k:expiry(v) for k,v in paths.items()},'files':files}
fd,n=tempfile.mkstemp(dir=root,prefix='.evidence.');os.fchmod(fd,0o640);os.fchown(fd,0,grp.getgrnam('nexus-v7-reader').gr_gid)
with os.fdopen(fd,'w') as f:json.dump(d,f)
os.replace(n,root/'evidence.json')
PY
echo 'Nexus Enterprise credentials and evidence refreshed (no secret displayed)'
