#!/bin/bash
# Why a ViVeSecBox does not find or pair with this Spark: everything in one report file.
#
#   sudo bash diag_pairing.sh [VIVESECBOX_IP]      (default: no box address, all senders are shown)
#
# Changes nothing that stays: the packet counters go into a table of their own (inet vvs_diag),
# which is deleted at the end; the Matrix firewall, its settings and the containers are only
# read. Collects no secrets (of the settings only the network and pairing lines). The report:
# ~/matrix-diag-<host>-<time>.txt of the user who ran sudo.
set -u
[ "$(id -u)" = 0 ] || { echo "run it with sudo: sudo bash $0 [VIVESECBOX_IP]"; exit 1; }
BOX=${1:-}
LISTEN=${DIAG_LISTEN_SECONDS:-90}
STAMP=$(date +%Y%m%d-%H%M%S)
OWNER=${SUDO_USER:-root}
HOME_DIR=$(getent passwd "$OWNER" | cut -d: -f6)
OUT="${HOME_DIR:-/root}/matrix-diag-$(hostname)-$STAMP.txt"
IFACE=$(ip -4 route show default | awk '{for (i = 1; i < NF; i++) if ($i == "dev") {print $(i + 1); exit}}')
MYIP=$(ip -4 -o addr show dev "${IFACE:-lo}" scope global | awk '{print $4}' | cut -d/ -f1 | head -1)

exec > >(tee "$OUT") 2>&1
section() { printf '\n==== %s\n' "$*"; }
cleanup() {
  nft delete table inet vvs_diag 2>/dev/null
  chown "$OWNER" "$OUT" 2>/dev/null
}
trap cleanup EXIT

section "box: $(hostname), $(date -Is), interface ${IFACE:-?} ${MYIP:-?}, ViVeSecBox ${BOX:-not given}"
grep -h PRETTY_NAME /etc/os-release; cat /etc/dgx-release 2>/dev/null | grep -E "VERSION" | head -2
python3 -c "import json; k = json.load(open('/opt/vivesec-matrix-kit/KIT.json')); print('Matrix kit', k.get('label'))" 2>&1
uptime

section "network"
ip -4 -br addr; ip -6 -br addr | grep -v "^lo"
ip -4 route
echo "-- multicast groups on ${IFACE:-?} (the SSDP group is 239.255.255.250):"
ip maddr show dev "${IFACE:-lo}" | grep -E "inet |inet6 " | sed 's/^ */  /'
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev status 2>/dev/null
if [ -n "$BOX" ]; then
  echo "-- ping $BOX:"; ping -c 3 -W 2 "$BOX" | tail -2
  echo "-- neighbour entry:"; ip neigh show "$BOX"
fi

