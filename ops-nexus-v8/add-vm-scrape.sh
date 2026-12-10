#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
cd /root/sre-preparation/monitoring
[[ ${1:-} == --exporters-private-and-firewall-verified ]] || { echo 'Install exporters and verify access controls first (README).';exit 1; }
! grep -q 'job_name: phoenix-vm' prometheus.yml || { echo 'Job already exists';exit 1; }
for ip in 192.168.100.10 192.168.100.11 192.168.100.12 192.168.100.20;do
 docker exec monitoring-prometheus-1 wget -q -T 5 -O /dev/null "http://$ip:9100/metrics" || { echo "Exporter inaccessible: $ip";exit 1; }
done
B=$(mktemp /root/phoenix-p1/prometheus-before-v8.XXXXXXXX);cp -p prometheus.yml "$B"
trap 'cat "$B" > prometheus.yml;docker kill --signal=HUP monitoring-prometheus-1 >/dev/null || true' ERR
# Insert inside scrape_configs, not after a possible trailing top-level alerting block.
python3 - <<'PY'
import re
from pathlib import Path
p=Path('prometheus.yml');s=p.read_text();m=re.search(r'(?m)^scrape_configs:\s*\n',s);assert m
fragment='''  - job_name: phoenix-vm
    scrape_interval: 30s
    static_configs:
      - targets: ['192.168.100.10:9100']
        labels: {vm: master01}
      - targets: ['192.168.100.11:9100']
        labels: {vm: worker01}
      - targets: ['192.168.100.12:9100']
        labels: {vm: worker02}
      - targets: ['192.168.100.20:9100']
        labels: {vm: devops01}
'''
p.write_text(s[:m.end()]+fragment+s[m.end():])
PY
docker exec monitoring-prometheus-1 promtool check config /etc/prometheus/prometheus.yml
docker kill --signal=HUP monitoring-prometheus-1
trap - ERR
echo "VM scrape job configured; backup $B; verify targets after 30 seconds"
