#!/bin/bash
# Setup idempotente da lane ativa: netns + nftables + allowlists + wrapper + units.
# Uso: sudo /usr/local/sbin/vulnlab-egress-setup [--boot]
set -euo pipefail

PROJECT=/lab/vulnlab
NS=vulnlab-egress
VH=vulnlab-egress0
VN=vulnlab-egress1
HOST_IP=10.200.0.1
HOST_CIDR=10.200.0.1/30
NS_CIDR=10.200.0.2/30
PROXY_PORT=3128

install -d -m 0755 /etc/vulnlab
install -d -o 1000 -g 1000 -m 0750 /var/lib/vulnlab/jobs
install -d -o root -g 1000 -m 0750 /var/lib/vulnlab/spool
install -d -o 65534 -g 65534 -m 0700 /var/lib/vulnlab/home
install -d -o 65534 -g 65534 -m 1777 /var/lib/vulnlab/tmp

cd "$PROJECT"
mapfile -t ENG < <(.venv/bin/python scope/engagement_paths.py)
ENG_CODE="${ENG[0]:-desconhecido}"
printf '%s\n' "$ENG_CODE" > /etc/vulnlab/active_engagement
chown root:root /etc/vulnlab/active_engagement
chmod 0644 /etc/vulnlab/active_engagement
RAW_HOSTS_FILE="${ENG[3]:-}"
.venv/bin/python scope/dump_scope.py > /etc/vulnlab/scope_hosts.txt
chown root:root /etc/vulnlab/scope_hosts.txt
chmod 0644 /etc/vulnlab/scope_hosts.txt

: > /etc/vulnlab/raw_targets.txt
if [ -n "$RAW_HOSTS_FILE" ] && [ -f "$RAW_HOSTS_FILE" ]; then
  while IFS= read -r host; do
    host="${host%%#*}"
    host="$(echo "$host" | tr -d '[:space:]')"
    [ -z "$host" ] && continue
    if [[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      echo "$host" >> /etc/vulnlab/raw_targets.txt
    else
      getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' >> /etc/vulnlab/raw_targets.txt || true
    fi
  done < "$RAW_HOSTS_FILE"
fi
sort -u -o /etc/vulnlab/raw_targets.txt /etc/vulnlab/raw_targets.txt
chown root:root /etc/vulnlab/raw_targets.txt
chmod 0644 /etc/vulnlab/raw_targets.txt

if [ ! -d /opt/nuclei-templates ] && [ -d /home/seu-usuario/.local/nuclei-templates ]; then
  cp -a /home/seu-usuario/.local/nuclei-templates /opt/nuclei-templates
  chown -R root:root /opt/nuclei-templates
  chmod -R a+rX /opt/nuclei-templates
fi

ip netns list | grep -qw "$NS" || ip netns add "$NS"
if ! ip link show "$VH" >/dev/null 2>&1; then
  ip link add "$VH" type veth peer name "$VN"
fi
if ip link show "$VN" >/dev/null 2>&1; then
  ip link set "$VN" netns "$NS"
fi
ip addr replace "$HOST_CIDR" dev "$VH"
ip link set "$VH" up
ip netns exec "$NS" ip addr replace "$NS_CIDR" dev "$VN"
ip netns exec "$NS" ip link set "$VN" up
ip netns exec "$NS" ip link set lo up
ip netns exec "$NS" ip route replace default via "$HOST_IP"
ip netns exec "$NS" sysctl -qw net.ipv6.conf.all.disable_ipv6=1 || true
sysctl -qw net.ipv4.ip_forward=1

RAW_ELEMS="$(paste -sd, /etc/vulnlab/raw_targets.txt || true)"
[ -n "$RAW_ELEMS" ] && ELEMS_LINE="    elements = { $RAW_ELEMS }" || ELEMS_LINE=""
nft delete table inet vulnlab_egress 2>/dev/null || true
nft -f - <<EOF
table inet vulnlab_egress {
  set raw_v4 {
    type ipv4_addr
    flags interval
    auto-merge
    $ELEMS_LINE
  }
  chain input {
    type filter hook input priority filter; policy accept;
    iifname "$VH" ct state established,related accept
    iifname "$VH" tcp dport $PROXY_PORT accept
    iifname "$VH" drop
  }
  chain forward {
    type filter hook forward priority filter; policy accept;
    iifname "$VH" ip daddr @raw_v4 accept
    iifname "$VH" drop
  }
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    ip saddr 10.200.0.2 ip daddr @raw_v4 masquerade
  }
}
EOF

install -o root -g root -m 0755 "$PROJECT/scripts/vulnlab-run" /usr/local/sbin/vulnlab-run
install -o root -g root -m 0755 "$PROJECT/scripts/egress_setup.sh" /usr/local/sbin/vulnlab-egress-setup

cat > /etc/sudoers.d/vulnlab-run <<'SUDOERS'
seu-usuario ALL=(root) NOPASSWD: /usr/local/sbin/vulnlab-run
SUDOERS
chmod 0440 /etc/sudoers.d/vulnlab-run
visudo -cf /etc/sudoers.d/vulnlab-run >/dev/null

install -m 0644 "$PROJECT/systemd/vulnlab-egress.service" /etc/systemd/system/
install -m 0644 "$PROJECT/systemd/vulnlab-proxy.service" /etc/systemd/system/
install -m 0644 "$PROJECT/systemd/vulnlab.service" /etc/systemd/system/

if [ "${1:-}" != "--boot" ]; then
  systemctl daemon-reload
  systemctl enable vulnlab-egress vulnlab-proxy vulnlab >/dev/null
  systemctl restart vulnlab-egress
  systemctl restart vulnlab-proxy
fi

echo "egress OK [$ENG_CODE]: $(wc -l < /etc/vulnlab/scope_hosts.txt) hosts web, $(grep -c . /etc/vulnlab/raw_targets.txt || true) IPs raw"