section "settings (network and pairing lines only)"
grep -hE "^(MATRIX_(PARTNER|FIREWALL[A-Z_]*|DISCOVERY|INTEGRATION|ADAPTER_PORT|TLS_PORT|TUNNEL_PKI|TUNNEL_PORT|WEB_PORT|WEB_DNS|WEB_IPS|INSTANCES|UPDATE_URL)|ADAPTER_APP_MODE)=" \
  /etc/vivesec-matrix/matrix.conf /etc/vivesec-matrix/instances/*.conf 2>&1 | sed 's/^/  /'

section "firewall"
for unit in vivesec-matrix-firewall vivesec-matrix-firewall-lan.timer avahi-daemon; do
  printf '  %-36s %s\n' "$unit" "$(systemctl is-active "$unit" 2>&1)"
done
# ufw.service is "active" on Ubuntu even with ufw disabled: only `ufw status` tells.
printf '  %-36s %s\n' "ufw" "$(ufw status 2>&1 | head -1)"
ufw status verbose 2>/dev/null | sed -n '2,40p' | sed 's/^/    /'
nft list tables
nft list table inet vivesec_matrix 2>&1 | sed 's/^/  /'

section "listening sockets"
ss -ulnp | grep -E ":(1900|5353) " ; ss -tlnp | grep -E ":(80|443|7476|8443) "

section "containers"
docker ps --format '  {{.Names}}  {{.Status}}' 2>&1

section "adapter of the paired instance: status endpoint"
python3 - "$MYIP" <<'EOF'
import sys, urllib.request
for host in ("127.0.0.1", sys.argv[1]):
    if not host:
        continue
    try:
        with urllib.request.urlopen("http://%s:80/api/v1/status" % host, timeout=5) as r:
            print("  http://%s:80/api/v1/status -> %d %s" % (host, r.status, r.read(600).decode("utf-8", "replace")))
    except Exception as e:
        print("  http://%s:80/api/v1/status -> %s" % (host, e))
EOF

section "SSDP self-test: an M-SEARCH from this Spark, every answer within 3 s"
python3 - <<'EOF'
import socket, time
for st in ("urn:vivesecbox-com:device:AIBox:1", "ssdp:all"):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    s.sendto(('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\n'
              'ST: %s\r\n\r\n' % st).encode(), ("239.255.255.250", 1900))
    end, seen = time.time() + 3, 0
    while time.time() < end:
        try:
            data, addr = s.recvfrom(4096)
        except socket.timeout:
            continue
        seen += 1
        print("  [%s] %s -> %s" % (st, addr[0], data.decode("utf-8", "replace").replace("\r\n", " | ")[:400]))
    print("  [%s] %d answer(s)" % (st, seen))
    s.close()
EOF

section "listening for ${LISTEN} s: the ViVeSecBox's discovery and pairing"
# Built here: in a heredoc ${BOX:+...} would lose the quotes nft needs around a comment.
COUNTERS='udp dport 1900 counter comment "anyone ssdp"'
if [ -n "$BOX" ]; then
  COUNTERS="ip saddr $BOX udp dport 1900 counter comment \"box ssdp\"
    ip saddr $BOX tcp dport 80 counter comment \"box tcp 80\"
    ip saddr $BOX tcp dport 443 counter comment \"box tcp 443\"
    ip saddr $BOX counter comment \"box everything\"
    $COUNTERS"
fi
nft -f - <<EOF 2>&1
table inet vvs_diag {
  chain input {
    type filter hook input priority -10; policy accept;
    $COUNTERS
  }
}
EOF
if [ -t 0 ]; then
  echo ">>> NOW refresh the discovery on the ViVeSecBox (and try to pair), then wait ${LISTEN} s"
else
  echo ">>> listening ${LISTEN} s"
fi
python3 - "$LISTEN" "$BOX" <<'EOF'
import socket, struct, sys, time
seconds, box = int(sys.argv[1]), sys.argv[2]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("", 1900))
s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
             struct.pack("4sl", socket.inet_aton("239.255.255.250"), socket.INADDR_ANY))
s.settimeout(1)
end, count, shown = time.time() + seconds, {}, 0
while time.time() < end:
    try:
        data, addr = s.recvfrom(4096)
    except socket.timeout:
        continue
    count[addr[0]] = count.get(addr[0], 0) + 1
    first = data.split(b"\r\n", 1)[0].decode("utf-8", "replace")
    if (box and addr[0] == box) or (not box and shown < 40) or first.startswith("M-SEARCH"):
        if shown < 60:
            shown += 1
            print("  %s:%d %s" % (addr[0], addr[1], data.decode("utf-8", "replace").replace("\r\n", " | ")[:400]))
print("  senders on 1900 in %d s: %s" % (seconds, ", ".join("%s x%d" % kv for kv in sorted(count.items())) or "none"))
EOF
echo "-- packet counters (before the Matrix firewall decides):"
nft list chain inet vvs_diag input 2>&1 | grep counter | sed 's/^ */  /'
echo "-- requests the adapter got in the last $((LISTEN / 60 + 2)) min${BOX:+ from $BOX}:"
docker logs --since "$((LISTEN / 60 + 2))m" vivesec-adapter-office 2>&1 | grep -E "${BOX:-\[adapter\] [0-9]}" | tail -30

section "adapter log (last 60 lines)"
docker logs --tail 60 vivesec-adapter-office 2>&1

section "done: $OUT"
