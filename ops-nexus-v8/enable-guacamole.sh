#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
[[ ${1:-} == --accounts-and-ssh-verified ]] || { echo 'Read README; verify default account disabled, individual access, host keys and recording.';exit 1; }
C=/root/phoenix-p1/nexus-v6/gateway/nginx.conf
N=phoenix-nexus-v6
curl -fsS --max-time 5 http://127.0.0.1:8780/guacamole/ >/dev/null
B=$(mktemp /root/phoenix-p1/guacamole-before.XXXXXXXX);cp -p "$C" "$B"
trap 'cat "$B" > "$C";docker exec "$N" nginx -s reload || true;rm -f /etc/nexus-v8/guacamole-enabled' ERR
python3 - "$C" <<'PY'
import sys,re
from pathlib import Path
p=Path(sys.argv[1]);s=p.read_text();assert 'BEGIN INFINITY GUACAMOLE' not in s
fragment='''
    # BEGIN INFINITY GUACAMOLE
    location ^~ /guacamole/ {
        proxy_pass http://127.0.0.1:8780;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
    # END INFINITY GUACAMOLE
'''
s,n=re.subn(r'(?m)^(\s*server\s*\{)',lambda m:m.group(1)+'\n'+fragment,s,count=1);assert n==1;p.write_text(s)
PY
docker exec "$N" nginx -e stderr -t;docker exec "$N" nginx -s reload
curl -fsS --cacert /root/phoenix-p1/nexus-v6/gateway/tls/ca.crt https://nexus.phoenix.lab:8443/guacamole/ >/dev/null
install -m 644 /dev/null /etc/nexus-v8/guacamole-enabled
trap - ERR
echo "Guacamole route activated; backup $B"
