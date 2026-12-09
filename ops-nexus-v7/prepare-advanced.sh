#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID = 0 ]] || exit 1
DIR=$(cd "$(dirname "$0")" && pwd)
D=/etc/phoenix-nexus-v7
KUBECTL=$(command -v kubectl)
ADMIN_KUBECONFIG=${KUBECONFIG:-/root/.kube/config}
[[ "$ADMIN_KUBECONFIG" = /* && "$ADMIN_KUBECONFIG" != *:* && -f "$ADMIN_KUBECONFIG" ]] || { echo 'Set KUBECONFIG to the absolute path of the existing admin kubeconfig';exit 1; }
ADMIN_CONTEXT=$(kubectl config current-context)
K=("$KUBECTL" --kubeconfig "$ADMIN_KUBECONFIG" --context "$ADMIN_CONTEXT")
"${K[@]}" get namespace phoenix-monitoring >/dev/null
"${K[@]}" get namespace phoenix-staging >/dev/null
"${K[@]}" get namespace phoenix-prod >/dev/null
SERVER=$("${K[@]}" config view --minify -o jsonpath='{.clusters[0].cluster.server}')
echo "Admin API: $SERVER; Enterprise API: https://192.168.100.10:6443"
"${K[@]}" apply -f "$DIR/advanced-rbac.yaml"
SA=system:serviceaccount:phoenix-monitoring:nexus-enterprise
"${K[@]}" auth can-i list nodes --as="$SA" --quiet
for ns in phoenix-staging phoenix-prod; do
  for resource in pods deployments persistentvolumeclaims; do
    "${K[@]}" auth can-i list "$resource" -n "$ns" --as="$SA" --quiet
  done
  for perm in 'list secrets' 'patch deployments' 'delete pods' 'get pods/proxy'; do
    read -r verb resource <<< "$perm"
    if "${K[@]}" auth can-i "$verb" "$resource" -n "$ns" --as="$SA" --quiet; then echo "Forbidden permission detected: $perm $ns";exit 1;fi
  done
done
if "${K[@]}" auth can-i list pods -n kube-system --as="$SA" --quiet;then echo 'Cross-namespace permission detected';exit 1;fi
getent group nexus-v7-reader >/dev/null || groupadd --system nexus-v7-reader
install -d -m 750 -o root -g nexus-v7-reader "$D"
"${K[@]}" config view --raw --flatten --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' | base64 -d > "$D/ca.crt"
test -s "$D/ca.crt"
chown root:nexus-v7-reader "$D/ca.crt";chmod 640 "$D/ca.crt"
install -m 640 -o root -g nexus-v7-reader /root/phoenix-p1/nexus-v6/gateway/tls/ca.crt "$D/gateway-ca.crt"
printf 'KUBECTL=%q\nADMIN_KUBECONFIG=%q\nADMIN_CONTEXT=%q\n' "$KUBECTL" "$ADMIN_KUBECONFIG" "$ADMIN_CONTEXT" > /etc/phoenix-nexus-v7-renew.env
chmod 600 /etc/phoenix-nexus-v7-renew.env
install -m 700 "$DIR/renew-advanced.sh" /usr/local/sbin/phoenix-nexus-v7-renew
cat > /etc/systemd/system/nexus-v7-renew.service <<'EOF'
[Unit]
Description=Renew scoped Nexus Enterprise and Prometheus credentials
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/phoenix-nexus-v7-renew
UMask=0077
NoNewPrivileges=yes
EOF
cat > /etc/systemd/system/nexus-v7-renew.timer <<'EOF'
[Unit]
Description=Refresh Nexus Enterprise credentials and evidence
[Timer]
OnBootSec=2min
OnUnitActiveSec=10min
Unit=nexus-v7-renew.service
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl start nexus-v7-renew.service
systemctl enable --now nexus-v7-renew.timer
# Validate real scoped credential over HTTPS rather than impersonation only.
python3 - "$DIR" <<'PY'
import sys
sys.path.insert(0,sys.argv[1]);import advanced
for p in ['/api/v1/nodes?limit=150']+[f'/api/v1/namespaces/{ns}/pods?limit=150' for ns in advanced.NS]:
    print(p, len(advanced.kget(p)), 'OK')
PY
echo 'ENTERPRISE RBAC AND TOKEN RENEWAL OK'
