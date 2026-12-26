#!/usr/bin/env bash
# ViVeSec AI Box - OS hardening szkript (DGX Spark / AI TOP ATOM, DGX OS 7)
# A 2026-11-27-i felmeres (aitopatom-5329) megallapitasai alapjan.
#
# HASZNALAT: csak ez az egy fajl kell, kulon portlista vagy konfiguracios fajl nem.
#
#   sudo bash vivesec-hardening.sh          # interaktiv varazslo: rakerdez mindenre, alapertekeket ajanl
#   sudo bash vivesec-hardening.sh --verify # csak ellenorzes (a legutobb alkalmazott beallitasokkal)
#   sudo bash vivesec-hardening.sh --rollback <mappa>   # egy korabbi futas visszaallitasa
#   sudo bash vivesec-hardening.sh --list   # modulok listaja
#
# A varazslo kerdesei (zarojelben az ajanlott alapertek, Enter = elfogad):
#   profil (with-box | standalone),
#   NTP-szerver, kapcsolos modulok egyenkent, vegul dry-run vagy alkalmazas.
#   Az alapertekek a gep felismert allapotabol es a legutobbi futas valaszaibol jonnek.
#   A vegen kiirja az egyenerteku nem interaktiv parancssort (tomeges telepiteshez).
#
# NEM INTERAKTIV FUTTATAS (tomeges telepites): ha --profile meg van adva, nincs kerdes.
#   sudo bash vivesec-hardening.sh --profile with-box --apply
#   --profile standalone|with-box  standalone = AI Box onmagaban, with-box = ViVeSec Boxszal (UPnP/SSDP)
#   --apply         alkalmazas (enelkul dry-run: csak kiirja, mit valtoztatna)
#   --yes           kerdes nelkul, minden ertek az ajanlott alapertek
#   -i              varazslo akkor is, ha parameterek vannak megadva (azok lesznek az alapertekek)
#   --only a,b      csak a felsorolt modulok        --skip a,b   a felsoroltak kihagyasa
#   --enable x,y    kapcsolos (kockazatosabb) modulok bekapcsolasa
#   --ntp <szerver> jovahagyott NTP-szerver beallitasa (systemd-timesyncd)
#   SSH-alagut: csak a dokumentalt helyi celok engedettek: 127.0.0.1:8080 (Matrix AI admin), 127.0.0.1:8180
#   (Office AI), 127.0.0.1:11000 (DGX Dashboard). Mas port-tovabbitas nem.
#   --permit-open <cim:port>  csak belso tesztkornyezethez: tovabbi alagutcel, a varazslo nem kerdezi
#   A ViVeSec Box-ot nem kell megadni: hogy melyik Boxszal parosodik, az telepiteskor nem ismert.
#   Elvart bejovo portok (minden mas DROP, a kimenet nincs korlatozva):
#     with-box:   22 SSH, 8443 + 443 Office-AI, 7476 Matrix-AI, 1900/udp UPnP, 80 parositas, ICMP
#     standalone: 22 SSH, 8443 + 443 Office-AI, 7476 Matrix-AI, ICMP (UPnP es parositas nelkul)
#     mindkettohoz: 8444 ViveFlow, ha be van kapcsolva (MATRIX_SUPERAGENT=on, port: MATRIX_SUPERAGENT_TLS_PORT)
#   --ports-file <fajl>       halado: sajat elvart portlista a beepitett helyett (soronkent: <port>/<proto> vagy icmp)
#   A tuzfalat a termek telepitoje allitja be (nft vivesec_matrix). A szkript nem modositja, csak ellenorzi.
#   --force         futtatas akkor is, ha a gep nem DGX OS
#
# AMIHEZ SZANDEKOSAN NEM NYUL:
#   - a termek sajat nftables-tuzfala (vivesec_matrix): az UFW kikapcsolva marad, a szkript csak ellenorzi a portokat.
#     Ezert a hardening a termek telepitese UTAN fut (matrix-usb.sh install, utolso lepes).
#   - NVIDIA kernel, driver, CUDA, firmware, Docker, kontenerek, vivetech-* es vivesec-* szolgaltatasok
#   - avahi (fut, de a termek tuzfala az 5353-at nem engedi be), net.ipv4.ip_forward (Docker), overlayfs, squashfs
#   - csomagfrissites es firmware-frissites (ezt a karbantartasi eljaras vegzi)
set -u
export LC_ALL=C LANG=C DEBIAN_FRONTEND=noninteractive
SCRIPT_VERSION="2.4"

DEFAULT_MODULES="sysctl kmod services clients ssh sudo pam session banner cron perms journald updates firewall audit inventory"
OPT_MODULES="usb-storage mounts headless grub-password ssh-key-only services-extended audit-immutable auto-updates"

MODE=dry; MODE_SET=0; YES=0; FORCE_WIZ=0; ONLY=""; SKIP=""; ENABLE=""; NTP=""; FORCE=0; RB_DIR=""; PERMIT_EXTRA=""; PROFILE=""; PORTS_FILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) MODE=apply; MODE_SET=1 ;;
    --verify) MODE=verify ;;
    --rollback) MODE=rollback; RB_DIR="${2:-}"; shift ;;
    --only) ONLY="${2:-}"; shift ;;
    --skip) SKIP="${2:-}"; shift ;;
    --enable) ENABLE="${2:-}"; shift ;;
    --ntp) NTP="${2:-}"; shift ;;
    --permit-open) PERMIT_EXTRA="$PERMIT_EXTRA ${2:-}"; shift ;;
    --profile) PROFILE="${2:-}"; shift ;;
    --ports-file) PORTS_FILE="${2:-}"; shift ;;
    --force) FORCE=1 ;;
    --yes|-y) YES=1 ;;
    -i|--interactive) FORCE_WIZ=1 ;;
    --list) echo "Alap modulok:      $DEFAULT_MODULES"; echo "Kapcsolos modulok: $OPT_MODULES"; exit 0 ;;
    -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
    *) echo "Ismeretlen kapcsolo: $1"; exit 2 ;;
  esac
  shift
done

[ "$(id -u)" -eq 0 ] || { echo "Futtasd sudo-val."; exit 1; }
if [ ! -f /etc/dgx-release ] && [ "$FORCE" -ne 1 ]; then
  echo "Ez nem DGX OS (/etc/dgx-release hianyzik). Ha megis futtatnad: --force"; exit 1
fi

# Socket-aktivalt SSH (ssh.socket) eseten a /run/sshd csak az elso kapcsolatnal jon letre.
# Enelkul az "sshd -t" es "sshd -T" hibat ad, ezert letrehozzuk (futasideju konyvtar, ujrainditaskor eltunik).
[ -d /run/sshd ] || install -d -m 0755 /run/sshd 2>/dev/null
# A termek tuzfala (Matrix AI): nft inet vivesec_matrix
HAS_PRODUCT_FW=0; PRODUCT_FW_TABLE=""
for t in vivesec_matrix; do
  nft list table inet "$t" >/dev/null 2>&1 && { HAS_PRODUCT_FW=1; PRODUCT_FW_TABLE="$t"; break; }
done

# ---------------------------------------------------------------- korabbi valaszok es felismert ertekek
PROFILE_FILE=/etc/vivesec/hardening.profile
prev() { [ -f "$PROFILE_FILE" ] && sed -n "s/^$1=//p" "$PROFILE_FILE" | tail -1; }
detect_mgmt() { local d; d=$(ip route show default 2>/dev/null | awk '{print $5; exit}'); [ -n "$d" ] && ip -4 route show dev "$d" scope link 2>/dev/null | awk '{print $1; exit}'; }
detect_box_mac() {  # a termek adapter-tuzfalaban engedett Box MAC-cime
  nft list table inet vivetech_vivesec_adapter 2>/dev/null | grep -oiE 'ether saddr ([0-9a-f]{2}:){5}[0-9a-f]{2}' | awk '{print tolower($3); exit}'
}
valid_net() { python3 -c "import ipaddress,sys; ipaddress.ip_network(sys.argv[1], strict=False)" "$1" 2>/dev/null; }
in_net() { python3 -c "import ipaddress,sys; sys.exit(0 if ipaddress.ip_address(sys.argv[1]) in ipaddress.ip_network(sys.argv[2], strict=False) else 1)" "$1" "$2" 2>/dev/null; }
my_ssh_ip() {  # a sudo torli az SSH_CLIENT-et, ezert a terminal bejelentkezesi adatait is nezzuk
  local ip; ip=$(echo "${SSH_CLIENT:-}" | awk '{print $1}')
  [ -n "$ip" ] || ip=$(who -m 2>/dev/null | sed -n 's/.*(\([0-9a-fA-F.:]*\)).*/\1/p')
  echo "$ip"
}

if [ "$MODE" = verify ]; then
  [ -n "$PROFILE" ] || PROFILE=$(prev PROFILE)
  _pf=$(prev PORTS_FILE); [ -z "$PORTS_FILE" ] && [ -f "$_pf" ] && PORTS_FILE="$_pf"
fi

# ---------------------------------------------------------------- varazslo
in_list() { case ",$2," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }
WIZ=0
if [ "$MODE" = dry ] || [ "$MODE" = apply ]; then
  if [ "$YES" = 0 ] && { [ -z "$PROFILE" ] || [ "$FORCE_WIZ" = 1 ]; }; then
    if [ -t 0 ]; then WIZ=1
    else echo "Nincs terminal a kerdesekhez. Nem interaktiv futtatashoz add meg: --profile with-box|standalone (vagy --yes az alapertekekhez)"; exit 2; fi
  fi
fi

# Alapertekek: parameter > legutobbi futas > felismert ertek
# Profil: a termek beallitasabol (SSDP-felderites be = ViVeSec Boxszal parositva), kulonben a legutobbi futasbol
detect_profile() {
  if grep -qs '^MATRIX_DISCOVERY=on' /etc/vivesec-matrix/instances/*.conf; then echo with-box
  elif [ -d /etc/vivesec-matrix ]; then echo standalone; fi
}
D_PROFILE=${PROFILE:-$(detect_profile)}; [ -n "$D_PROFILE" ] || D_PROFILE=$(prev PROFILE); [ -n "$D_PROFILE" ] || D_PROFILE=with-box
# Box: MAC-cim az alapertelmezett (parameter > legutobbi futas > termek tuzfala). IP csak ha kifejezetten megadtak.
D_NTP=${NTP:-$(prev NTP)}
D_ENABLE=${ENABLE:-$(prev ENABLE)}

ask() {  # ask <kerdes> <alapertek> -> REPLY
  local q="$1" d="$2" r
  if [ -n "$d" ]; then printf '%s [%s]: ' "$q" "$d" > /dev/tty; else printf '%s [ures]: ' "$q" > /dev/tty; fi
  IFS= read -r r < /dev/tty || r=""
  r=$(echo "$r" | sed 's/^ *//; s/ *$//')
  if [ -z "$r" ]; then REPLY="$d"; elif [ "$r" = "-" ]; then REPLY=""; else REPLY="$r"; fi
}
yesno() {  # yesno <kerdes> <i|n> -> 0 = igen
  local d="$2" r
  while :; do
    if [ "$d" = i ]; then printf '%s [I/n]: ' "$1" > /dev/tty; else printf '%s [i/N]: ' "$1" > /dev/tty; fi
    IFS= read -r r < /dev/tty || r=""; r=$(echo "${r:-$d}" | tr 'A-Z' 'a-z')
    case "$r" in i|igen|y|yes) return 0 ;; n|nem|no) return 1 ;; esac
  done
}

if [ "$WIZ" = 1 ]; then
  T=/dev/tty
  { echo; echo "ViVeSec AI Box OS hardening v$SCRIPT_VERSION - beallito varazslo  (gep: $(hostname))"
    echo "Enter = a szogletes zarojelben ajanlott ertek. Ures ertekhez: -"
    [ -f "$PROFILE_FILE" ] && echo "Az alapertekek a legutobbi futas ($(prev APPLIED)) valaszaibol jonnek."
    [ "$HAS_PRODUCT_FW" = 1 ] && echo "Felismerve: a ViVeSec termek tuzfala aktiv (a portokat a termek kezeli, UFW nem kell)."
    echo
    echo "1) Uzemmod"
    echo "   with-box   = az AI Box egy ViVeSec Boxszal parositva (22, 8443, 443, 7476, UPnP 1900, parositas 80, ICMP)"
    echo "   standalone = az AI Box onmagaban (22, 8443, 443, 7476, ICMP, UPnP es parositas nelkul)"; } > $T
  while :; do ask "   Profil (with-box / standalone)" "$D_PROFILE"
    case "$REPLY" in with-box|w|box) PROFILE=with-box; break ;; standalone|s) PROFILE=standalone; break ;; *) echo "   with-box vagy standalone" > $T ;; esac
  done


  { echo; echo "2) NTP-szerver: ures = valtozatlan (ntp.ubuntu.com)."; } > $T
  ask "   Jovahagyott NTP-szerver" "$D_NTP"; NTP="$REPLY"

  { echo; echo "3) Kapcsolos modulok (alapbol kikapcsolva, mert mukodest erinthetnek):"; } > $T
  ENABLE=""
  _keys=1
  for h in $(awk -F: '$3>=1000 && $3<60000 && $7 !~ /(nologin|false)$/ {print $6}' /etc/passwd); do
    grep -qE '^(ssh-|ecdsa-|sk-)' "$h/.ssh/authorized_keys" 2>/dev/null || _keys=0
  done
  for m in $OPT_MODULES; do
    d=n; in_list "$m" "$D_ENABLE" && d=i
    case "$m" in
      usb-storage)       t="USB-tarolok tiltasa (pendrive, kulso lemez nem csatolhato)" ;;
      mounts)            t="/tmp tmpfs-kent, /dev/shm noexec (ujrainditas kell)" ;;
      headless)          t="grafikus felulet kikapcsolasa (multi-user.target), a monitoron nincs asztal" ;;
      grub-password)     t="GRUB-jelszo (alkalmazaskor bekeri, a normal inditas jelszo nelkul marad)" ;;
      ssh-key-only)      t="jelszavas SSH tiltasa, csak kulcs (elotte kulcs kell minden fiokon)"
                         [ "$_keys" = 0 ] && { t="$t  -- NEM AJANLOTT: van fiok kulcs nelkul"; d=n; } ;;
      services-extended) t="lldpd, wpa_supplicant, multipathd, iscsid, openvpn, lxd-installer tiltasa" ;;
      audit-immutable)   t="audit-szabalyok zarolasa (-e 2), modositas csak ujrainditassal" ;;
      auto-updates)      t="automatikus biztonsagi frissites bekapcsolasa (unattended-upgrades)"
                         [ "$(systemctl is-enabled unattended-upgrades 2>/dev/null)" = enabled ] && t="$t  (mar be van kapcsolva)" ;;
      *) t="$m" ;;
    esac
    echo "   $m: $t" > $T
    yesno "      Bekapcsolod?" "$d" && ENABLE="${ENABLE:+$ENABLE,}$m"
  done

  if [ "$MODE_SET" = 0 ]; then
    { echo; echo "4) Futtatas"
      echo "   dry-run = csak kiirja, mit valtoztatna (ajanlott elso futasra)"
      echo "   apply   = alkalmazza, mentessel (visszaallithato: --rollback)"; } > $T
    _dm=dry-run
    while :; do ask "   Mod (dry-run / apply)" "$_dm"
      case "$REPLY" in dry-run|dry|d) MODE=dry; break ;; apply|a) MODE=apply; break ;; *) echo "   dry-run vagy apply" > $T ;; esac
    done
  fi
fi

# --yes vagy parameteres futas: a hianyzo ertekek az alapertekek
[ -n "$PROFILE" ] || PROFILE="$D_PROFILE"
if [ "$WIZ" = 0 ] && [ "$MODE" != verify ] && [ "$MODE" != rollback ]; then
  [ -n "$NTP" ] || NTP="$D_NTP"
fi
if [ "$MODE" != rollback ]; then
  case "$PROFILE" in standalone|with-box) ;; *) echo "Ismeretlen profil: $PROFILE (standalone vagy with-box)"; exit 2 ;; esac
fi
PERMIT_EXTRA=$(echo "$PERMIT_EXTRA" | tr ' ' '\n' | grep -v '^$' | sort -u | sed 's/^/ /' | tr -d '\n')

# Egyenerteku nem interaktiv parancssor (tomeges telepiteshez, naplohoz)
CMDLINE="sudo bash $0 --profile $PROFILE"
for x in $PERMIT_EXTRA; do CMDLINE="$CMDLINE --permit-open $x"; done
[ -n "$NTP" ] && CMDLINE="$CMDLINE --ntp $NTP"
[ -n "$ENABLE" ] && CMDLINE="$CMDLINE --enable $ENABLE"
[ -n "$ONLY" ] && CMDLINE="$CMDLINE --only $ONLY"
[ -n "$SKIP" ] && CMDLINE="$CMDLINE --skip $SKIP"
[ -n "$PORTS_FILE" ] && CMDLINE="$CMDLINE --ports-file $PORTS_FILE"

if [ "$WIZ" = 1 ]; then
  { echo; echo "Osszefoglalo"
    echo "   Profil:              $PROFILE"
    if [ -n "$PRODUCT_FW_TABLE" ]; then echo "   Tuzfal:              a termek sajat tuzfala ($PRODUCT_FW_TABLE), a szkript nem modositja"
    else echo "   Tuzfal:              FIGYELEM: a termek tuzfala nem fut. A hardeninget a termek telepitese utan futtasd."; fi
    [ "$PROFILE" = with-box ] && echo "   ViVeSec Box:         nem kell megadni, a parositast a termek vegzi"
    [ -n "$PERMIT_EXTRA" ] && echo "   Extra alagutcelok:   ${PERMIT_EXTRA# } (--permit-open, csak belso teszthez)"
    echo "   NTP:                 ${NTP:-valtozatlan}"
    echo "   Kapcsolos modulok:   ${ENABLE:-nincs}"
    echo "   Mod:                 $([ "$MODE" = apply ] && echo 'APPLY (alkalmazas)' || echo 'dry-run')"
    echo "   Ugyanez kerdes nelkul:"
    echo "     $CMDLINE$([ "$MODE" = apply ] && echo ' --apply')"; echo; } > /dev/tty
  yesno "Indulhat?" i || { echo "Megszakitva, nem tortent valtoztatas."; exit 0; }
fi

# Portlista: beepitett (a ViVeSec-csapat listaja, 2026-12), vagy halado esetben --ports-file
PORTS_SRC="beepitett"
if [ -n "$PORTS_FILE" ]; then
  [ -f "$PORTS_FILE" ] || { echo "A portlista-fajl nem talalhato: $PORTS_FILE"; exit 2; }
  PORTS=$(sed 's/#.*//' "$PORTS_FILE" | awk 'NF>=1 {print $1, ($2==""?"mgmt":$2)}'); PORTS_SRC="$PORTS_FILE"
elif [ "$PROFILE" = with-box ]; then
  # ViVeSec-lista (2026-12): Office-AI 8443 es 443, Matrix-AI 7476, UPnP 1900, parositas 80, ICMP. SSH 22 mindig.
  PORTS="8443/tcp lan
443/tcp lan
7476/tcp lan
1900/udp lan
80/tcp lan
icmp any"
else
  PORTS="8443/tcp lan
443/tcp lan
7476/tcp lan
icmp any"
fi
# ViveFlow: csak ha a termek telepitoje bekapcsolta. A portot a termek beallitasa adja, ures ertek: csak helyben fut.
if [ -z "$PORTS_FILE" ] && systemctl is-enabled -q vivesec-matrix-superagent.service 2>/dev/null; then
  VF_PORT=$(sed -nE "s/^[[:space:]]*MATRIX_SUPERAGENT_TLS_PORT[[:space:]]*=[[:space:]]*[\"']?([0-9]*).*/p\1/p" /etc/vivesec-matrix/matrix.conf 2>/dev/null | tail -1)
  VF_PORT=${VF_PORT:-p8444}; VF_PORT=${VF_PORT#p}
  [ -n "$VF_PORT" ] && PORTS="$PORTS
$VF_PORT/tcp lan"
fi

TS=$(date +%Y%m%d-%H%M%S)
BK="/var/backups/vivesec-hardening/$TS"
LOG="$BK/hardening.log"
N_CHANGE=0; N_SAME=0; N_WARN=0

c_g=$'\033[32m'; c_y=$'\033[33m'; c_r=$'\033[31m'; c_b=$'\033[1m'; c_0=$'\033[0m'
[ -t 1 ] || { c_g=""; c_y=""; c_r=""; c_b=""; c_0=""; }
say()  { echo "$*"; [ "$MODE" = apply ] && echo "$*" | sed 's/\x1b\[[0-9;]*m//g' >> "$LOG"; return 0; }
hdr()  { say ""; say "${c_b}== $* ==${c_0}"; }
same() { N_SAME=$((N_SAME+1)); say "   [rendben]  $*"; }
chg()  { N_CHANGE=$((N_CHANGE+1)); if [ "$MODE" = apply ]; then say "   ${c_g}[beallitva]${c_0} $*"; else say "   ${c_y}[valtozna]${c_0}  $*"; fi; }
warn() { N_WARN=$((N_WARN+1)); say "   ${c_r}[FIGYELEM]${c_0} $*"; }
note() { say "   [info]     $*"; }
apply() { [ "$MODE" = apply ]; }
in_list() { case ",$2," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }
want() {  # want <modul>: fusson-e
  local m="$1"
  if [ -n "$ONLY" ]; then in_list "$m" "$ONLY" || return 1; fi
  in_list "$m" "$SKIP" && return 1
  return 0
}
opt() { in_list "$1" "$ENABLE"; }

# ---------------------------------------------------------------- mentes es visszaallitas alapjai
bk() {  # bk <fajl>: modositas elotti mentes, vagy az uj fajl feljegyzese
  local f="$1"
  apply || return 0
  if [ -e "$f" ]; then
    [ -e "$BK/files$f" ] || { mkdir -p "$BK/files$(dirname "$f")"; cp -a "$f" "$BK/files$f"; }
  else
    grep -qxF "$f" "$BK/created.list" 2>/dev/null || echo "$f" >> "$BK/created.list"
  fi
}
put() {  # put <cel> <mod> : a tartalom stdin-rol jon. Csak akkor ir, ha elter.
  local dst="$1" mode="$2" tmp; tmp=$(mktemp); cat > "$tmp"
  if [ -f "$dst" ] && cmp -s "$tmp" "$dst" && [ "$(stat -c %a "$dst")" = "$mode" ]; then
    same "$dst"; rm -f "$tmp"; return 1
  fi
  chg "$dst"
  if apply; then bk "$dst"; mkdir -p "$(dirname "$dst")"; install -o root -g root -m "$mode" "$tmp" "$dst"; fi
  rm -f "$tmp"; return 0
}
setkv() {  # setkv <fajl> <kulcs> <ertek> <elvalaszto>: kulcs beallitasa konfigfajlban
  local f="$1" k="$2" v="$3" sep="$4" cur
  [ -f "$f" ] || { warn "$f nem letezik, $k nincs beallitva"; return 0; }
  cur=$(grep -E "^[[:space:]]*${k}[[:space:]=]" "$f" | tail -1 | sed -E "s/^[[:space:]]*${k}[[:space:]]*=?[[:space:]]*//")
  if [ "${cur,,}" = "${v,,}" ]; then same "$f: $k = $v"; return 0; fi
  chg "$f: $k = $v (eddig: ${cur:-nincs})"
  apply || return 0
  bk "$f"
  if grep -qE "^[[:space:]]*${k}[[:space:]=]" "$f"; then
    # az elso aktiv sor csereje, a tovabbi aktiv sorok kikommentelese
    awk -v k="$k" -v line="${k}${sep}${v}" 'BEGIN{d=0} { if ($0 ~ "^[[:space:]]*" k "[[:space:]=]") { if (!d) {print line; d=1} else print "#" $0; next } print }' "$f" > "$f.vvs" && cat "$f.vvs" > "$f"; rm -f "$f.vvs"
  else
    echo "${k}${sep}${v}" >> "$f"
  fi
}
svc_off() {  # svc_off <unit>: letiltas es leallitas, a korabbi allapot feljegyzesevel
  local u="$1" en ac
  en=$(systemctl is-enabled "$u" 2>/dev/null | head -1); ac=$(systemctl is-active "$u" 2>/dev/null | head -1)
  case "$en" in ""|not-found) note "$u nincs telepitve"; return 0 ;; esac
  if [ "$ac" != active ] && { [ "$en" = disabled ] || [ "$en" = masked ]; }; then same "$u letiltva"; return 0; fi
  chg "$u letiltasa (eddig: enabled=$en active=$ac)"
  apply || return 0
  echo "$u|$en|$ac" >> "$BK/services.list"
  systemctl disable --now "$u" >> "$LOG" 2>&1 || warn "$u letiltasa nem sikerult, lasd $LOG"
}
pkg_install() {  # pkg_install <csomagok...>
  local miss="" p
  for p in "$@"; do dpkg -s "$p" >/dev/null 2>&1 || miss="$miss $p"; done
  [ -z "$miss" ] && { same "telepitve: $*"; return 0; }
  chg "csomagtelepites:$miss"
  apply || return 0
  echo "$miss" >> "$BK/installed.list"
  if ! apt-get -o DPkg::Lock::Timeout=180 install -y --no-install-recommends $miss >> "$LOG" 2>&1; then
    warn "a telepites nem sikerult ($miss). Van halozat es friss csomaglista? (sudo apt update) Lasd $LOG"; return 1
  fi
}
state_snapshot() {  # a termek es a platform allapota, a futas elotti es utani osszeveteshez
  {
    echo "nvidia-smi=$(nvidia-smi >/dev/null 2>&1 && echo ok || echo HIBA)"
    # Az idozitett, egyszer lefuto (oneshot) termekszolgaltatasok allapota percenkent valtozik: ezek kimaradnak
    for u in $(systemctl list-units --type=service --all --no-legend --plain 'vivetech-*' 'vivesec-*' 2>/dev/null | awk '{print $1}') docker.service containerd.service nginx.service dgx-dashboard.service ssh.socket; do
      [ "$(systemctl show -p Type --value "$u" 2>/dev/null)" = oneshot ] && continue
      echo "$u=$(systemctl is-active "$u" 2>/dev/null | head -1)"
    done
    echo "nft-termek-tabla=${PRODUCT_FW_TABLE:-NINCS}"
    [ -n "$PRODUCT_FW_TABLE" ] && echo "nft-input-szabalyok=$(nft list chain inet "$PRODUCT_FW_TABLE" input 2>/dev/null | grep -c accept)"
    echo "port-22=$(ss -tlnH 2>/dev/null | grep -c ':22 ')"
    echo "port-8443=$(ss -tlnH 2>/dev/null | grep -c ':8443 ')"
    echo "ip_forward=$(sysctl -n net.ipv4.ip_forward 2>/dev/null)"
    echo "luks-vault=$(lsblk -rno TYPE 2>/dev/null | grep -c crypt)"
  } 2>/dev/null | sort
}

# ================================================================ ROLLBACK
if [ "$MODE" = rollback ]; then
  [ -d "$RB_DIR" ] || { echo "Add meg a mentes mappajat: --rollback /var/backups/vivesec-hardening/<idopont>"; ls -d /var/backups/vivesec-hardening/*/ 2>/dev/null; exit 1; }
  echo "Visszaallitas innen: $RB_DIR"
  if [ -d "$RB_DIR/files" ]; then
    (cd "$RB_DIR/files" && find . -type f -o -type l | sed 's/^\.//') | while read -r f; do cp -a "$RB_DIR/files$f" "$f" && echo "  visszaallitva: $f"; done
  fi
  if [ -f "$RB_DIR/created.list" ]; then while read -r f; do [ -n "$f" ] && rm -f "$f" && echo "  torolve: $f"; done < "$RB_DIR/created.list"; fi
  if [ -f "$RB_DIR/chmod.list" ]; then while IFS='|' read -r m f; do [ -e "$f" ] && chmod "$m" "$f" && echo "  jogosultsag vissza: $m $f"; done < "$RB_DIR/chmod.list"; fi
  if [ -f "$RB_DIR/services.list" ]; then
    while IFS='|' read -r u en ac; do
      [ "$en" = enabled ] && systemctl enable "$u" >/dev/null 2>&1
      [ "$ac" = active ] && systemctl start "$u" >/dev/null 2>&1
      echo "  szolgaltatas vissza: $u ($en/$ac)"
    done < "$RB_DIR/services.list"
  fi
  if [ -f "$RB_DIR/chage.list" ]; then while IFS='|' read -r u m; do chage -M "${m:-99999}" -I -1 "$u" && echo "  jelszolejarat vissza: $u ($m)"; done < "$RB_DIR/chage.list"; fi
  if [ -f "$RB_DIR/touched-ufw" ]; then ufw --force disable >/dev/null 2>&1; [ -d "$RB_DIR/ufw.etc" ] && cp -a "$RB_DIR/ufw.etc/." /etc/ufw/; echo "  UFW kikapcsolva, a korabbi beallitasok visszaallitva"; fi
  [ -f "$RB_DIR/default-target" ] && systemctl set-default "$(cat "$RB_DIR/default-target")" >/dev/null 2>&1
  [ -f "$RB_DIR/purged.list" ] && echo "  Eltavolitott csomagok (kezzel visszatelepithetok): $(tr '\n' ' ' < "$RB_DIR/purged.list")"
  [ -f "$RB_DIR/installed.list" ] && echo "  A telepitett csomagok fent maradtak: $(tr '\n' ' ' < "$RB_DIR/installed.list")"
  systemctl daemon-reload
  sysctl --system >/dev/null 2>&1
  [ -f "$RB_DIR/touched-grub" ] && update-grub >/dev/null 2>&1 && echo "  GRUB ujrageneralva"
  if [ -f "$RB_DIR/touched-audit" ]; then augenrules --load >/dev/null 2>&1; echo "  audit-szabalyok ujratoltve"; fi
  systemctl restart systemd-journald 2>/dev/null
  mount -o remount /dev/shm 2>/dev/null
  if sshd -t 2>/dev/null; then systemctl reload ssh 2>/dev/null || systemctl restart ssh 2>/dev/null; echo "  sshd ujratoltve"; else echo "  FIGYELEM: sshd -t hibat jelez, ellenorizd kezzel!"; fi
  echo "Kesz. A kernelparameterek es a modul-tiltasok teljes visszaallasahoz ujrainditas kell."
  exit 0
fi

# ================================================================ VERIFY
verify() {
  local ok=0 bad=0 inf=0
  v() {  # v <azonosito> <leiras> <parancs> <elvart regex>
    local out; out=$(bash -c "$3" 2>&1 | tr '\n' ' ' | sed 's/  */ /g; s/ $//')
    if echo "$out" | grep -Eq -- "$4"; then ok=$((ok+1)); printf '  %s[OK]%s     %-7s %-52s %s\n' "$c_g" "$c_0" "$1" "$2" "${out:0:60}"
    else bad=$((bad+1)); printf '  %s[ELTER]%s  %-7s %-52s %s\n' "$c_r" "$c_0" "$1" "$2" "${out:0:60}"; fi
  }
  i() { inf=$((inf+1)); printf '  [INFO]   %-7s %-52s %s\n' "$1" "$2" "$(bash -c "$3" 2>&1 | tr '\n' ' ' | cut -c1-60)"; }
  echo; echo "${c_b}Ellenorzes: $(hostname)  $(date '+%F %T')${c_0}"
  echo " Profil: $PROFILE  (portlista: $PORTS_SRC)  tuzfal: ${PRODUCT_FW_TABLE:-NINCS}"
  echo " Platform es termek"
  v PLAT  "GPU mukodik"                               "nvidia-smi >/dev/null 2>&1 && echo ok" '^ok$'
  v OS-36 "Termek-tuzfal el (nft vivesec_matrix)"     "echo ${PRODUCT_FW_TABLE:-NINCS}" '^vivesec_'
  v OS-36 "Bejovo alapszabaly: DROP"                  "nft list chain inet ${PRODUCT_FW_TABLE:-x} input 2>/dev/null | grep -c 'policy drop'" '^1$'
  v PLAT  "UFW kikapcsolva (egy tuzfal elv)"          "ufw status | head -1" 'inactive'
  v PLAT  "ip_forward = 1 (Docker)"                   "sysctl -n net.ipv4.ip_forward" '^1$'
  v PLAT  "8443 es 22 hallgat"                        "ss -tlnH | grep -cE ':(22|8443) '" '^[2-9]'
  while read -r pp src; do
    [ -n "$pp" ] || continue
    port=${pp%/*}; proto=${pp#*/}
    if [ "$pp" = icmp ]; then
      v OS-36 "Profil: ICMP engedve (termek-tuzfal)" "nft list ruleset 2>/dev/null | grep -cE 'protocol icmp accept|icmp type .* accept'" '^[1-9]'
      continue
    fi
    v OS-36 "Profil port engedve (termek-tuzfal): $pp" "nft list ruleset 2>/dev/null | grep -E '$proto dport (\\{[^}]*\\b)?$port\\b' | grep -cE 'accept( comment \"[^\"]*\")?\$'" '^[1-9]'
  done <<< "$PORTS"
  v OS-36 "mDNS (5353/udp) nincs engedve"             "nft list ruleset 2>/dev/null | grep -E 'udp dport (\\{[^}]*\\b)?5353\\b' | grep -cE 'accept( comment \"[^\"]*\")?\$'" '^0$'
  [ "$PROFILE" = standalone ] && v OS-36 "SSDP (1900/udp) nincs engedve (standalone)" "nft list ruleset 2>/dev/null | grep -E 'udp dport (\\{[^}]*\\b)?1900\\b' | grep -cE 'accept( comment \"[^\"]*\")?\$'" '^0$'
  v OS-06 "Secure Boot"                               "mokutil --sb-state | head -1" 'enabled'
  v OS-22 "CPU-mitigaciok bekapcsolva"                "grep -c 'mitigations=off' /proc/cmdline" '^0$'
  echo " Kernel es halozat"
  v OS-18 "ASLR, ptrace, suid_dumpable"               "sysctl -n kernel.randomize_va_space kernel.yama.ptrace_scope fs.suid_dumpable" '^2 2 0$'
  v OS-19 "kptr_restrict, dmesg_restrict, bpf_jit"    "sysctl -n kernel.kptr_restrict kernel.dmesg_restrict net.core.bpf_jit_harden" '^2 1 2$'
  v OS-20 "ICMP redirect kuldes es fogadas tiltva"    "sysctl -n net.ipv4.conf.all.send_redirects net.ipv4.conf.default.send_redirects net.ipv4.conf.default.accept_redirects net.ipv4.conf.all.secure_redirects net.ipv6.conf.all.accept_redirects" '^0 0 0 0 0$'
  v OS-20 "source route, martian log, IPv6 RA"        "sysctl -n net.ipv4.conf.default.accept_source_route net.ipv4.conf.all.log_martians net.ipv6.conf.all.accept_ra" '^0 1 0$'
  v OS-14 "Fajlrendszer- es protokollmodulok tiltva"  "for m in cramfs freevxfs hfs hfsplus jffs2 udf tipc rds sctp; do modprobe -n -v \$m 2>&1 | grep -q '/bin/false' || echo \$m; done | wc -w" '^0$'
  i OS-14 "usb-storage (kapcsolos)"                   "modprobe -n -v usb-storage 2>&1 | head -1"
  i OS-10 "/dev/shm es /tmp opciok (kapcsolos)"       "findmnt -no OPTIONS /dev/shm; findmnt -no OPTIONS /tmp || echo '/tmp nincs kulon csatolva'"
  v OS-21 "AppArmor fut"                              "aa-status 2>/dev/null | grep -c 'apparmor module is loaded'" '^1$'
  echo " Szolgaltatasok"
  v OS-11 "ModemManager, remote desktop, cups, apport all" "systemctl is-active ModemManager gnome-remote-desktop cups cups-browsed apport | grep -c '^active'" '^0$'
  i OS-11 "telnet/ftp kliens (kivetel: az ubuntu-standard resze)" "dpkg -l inetutils-telnet telnet ftp tnftp 2>/dev/null | grep -c '^ii'"
  i OS-12 "avahi (fut, a tuzfal az 5353-at nem engedi)" "systemctl is-active avahi-daemon"
  i OS-15 "Alapertelmezett target (kapcsolos)"        "systemctl get-default"
  v OS-17 "crontab es cron.d jogosultsag"             "stat -c %a /etc/crontab /etc/cron.d" '^600 700$'
  echo " Fiokok es hitelesites"
  v OS-23 "Csak a root UID 0, es zarolt"              "awk -F: '\$3==0{print \$1}' /etc/passwd; passwd -S root | cut -d' ' -f2" '^root L$'
  v OS-24 "sudo: pty, naplo, nincs NOPASSWD"          "grep -rhs -E 'use_pty|logfile' /etc/sudoers /etc/sudoers.d | wc -l; grep -rhs NOPASSWD /etc/sudoers /etc/sudoers.d | grep -vc '^[[:space:]]*#'" '^[2-9][0-9]* 0$'
  i OS-03 "Automatikus biztonsagi frissites (kapcsolos)" "systemctl is-enabled unattended-upgrades 2>/dev/null"
  v OS-24 "su korlatozva (pam_wheel)"                 "grep -c '^auth.*pam_wheel.so.*group=sugroup' /etc/pam.d/su" '^1$'
  v OS-25 "pwquality: minlen 14"                      "grep -rhs '^minlen' /etc/security/pwquality.conf.d/ | tail -1" '14'
  v OS-25 "PAM: pwquality es pwhistory aktiv"         "grep -cE 'pam_pwquality|pam_pwhistory' /etc/pam.d/common-password" '^2$'
  v OS-25 "Jelszo-szotar megvan (kulonben minden jelszovaltas hibat ad)" "ls /var/cache/cracklib/cracklib_dict.pwd* 2>/dev/null | wc -l; grep -rhs '^dictcheck' /etc/security/pwquality.conf.d/ | tr -d ' '" '^[1-9][0-9]* dictcheck=1$|dictcheck=0$'
  v OS-25 "PAM: nincs nullok"                         "grep -c nullok /etc/pam.d/common-auth" '^0$'
  v OS-26 "PAM: faillock aktiv"                       "grep -c pam_faillock /etc/pam.d/common-auth" '^2$'
  v OS-26 "faillock: deny 5, unlock 900"              "grep -E '^(deny|unlock_time)' /etc/security/faillock.conf | tr -d ' '" 'deny=5 unlock_time=900'
  v OS-26 "Jelszolejarat 365 nap, inaktiv 45"         "grep -E '^PASS_MAX_DAYS' /etc/login.defs | awk '{print \$2}'; useradd -D | grep INACTIVE" '^365 INACTIVE=45$'
  v OS-27 "TMOUT es umask"                            "grep -hc -E 'TMOUT=900|umask 027' /etc/profile.d/60-vivesec.sh" '^2$'
  v OS-29 "Banner OS-verzio nelkul"                   "grep -ciE 'ubuntu|\\\\[vrms]' /etc/issue /etc/issue.net | cut -d: -f2" '^0 0$'
  echo " SSH"
  v OS-30 "root-belepes tiltva"                       "sshd -T 2>/dev/null | grep -i '^permitrootlogin'" ' no$'
  i OS-30 "Jelszavas belepes az admin fioknak"        "u=\$(sshd -T 2>/dev/null | awk '/^allowusers/{print \$2; exit}'); sshd -T -C user=\${u:-root},host=x,addr=127.0.0.1 2>/dev/null | grep '^passwordauthentication'"
  i OS-30 "Interaktiv kulcsok (opcio nelkul)"         "cat /home/*/.ssh/authorized_keys 2>/dev/null | grep -cE '^(ssh-|ecdsa-|sk-)'"
  v OS-32 "LoginGraceTime, ClientAlive, MaxStartups"  "sshd -T 2>/dev/null | grep -E '^(logingracetime|clientaliveinterval|clientalivecountmax|maxstartups) ' | sort | awk '{print \$2}'" '^2 300 30 10:30:60$'
  v OS-33 "Nincs gyenge MAC (sha1, umac-64)"          "sshd -T 2>/dev/null | grep '^macs' | grep -cE 'sha1|umac-64|md5'" '^0$'
  v OS-34 "Tovabbitas korlatozva"                     "sshd -T 2>/dev/null | grep -E '^(allowagentforwarding|allowtcpforwarding) ' | sort | awk '{print \$2}'" '^no local$'
  v OS-35 "LogLevel VERBOSE, sshd_config 600"         "sshd -T 2>/dev/null | awk '/^loglevel/{print \$2}'; stat -c %a /etc/ssh/sshd_config" '^VERBOSE 600$'
  echo " Naplozas es integritas"
  v OS-38 "journald: tartos, korlatozott"             "grep -hsc -E 'Storage=persistent|SystemMaxUse=' /etc/systemd/journald.conf.d/60-vivesec.conf" '^2$'
  v OS-40 "auditd fut"                                "systemctl is-active auditd" '^active$'
  v OS-40 "audit=1 beallitva (a kov. bekapcsolaskor el)" "grep -o 'audit=1' /proc/cmdline || grep -ho 'audit=1' /boot/grub/grub.cfg 2>/dev/null | head -1" 'audit=1'
  v OS-41 "Audit-szabalyok betoltve (legalabb 25)"    "auditctl -l 2>/dev/null | grep -c '^-[aw] '" '^(2[5-9]|[3-9][0-9]|[0-9]{3})$'
  v OS-43 "Idoszinkron mukodik"                       "timedatectl show -p NTPSynchronized --value" '^yes$'
  i OS-43 "Idoszerver"                                "timedatectl show-timesync -p ServerName --value"
  echo " Frissites es fajlrendszer"
  v OS-03 "unattended-upgrades: NVIDIA-kizaras"       "apt-config dump | grep -c 'Package-Blacklist:: \"nvidia-\"'" '^1$'
  v OS-04 "DGX Dashboard frissites tiltva"            "grep -c '\"enabled\": *false' /opt/nvidia/dgx-dashboard/settings.json 2>/dev/null" '^1$'
  v OS-44 "passwd, shadow jogosultsag"                "stat -c %a /etc/passwd /etc/shadow /etc/gshadow" '^644 640 640$'
  v OS-45 "Nincs mindenki altal irhato fajl"          "find / -xdev -type f -perm -0002 -not -path '/var/lib/docker/*' -not -path '/tmp/*' -not -path '/var/tmp/*' 2>/dev/null | wc -l" '^0$'
  i OS-03 "Frissitheto csomagok"                      "apt list --upgradable 2>/dev/null | grep -c upgradable"
  i OS-03 "Firmware-frissites elerheto"               "fwupdmgr get-updates --no-unreported-check 2>&1 | grep -c 'New version'"
  i OS-08 "GRUB-jelszo (kapcsolos)"                   "grep -c '^set superusers' /boot/grub/grub.cfg"
  i OS-09 "Root fajlrendszer titkositasa"             "findmnt -no SOURCE / | grep -q mapper && echo titkositott || echo 'NEM titkositott'"
  echo; echo "Eredmeny: ${c_g}$ok rendben${c_0}, ${c_r}$bad elter${c_0}, $inf tajekoztato."
  [ "$bad" -eq 0 ]
}
if [ "$MODE" = verify ]; then verify; exit $?; fi

# ================================================================ APPLY / DRY-RUN
if apply; then mkdir -p "$BK"; chmod 700 /var/backups/vivesec-hardening "$BK"; : > "$LOG"; state_snapshot > "$BK/pre.state"; fi
say "${c_b}ViVeSec AI Box OS hardening v$SCRIPT_VERSION${c_0}  gep: $(hostname)  profil: $PROFILE  mod: $MODE"
if apply; then
  bk "$PROFILE_FILE"; mkdir -p /etc/vivesec
  printf 'PROFILE=%s\nPORTS_FILE=%s\nPERMIT_OPEN=%s\nNTP=%s\nENABLE=%s\nAPPLIED=%s\nSCRIPT_VERSION=%s\nCMDLINE=%s\n' \
    "$PROFILE" "$PORTS_SRC" "$(echo $PERMIT_EXTRA)" "$NTP" "$ENABLE" "$TS" "$SCRIPT_VERSION" "$CMDLINE" > "$PROFILE_FILE"
fi
apply && say "Mentes es naplo: $BK" || say "DRY-RUN: semmi nem valtozik. Alkalmazas: --apply"
apply && say "Tarts nyitva egy masik root munkamenetet (sudo -i) a futas vegeig."

# ---------------------------------------------------------------- sysctl (F-08, OS-18/19/20)
if want sysctl; then
  hdr "sysctl: kernel- es halozati parameterek"
  if put /etc/sysctl.d/60-vivesec-hardening.conf 644 <<'EOF'
# ViVeSec AI Box hardening. Az ip_forward es az rp_filter szandekosan valtozatlan (Docker, Ubuntu-alap).
kernel.randomize_va_space = 2
kernel.yama.ptrace_scope = 2
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
net.core.bpf_jit_harden = 2
fs.suid_dumpable = 0
fs.protected_symlinks = 1
fs.protected_hardlinks = 1
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.icmp_ignore_bogus_error_responses = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.secure_redirects = 0
net.ipv4.conf.default.secure_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.default.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv6.conf.default.accept_source_route = 0
net.ipv4.conf.all.log_martians = 1
net.ipv4.conf.default.log_martians = 1
net.ipv4.tcp_syncookies = 1
net.ipv6.conf.all.accept_ra = 0
net.ipv6.conf.default.accept_ra = 0
EOF
  then
    if apply; then
      sysctl --system >> "$LOG" 2>&1
      [ "$(sysctl -n net.ipv4.ip_forward)" = 1 ] || { sysctl -w net.ipv4.ip_forward=1 >/dev/null; warn "ip_forward visszaallitva 1-re (Docker)"; }
    fi
  fi
fi

# ---------------------------------------------------------------- kernelmodulok (F-07, OS-14)
if want kmod; then
  hdr "kmod: nem hasznalt fajlrendszer- es protokollmodulok tiltasa"
  {
    echo "# ViVeSec AI Box hardening. Az overlay es a squashfs szandekosan nincs tiltva (Docker, snap)."
    for m in cramfs freevxfs hfs hfsplus jffs2 udf dccp tipc rds sctp; do echo "install $m /bin/false"; echo "blacklist $m"; done
    if opt usb-storage; then echo "install usb-storage /bin/false"; echo "blacklist usb-storage"; fi
  } | put /etc/modprobe.d/vivesec-hardening.conf 644
  opt usb-storage || note "usb-storage nincs tiltva (kapcsolos: --enable usb-storage)"
  for m in cramfs freevxfs hfs hfsplus jffs2 udf tipc rds sctp; do lsmod | grep -qw "^$m" && warn "$m most be van toltve, ujrainditas utan tiltodik"; done
fi

# ---------------------------------------------------------------- szolgaltatasok (F-06, OS-11)
if want services; then
  hdr "services: felesleges szolgaltatasok"
  svc_off ModemManager.service
  svc_off gnome-remote-desktop.service
  svc_off cups.service
  svc_off cups-browsed.service
  svc_off cups.socket
  # apport: hibajelento. Indulaskor fs.suid_dumpable=2-re allitja, ami felulirja a sysctl 0-s erteket (CIS 1.5.3, OS-18)
  for u in apport.service apport-autoreport.path apport-autoreport.timer apport-forward.socket; do svc_off "$u"; done
  if apply && [ "$(sysctl -n fs.suid_dumpable 2>/dev/null)" != 0 ]; then sysctl -q -w fs.suid_dumpable=0 >> "$LOG" 2>&1; fi
  if opt services-extended; then
    for u in lldpd.service wpa_supplicant.service multipathd.service multipathd.socket iscsid.socket open-iscsi.service openvpn.service lxd-installer.socket; do svc_off "$u"; done
  else
    note "lldpd, wpa_supplicant, multipathd, iscsid, openvpn, lxd-installer erintetlen (kapcsolos: --enable services-extended)"
  fi
  if systemctl list-unit-files 'vivetech-spark-discovery*' --no-legend 2>/dev/null | grep -q .; then
    note "avahi-daemon erintetlen: a vivetech-spark-discovery hasznalja (dokumentalt kivetel)"
  else
    note "avahi-daemon erintetlen. A termek tuzfala az mDNS-t (5353) nem engedi be, igy kivulrol nem erheto el."
  fi
fi

# ---------------------------------------------------------------- titkositatlan kliensek (F-06, OS-11)
if want clients; then
  hdr "clients: telnet es ftp kliens eltavolitasa"
  inst=""; for p in inetutils-telnet telnet ftp tnftp; do dpkg -s "$p" >/dev/null 2>&1 && inst="$inst $p"; done
  if [ -z "$inst" ]; then same "nincs telepitve telnet vagy ftp kliens"
  else
    extra=$(apt-get -s remove $inst 2>/dev/null | awk '/^Remv /{print $2}' | grep -vxE 'inetutils-telnet|telnet|ftp|tnftp' | tr '\n' ' ')
    if [ -n "$extra" ]; then note "kihagyva: az eltavolitas ezeket is vinne: $extra (dokumentalt kivetel)"
    else
      chg "eltavolitas:$inst"
      if apply; then echo "$inst" | tr ' ' '\n' | grep . >> "$BK/purged.list"; apt-get -o DPkg::Lock::Timeout=180 purge -y $inst >> "$LOG" 2>&1 || warn "az eltavolitas nem sikerult, lasd $LOG"; fi
    fi
  fi
fi

# ---------------------------------------------------------------- SSH (F-02, F-16, OS-30..35)
if want ssh; then
  hdr "ssh: kiegeszito SSH-beallitasok (a termek sajat SSH-fajlja, ha van, erintetlen)"
  # A termek dokumentalt SSH-hozzaferesei (README: ssh -L 8080 / 8180), es a DGX Dashboard
  PERMIT_BASE="127.0.0.1:8080 localhost:8080 127.0.0.1:8180 localhost:8180 127.0.0.1:11000 localhost:11000"
  SSHF=/etc/ssh/sshd_config.d/00-vivesec-hardening.conf   # ABC-ben a prep-v2 ele kerul, igy globalis ervenyu
  keyonly=0
  if opt ssh-key-only; then
    keyonly=1
    _users=$(sshd -T 2>/dev/null | awk '/^allowusers/{for(i=2;i<=NF;i++)print $i}')
    # AllowUsers nelkul (uj szoftver) minden bejelentkezni kepes fiokot nezunk
    [ -n "$_users" ] || _users=$(awk -F: '$3>=1000 && $3<60000 && $7 !~ /(nologin|false)$/ {print $1}' /etc/passwd)
    for u in $_users; do
      h=$(getent passwd "$u" | cut -d: -f6)
      [ -s "$h/.ssh/authorized_keys" ] && grep -qE '^(ssh-|ecdsa-|sk-)' "$h/.ssh/authorized_keys" || { keyonly=0; warn "ssh-key-only KIHAGYVA: $u fioknak nincs korlatozas nelkuli, interaktiv kulcsa ($h/.ssh/authorized_keys). A restrict vagy command= opcios kulcsok (pl. alagutkulcs) nem szamitanak."; }
    done
  fi
  {
    cat <<'EOF'
# ViVeSec AI Box hardening. A 00-vivesec-prep-v2.conf (ha van) ele rendezodik.
# Az alabbi negy ertek megegyezik a termek fajljaval, termek nelkuli gepen ezek adjak az alapvedelmet.
PermitRootLogin no
PermitEmptyPasswords no
X11Forwarding no
MaxAuthTries 3
LoginGraceTime 30
ClientAliveInterval 300
ClientAliveCountMax 2
MaxSessions 10
MaxStartups 10:30:60
LogLevel VERBOSE
Banner /etc/issue.net
HostbasedAuthentication no
IgnoreRhosts yes
PermitUserEnvironment no
GSSAPIAuthentication no
AllowAgentForwarding no
PermitTunnel no
AllowTcpForwarding local
@@PERMITOPEN@@
KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,curve25519-sha256@libssh.org
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com
EOF
    if [ "$keyonly" = 1 ]; then printf '%s\n' '# --enable ssh-key-only: a jelszavas belepes tiltasa mindenkinek' 'Match all' '    PasswordAuthentication no' '    KbdInteractiveAuthentication no'; fi
  } | sed "s|^@@PERMITOPEN@@\$|PermitOpen ${PERMIT_BASE}${PERMIT_EXTRA}|" > /tmp/vvs-ssh.$$
  if put "$SSHF" 600 < /tmp/vvs-ssh.$$; then
    if apply; then
      if sshd -t >> "$LOG" 2>&1; then
        systemctl reload ssh >> "$LOG" 2>&1 || systemctl restart ssh >> "$LOG" 2>&1
        note "sshd ujratoltve. A meglevo munkamenetek megmaradnak. Uj belepest egy MASIK ablakbol tesztelj."
      else
        if [ -e "$BK/files$SSHF" ]; then cp -a "$BK/files$SSHF" "$SSHF"; else rm -f "$SSHF"; fi
        warn "sshd -t hibat jelzett, a valtozas visszavonva (lasd $LOG). Az SSH valtozatlan."
      fi
    fi
  fi
  rm -f /tmp/vvs-ssh.$$
  if [ "$(stat -c %a /etc/ssh/sshd_config)" != 600 ]; then
    chg "/etc/ssh/sshd_config jogosultsag 600"
    apply && { echo "$(stat -c %a /etc/ssh/sshd_config)|/etc/ssh/sshd_config" >> "$BK/chmod.list"; chmod 600 /etc/ssh/sshd_config; }
  else same "/etc/ssh/sshd_config 600"; fi
  for k in $(grep -ohE 'permitopen="[^"]+"' /home/*/.ssh/authorized_keys /root/.ssh/authorized_keys 2>/dev/null | cut -d'"' -f2 | sort -u); do
    case " $PERMIT_BASE$PERMIT_EXTRA " in *" $k "*) ;; *) warn "egy authorized_keys kulcs a(z) $k alagutat hasznalja. Ez nincs az engedett celok kozott ($PERMIT_BASE), az alagut nem fog mukodni." ;; esac
  done
  [ "$keyonly" = 1 ] || note "A jelszavas SSH-belepes megmarad. Sajat kulcs telepitese es tesztelese utan: --enable ssh-key-only"
fi

# ---------------------------------------------------------------- sudo es su (F-05, OS-24)
if want sudo; then
  hdr "sudo: naplofajl, idokorlat, su korlatozasa"
  tmp=$(mktemp)
  cat > "$tmp" <<'EOF'
# ViVeSec AI Box hardening
Defaults use_pty
Defaults logfile="/var/log/sudo.log"
Defaults timestamp_timeout=15
# A sudo-val futtatott parancsok umask-ja marad a gyari 022, hogy a telepitok fajljai olvashatok maradjanak.
Defaults umask=0022
Defaults umask_override
EOF
  if visudo -cf "$tmp" >/dev/null 2>&1; then put /etc/sudoers.d/60-vivesec-hardening 440 < "$tmp"; else warn "a sudoers-fajl szintaktikailag hibas, kihagyva"; fi
  rm -f "$tmp"
  apply && ! visudo -c >/dev/null 2>&1 && { rm -f /etc/sudoers.d/60-vivesec-hardening; warn "visudo -c hibat jelzett, a fajl eltavolitva"; }
  if getent group sugroup >/dev/null; then same "sugroup csoport letezik"; else chg "sugroup csoport letrehozasa (ures, a su hasznalatahoz)"; apply && groupadd sugroup; fi
  if grep -qE '^auth[[:space:]]+required[[:space:]]+pam_wheel.so.*group=sugroup' /etc/pam.d/su; then same "/etc/pam.d/su: pam_wheel"
  else
    chg "/etc/pam.d/su: su csak a sugroup tagjainak (a root tovabbra is hasznalhatja)"
    apply && { bk /etc/pam.d/su; sed -i '/^auth[[:space:]]\+sufficient[[:space:]]\+pam_rootok.so/a auth       required   pam_wheel.so use_uid group=sugroup' /etc/pam.d/su; }
  fi
fi

# ---------------------------------------------------------------- PAM: jelszo, zarolas, lejarat (F-04, OS-25/26)
if want pam; then
  hdr "pam: jelszominoseg, fiokzarolas, jelszoelozmeny, lejarat"
  # A cracklib-runtime csak ajanlott fuggoseg: nelkule nincs szotar, es a pwquality MINDEN uj jelszot elutasit
  pkg_install libpam-pwquality cracklib-runtime
  dictcheck=1
  if apply && ! ls /var/cache/cracklib/cracklib_dict.pwd* >/dev/null 2>&1; then
    command -v update-cracklib >/dev/null && update-cracklib >> "$LOG" 2>&1
    ls /var/cache/cracklib/cracklib_dict.pwd* >/dev/null 2>&1 || { dictcheck=0; warn "nincs cracklib-szotar: a szotarellenorzes kikapcsolva, kulonben minden jelszovaltas hibat adna"; }
  fi
  put /etc/security/pwquality.conf.d/60-vivesec.conf 644 <<EOF
# ViVeSec AI Box hardening (CIS 5.3.3.2.x)
minlen = 14
difok = 2
minclass = 4
maxrepeat = 3
maxsequence = 3
dictcheck = $dictcheck
EOF
  # enforce_for_root szandekosan nincs: a root altal beallitott jelszavakat (a telepito es a deploy.py
  # gepi, kb. 117 bites jelszavai, chpasswd) nem utasitja el. A felhasznalok sajat jelszavara a szabaly el.
  setkv /etc/security/faillock.conf deny 5 " = "
  setkv /etc/security/faillock.conf unlock_time 900 " = "
  pamchg=0
  put /usr/share/pam-configs/vivesec-faillock 644 <<'EOF' && pamchg=1
Name: ViVeSec: fiokzarolas sikertelen belepesek utan (pam_faillock)
Default: yes
Priority: 0
Auth-Type: Primary
Auth:
	[default=die]	pam_faillock.so authfail
EOF
  put /usr/share/pam-configs/vivesec-faillock-notify 644 <<'EOF' && pamchg=1
Name: ViVeSec: sikertelen belepesek szamlalasa es nullazasa (pam_faillock)
Default: yes
Priority: 1024
Auth-Type: Primary
Auth:
	requisite	pam_faillock.so preauth
Account-Type: Primary
Account:
	required	pam_faillock.so
EOF
  put /usr/share/pam-configs/vivesec-pwhistory 644 <<'EOF' && pamchg=1
Name: ViVeSec: jelszoelozmeny (pam_pwhistory)
Default: yes
Priority: 1000
Password-Type: Primary
Password:
	requisite	pam_pwhistory.so remember=24 enforce_for_root try_first_pass use_authtok
EOF
  if grep -q nullok /usr/share/pam-configs/unix 2>/dev/null; then
    chg "pam_unix: nullok eltavolitasa (ures jelszo ne legyen elfogadva)"; pamchg=1
    apply && { bk /usr/share/pam-configs/unix; sed -i -E 's/[[:space:]]+nullok//g' /usr/share/pam-configs/unix; }
  else same "pam_unix: nincs nullok"; fi
  grep -q pam_faillock /etc/pam.d/common-auth 2>/dev/null && grep -q pam_pwhistory /etc/pam.d/common-password 2>/dev/null && ! grep -q nullok /etc/pam.d/common-auth || pamchg=1
  if [ "$pamchg" = 1 ]; then
    chg "PAM-profilok aktivalasa (pam-auth-update)"
    if apply; then
      for f in common-auth common-account common-password common-session common-session-noninteractive; do bk "/etc/pam.d/$f"; done
      for f in /var/lib/pam/*; do [ -f "$f" ] && bk "$f"; done
      pam_ok() { grep -q 'pam_unix.so' /etc/pam.d/common-auth && grep -q 'pam_deny.so' /etc/pam.d/common-auth && grep -q 'pam_faillock.so' /etc/pam.d/common-auth && grep -q 'pam_unix.so' /etc/pam.d/common-account && grep -q 'pam_pwhistory.so' /etc/pam.d/common-password && ! grep -q nullok /etc/pam.d/common-auth; }
      pam-auth-update --package --enable vivesec-faillock vivesec-faillock-notify vivesec-pwhistory >> "$LOG" 2>&1
      pam_ok || { note "a pam-auth-update helyi modositast latott, ujrageneralas --force kapcsoloval"; pam-auth-update --package --force --enable vivesec-faillock vivesec-faillock-notify vivesec-pwhistory >> "$LOG" 2>&1; }
      if pam_ok; then
        note "PAM rendben. A sudo-t egy MASIK munkamenetben teszteld, mielott ezt bezarod."
      else
        for f in common-auth common-account common-password common-session common-session-noninteractive; do [ -e "$BK/files/etc/pam.d/$f" ] && cp -a "$BK/files/etc/pam.d/$f" "/etc/pam.d/$f"; done
        for f in "$BK"/files/var/lib/pam/*; do [ -f "$f" ] && cp -a "$f" /var/lib/pam/; done
        warn "a generalt PAM-konfiguracio nem az elvart, a common-* fajlok visszaallitva. Lasd $LOG"
      fi
    fi
  else same "PAM-profilok aktivak"; fi
  setkv /etc/login.defs PASS_MAX_DAYS 365 "	"
  setkv /etc/login.defs PASS_WARN_AGE 7 "	"
  setkv /etc/login.defs ENCRYPT_METHOD YESCRYPT " "
  if useradd -D | grep -q '^INACTIVE=45$'; then same "useradd alapertelmezes: INACTIVE=45"; else chg "useradd alapertelmezes: INACTIVE=45"; apply && { bk /etc/default/useradd; useradd -D -f 45; }; fi
  for u in $(awk -F: '$3>=1000 && $3<60000 && $7 !~ /(nologin|false)$/ {print $1}' /etc/passwd); do
    cur=$(chage -l "$u" | awk -F: '/Maximum number/{gsub(/ /,"",$2); print $2}')
    if [ "$cur" = 365 ]; then same "$u: jelszolejarat 365 nap"; else chg "$u: jelszolejarat 365 nap, figyelmeztetes 7, inaktivitas 45 (eddig: $cur)"; apply && { echo "$u|$cur" >> "$BK/chage.list"; chage -M 365 -W 7 -I 45 "$u"; }; fi
  done
fi

# ---------------------------------------------------------------- munkamenet (F-18, OS-27)
if want session; then
  hdr "session: tetlensegi idokorlat es umask"
  put /etc/profile.d/60-vivesec.sh 644 <<'EOF'
# ViVeSec AI Box hardening (CIS 5.4.3.2, 5.4.3.3)
if [ -z "${TMOUT:-}" ]; then TMOUT=900; readonly TMOUT; export TMOUT; fi
umask 027
EOF
  setkv /etc/login.defs UMASK 027 "		"
fi

# ---------------------------------------------------------------- bannerek (F-17, OS-29)
if want banner; then
  hdr "banner: bejelentkezesi figyelmeztetes OS-verzio nelkul"
  B='Csak jogosult felhasznaloknak. A rendszer hasznalata naplozott es ellenorzott.'
  echo "$B" | put /etc/issue 644
  echo "$B" | put /etc/issue.net 644
fi

# ---------------------------------------------------------------- cron (F-19, OS-17)
if want cron; then
  hdr "cron: jogosultsagok"
  for f in /etc/crontab /etc/cron.d /etc/cron.hourly /etc/cron.daily /etc/cron.weekly /etc/cron.monthly; do
    [ -e "$f" ] || continue
    cur=$(stat -c %a "$f"); case "$cur" in 600|700) same "$f $cur" ;; *) chg "$f: og-rwx (eddig: $cur)"; apply && { echo "$cur|$f" >> "$BK/chmod.list"; chmod og-rwx "$f"; } ;; esac
  done
  echo root | put /etc/cron.allow 640
  echo root | put /etc/at.allow 640
fi

# ---------------------------------------------------------------- jogosultsagok (F-20, OS-45)
if want perms; then
  hdr "perms: mindenki altal irhato fajlok"
  n=0
  while IFS= read -r f; do
    n=$((n+1)); chg "o-w: $f"
    apply && { echo "$(stat -c %a "$f")|$f" >> "$BK/chmod.list"; chmod o-w "$f"; }
  done < <(find / -xdev -type f -perm -0002 -not -path '/var/lib/docker/*' -not -path '/tmp/*' -not -path '/var/tmp/*' 2>/dev/null)
  [ "$n" -eq 0 ] && same "nincs mindenki altal irhato fajl"
fi

# ---------------------------------------------------------------- journald (F-12, OS-38)
if want journald; then
  hdr "journald: tartos tarolas, meretkorlat, megorzes"
  if put /etc/systemd/journald.conf.d/60-vivesec.conf 644 <<'EOF'
[Journal]
Storage=persistent
Compress=yes
SystemMaxUse=4G
MaxRetentionSec=90day
EOF
  then apply && systemctl restart systemd-journald; fi
fi

# ---------------------------------------------------------------- frissitesek (F-14, F-25, OS-03/04)
if want updates; then
  hdr "updates: automatikus frissites korlatai, DGX Dashboard frissites tiltasa"
  put /etc/apt/apt.conf.d/52vivesec-unattended 644 <<'EOF'
// ViVeSec AI Box hardening: NVIDIA-, kernel- es Docker-csomag nem frissulhet automatikusan, ujrainditas nincs.
Unattended-Upgrade::Package-Blacklist { "nvidia-"; "libnvidia-"; "cuda-"; "linux-"; "docker"; "containerd"; "dgx-"; };
Unattended-Upgrade::Automatic-Reboot "false";
EOF
  D=/opt/nvidia/dgx-dashboard
  if [ -d "$D" ]; then
    if grep -q '"enabled": *false' "$D/settings.json" 2>/dev/null; then same "DGX Dashboard: frissites tiltva"
    elif [ -e "$D/settings.json" ]; then warn "$D/settings.json mar letezik mas tartalommal, kezzel ellenorizd"
    else
      if echo '{"update": {"enabled": false}}' | put "$D/settings.json" 644; then apply && systemctl restart dgx-dashboard.service >> "$LOG" 2>&1; fi
    fi
  fi
  if [ -n "$NTP" ]; then
    if printf '[Time]\nNTP=%s\nFallbackNTP=\n' "$NTP" | put /etc/systemd/timesyncd.conf.d/60-vivesec.conf 644; then apply && systemctl restart systemd-timesyncd; fi
  else note "NTP-szerver valtozatlan (ntp.ubuntu.com). Jovahagyott szerver megadasa: --ntp <szerver>"; fi
fi

# ---------------------------------------------------------------- auditd (F-03, OS-40/41)
if want audit; then
  hdr "audit: auditd telepitese, szabalyok (arm64), audit=1 kernelparameter"
  if pkg_install auditd audispd-plugins; then
    A=/etc/audit/auditd.conf
    if [ ! -f "$A" ]; then note "az auditd.conf a telepites utan lesz beallitva"; else
      setkv "$A" max_log_file 50 " = "
      setkv "$A" max_log_file_action keep_logs " = "
      setkv "$A" space_left_action email " = "
      setkv "$A" admin_space_left_action suspend " = "
    fi
    {
      cat <<'EOF'
## ViVeSec AI Box hardening - CIS Ubuntu 24.04 6.2.3.x, arm64-re igazitva.
## Az arm64-en nincs open, creat, chmod, chown, lchown, unlink, rename rendszerhivas, csak az *at valtozatok.
-c
-w /etc/passwd -p wa -k identity
-w /etc/shadow -p wa -k identity
-w /etc/group -p wa -k identity
-w /etc/gshadow -p wa -k identity
-w /etc/security/opasswd -p wa -k identity
-w /etc/nsswitch.conf -p wa -k identity
-w /etc/pam.conf -p wa -k identity
-w /etc/pam.d/ -p wa -k identity
-w /etc/sudoers -p wa -k scope
-w /etc/sudoers.d/ -p wa -k scope
-w /var/log/sudo.log -p wa -k sudo_log_file
-a always,exit -F arch=b64 -C euid!=uid -F auid!=unset -S execve -k user_emulation
-a always,exit -F arch=b64 -S adjtimex,settimeofday,clock_settime -k time-change
-w /etc/localtime -p wa -k time-change
-a always,exit -F arch=b64 -S sethostname,setdomainname -k system-locale
-w /etc/issue -p wa -k system-locale
-w /etc/issue.net -p wa -k system-locale
-w /etc/hosts -p wa -k system-locale
-w /etc/hostname -p wa -k system-locale
-w /etc/netplan/ -p wa -k system-locale
-w /etc/NetworkManager/ -p wa -k system-locale
-a always,exit -F arch=b64 -S fchmod,fchmodat,fchown,fchownat,setxattr,lsetxattr,fsetxattr,removexattr,lremovexattr,fremovexattr -F auid>=1000 -F auid!=unset -k perm_mod
-a always,exit -F arch=b64 -S openat,truncate,ftruncate -F exit=-EACCES -F auid>=1000 -F auid!=unset -k access
-a always,exit -F arch=b64 -S openat,truncate,ftruncate -F exit=-EPERM -F auid>=1000 -F auid!=unset -k access
-a always,exit -F arch=b64 -S mount -F auid>=1000 -F auid!=unset -k mounts
-a always,exit -F arch=b64 -S unlinkat,renameat,renameat2 -F auid>=1000 -F auid!=unset -k delete
-w /var/log/lastlog -p wa -k logins
-w /var/run/faillock -p wa -k logins
-w /var/run/utmp -p wa -k session
-w /var/log/wtmp -p wa -k session
-w /var/log/btmp -p wa -k session
-w /etc/apparmor/ -p wa -k MAC-policy
-w /etc/apparmor.d/ -p wa -k MAC-policy
-a always,exit -F arch=b64 -S init_module,finit_module,delete_module -F auid>=1000 -F auid!=unset -k kernel_modules
-a always,exit -F path=/usr/bin/kmod -F perm=x -F auid>=1000 -F auid!=unset -k kernel_modules
-a always,exit -F path=/usr/bin/chcon -F perm=x -F auid>=1000 -F auid!=unset -k perm_chng
-a always,exit -F path=/usr/bin/setfacl -F perm=x -F auid>=1000 -F auid!=unset -k perm_chng
-a always,exit -F path=/usr/bin/chacl -F perm=x -F auid>=1000 -F auid!=unset -k perm_chng
-a always,exit -F path=/usr/sbin/usermod -F perm=x -F auid>=1000 -F auid!=unset -k usermod
## ViVeSec-specifikus figyeles
-w /etc/ssh/sshd_config -p wa -k sshd
-w /etc/ssh/sshd_config.d/ -p wa -k sshd
-w /etc/apt/sources.list.d/ -p wa -k pkgsrc
-w /etc/nftables.conf -p wa -k firewall
-w /etc/systemd/system/ -p wa -k systemd-units
-w /etc/audit/ -p wa -k auditconfig
EOF
      echo "## Privilegizalt (SUID, SGID) programok hasznalata (CIS 6.2.3.6)"
      find / -xdev -type f -perm /6000 -not -path '/var/lib/docker/*' -not -path '/var/lib/containerd/*' 2>/dev/null | sort | while IFS= read -r p; do
        case "$p" in *" "*) continue ;; esac
        echo "-a always,exit -F path=$p -F perm=x -F auid>=1000 -F auid!=unset -k privileged"
      done
      if opt audit-immutable; then echo "## --enable audit-immutable: a szabalyok csak ujrainditassal modosithatok"; echo "-e 2"; fi
    } > /tmp/vvs-audit.$$
    if put /etc/audit/rules.d/60-vivesec.rules 640 < /tmp/vvs-audit.$$; then
      if apply; then
        touch "$BK/touched-audit"
        systemctl enable --now auditd >> "$LOG" 2>&1
        augenrules --load >> "$LOG" 2>&1
        cnt=$(auditctl -l 2>/dev/null | grep -c '^-[aw] '); exp=$(grep -cE '^-[aw] ' /etc/audit/rules.d/60-vivesec.rules)
        if [ "$cnt" -ge "$exp" ]; then note "audit-szabalyok betoltve: $cnt"; else warn "csak $cnt szabaly toltodott be a $exp-bol. Lasd: augenrules --load, $LOG"; fi
      fi
    fi
    rm -f /tmp/vvs-audit.$$
    opt audit-immutable || note "a szabalyok nem immutable modban vannak (teszteles utan: --enable audit-immutable)"
    if put /etc/default/grub.d/99-vivesec-audit.cfg 644 <<'EOF'
# ViVeSec AI Box hardening (CIS 6.2.1.3, 6.2.1.4)
GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX audit=1 audit_backlog_limit=8192"
EOF
    then
      if apply; then
        touch "$BK/touched-grub"
        if update-grub >> "$LOG" 2>&1; then note "GRUB ujrageneralva. Az audit=1 az ujrainditas utan el."; else rm -f /etc/default/grub.d/99-vivesec-audit.cfg; update-grub >> "$LOG" 2>&1; warn "update-grub hibat jelzett, az audit=1 visszavonva"; fi
      fi
    fi
  fi
fi

# ---------------------------------------------------------------- nyilvantartas (OS-05, OS-45)
if want inventory; then
  hdr "inventory: csomag-, firmware- es SUID-nyilvantartas"
  I=/var/lib/vivesec/inventory/$(date +%F)
  chg "nyilvantartas mentese: $I"
  if apply; then
    mkdir -p "$I"; chmod 750 /var/lib/vivesec
    dpkg-query -W -f='${Package} ${Version} ${db:Status-Abbrev}\n' > "$I/packages.txt"
    uname -r > "$I/kernel.txt"; cat /etc/dgx-release > "$I/dgx-release.txt" 2>/dev/null
    fwupdmgr get-devices --no-unreported-check > "$I/firmware.txt" 2>/dev/null
    find / -xdev -type f -perm /6000 -not -path '/var/lib/docker/*' 2>/dev/null | sort > "$I/suid-sgid.txt"
    cp "$I/suid-sgid.txt" /var/lib/vivesec/suid-lista.txt
    ss -tulpnH > "$I/ports.txt" 2>/dev/null
  fi
fi

# ================================================================ KAPCSOLOS MODULOK
if want firewall; then
  hdr "firewall: a termek tuzfalanak ellenorzese ($PROFILE profil)"
  note "elvart bejovo portok: 22/tcp $(echo "$PORTS" | awk '{printf "%s ", $1}')- minden mas DROP, a kimenet nincs korlatozva"
  if [ "$HAS_PRODUCT_FW" = 1 ]; then
    note "a tuzfalat a termek kezeli (nft $PRODUCT_FW_TABLE). A szkript nem modositja, es az UFW-t sem kapcsolja be."
    ufw status 2>/dev/null | grep -q 'Status: active' && warn "a termek tuzfala mellett az UFW is aktiv: ket tuzfal, az UFW eldobhatja a termek forgalmat. Javaslat: sudo ufw disable"
    if nft list chain inet "$PRODUCT_FW_TABLE" input 2>/dev/null | grep -q 'policy drop'; then same "bejovo alapszabaly: DROP"
    else warn "a termek tuzfalanak bejovo alapszabalya nem DROP"; fi
    while read -r pp src; do
      [ -n "$pp" ] || continue; port=${pp%/*}; proto=${pp#*/}
      if [ "$pp" = icmp ]; then
        if nft list ruleset 2>/dev/null | grep -qE 'protocol icmp accept|icmp type .* accept'; then same "termek-tuzfal engedi: ICMP"; else warn "a termek tuzfala nem engedi az ICMP-t (a termek telepitojeben kell javitani)"; fi
        continue
      fi
      if nft list ruleset 2>/dev/null | grep -E "$proto dport (\{[^}]*\b)?$port\b" | grep -qE 'accept( comment "[^"]*")?$'; then same "termek-tuzfal engedi: $pp"
      else warn "a termek tuzfala nem engedi: $pp (a termek beallitasaban kell javitani, a szkript nem nyul a termek tuzfalahoz)"; fi
    done <<< "$PORTS"
    if nft list ruleset 2>/dev/null | grep -E "tcp dport (\{[^}]*\b)?22\b" | grep -qE 'accept( comment "[^"]*")?$'; then same "termek-tuzfal engedi: 22/tcp (SSH)"
    else warn "a termek tuzfala nem engedi az SSH-t (22/tcp)"; fi
  else
    warn "a termek tuzfala nem fut. Ez a szkript nem kapcsol be masik tuzfalat: a tuzfalat a termek telepitoje allitja be (MATRIX_FIREWALL=on). Futtasd a hardeninget a termek telepitese utan."
  fi
fi

if opt auto-updates; then
  hdr "auto-updates (kapcsolos): automatikus biztonsagi frissites, NVIDIA-kizarasokkal, ujrainditas nelkul"
  pkg_install unattended-upgrades
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' | put /etc/apt/apt.conf.d/20auto-upgrades 644
  [ -f /etc/apt/apt.conf.d/52vivesec-unattended ] || warn "a kizarasi lista hianyzik, futtasd az updates modult is"
  if [ "$(systemctl is-enabled unattended-upgrades 2>/dev/null)" = enabled ]; then same "unattended-upgrades bekapcsolva"; else chg "unattended-upgrades bekapcsolasa"; apply && systemctl enable --now unattended-upgrades >> "$LOG" 2>&1; fi
fi

if opt headless; then
  hdr "headless (kapcsolos): szoveges mod alapertelmezesnek"
  cur=$(systemctl get-default)
  if [ "$cur" = multi-user.target ]; then same "alapertelmezett target: multi-user"; else chg "alapertelmezett target: multi-user (eddig: $cur)"; apply && { echo "$cur" > "$BK/default-target"; systemctl set-default multi-user.target >> "$LOG" 2>&1; }; fi
fi

if opt mounts; then
  hdr "mounts (kapcsolos): /dev/shm es /tmp csatolasi opciok"
  if findmnt -no OPTIONS /dev/shm | grep -q noexec; then same "/dev/shm noexec"
  else
    chg "/dev/shm: nosuid,nodev,noexec (fstab es remount)"
    apply && { bk /etc/fstab; grep -qE '^[^#]*[[:space:]]/dev/shm[[:space:]]' /etc/fstab || echo 'tmpfs /dev/shm tmpfs defaults,rw,nosuid,nodev,noexec,relatime 0 0' >> /etc/fstab; mount -o remount /dev/shm || warn "/dev/shm remount nem sikerult"; }
  fi
  if findmnt -no OPTIONS /tmp 2>/dev/null | grep -q noexec; then same "/tmp noexec"
  else
    if put /etc/systemd/system/tmp.mount 644 <<'EOF'
# ViVeSec AI Box hardening (CIS 1.1.2.1.x). A meret korlatozott, mert a memoria kozos a GPU-val.
[Unit]
Description=Temporary Directory /tmp
ConditionPathIsSymbolicLink=!/tmp
DefaultDependencies=no
Conflicts=umount.target
Before=local-fs.target umount.target
After=swap.target

[Mount]
What=tmpfs
Where=/tmp
Type=tmpfs
Options=mode=1777,strictatime,nosuid,nodev,noexec,size=8G

[Install]
WantedBy=local-fs.target
EOF
    then apply && { systemctl daemon-reload; systemctl enable tmp.mount >> "$LOG" 2>&1; echo "tmp.mount|disabled|inactive" >> "$BK/services.list"; note "a /tmp tmpfs az ujrainditas utan el"; }; fi
  fi
fi

if opt grub-password; then
  hdr "grub-password (kapcsolos): GRUB-jelszo, jelszo nelkuli normal inditassal"
  if grep -q '^set superusers' /boot/grub/grub.cfg 2>/dev/null; then same "GRUB-jelszo be van allitva"
  elif ! grep -q '^CLASS="--class gnu-linux --class gnu --class os"' /etc/grub.d/10_linux; then warn "a /etc/grub.d/10_linux CLASS sora nem a vart, kihagyva (kezi beallitas kell)"
  elif ! apply; then chg "GRUB-jelszo beallitasa (interaktivan keri a jelszot)"
  elif [ ! -t 0 ]; then warn "nincs terminal a jelszo bekeresehez, kihagyva"
  else
    echo "   Add meg a GRUB-jelszot (dobozonkent egyedi, a jelszokezeloben tarolando):"
    H=$(grub-mkpasswd-pbkdf2 | tee /dev/tty | awk '/grub.pbkdf2/{print $NF}')
    if [ -n "$H" ]; then
      chg "GRUB-jelszo (felhasznalo: grubadmin)"
      bk /etc/grub.d/10_linux
      printf '%s\n' '#!/bin/sh' 'cat <<EOT' 'set superusers="grubadmin"' "password_pbkdf2 grubadmin $H" 'EOT' | put /etc/grub.d/01_password 700
      sed -i 's/^CLASS="--class gnu-linux --class gnu --class os"/CLASS="--class gnu-linux --class gnu --class os --unrestricted"/' /etc/grub.d/10_linux
      touch "$BK/touched-grub"
      update-grub >> "$LOG" 2>&1 && chmod 400 /boot/grub/grub.cfg || warn "update-grub hibat jelzett. Futtasd: --rollback $BK"
      grep -q -- '--unrestricted' /boot/grub/grub.cfg || warn "a menupontok nem unrestricted modban vannak: a gep jelszot kerhet indulaskor. Futtasd: --rollback $BK"
    else warn "nem keszult hash, kihagyva"; fi
  fi
fi

# ================================================================ ZARAS
if [ "$HAS_PRODUCT_FW" = 1 ] && ufw status 2>/dev/null | grep -q 'Status: active'; then
  hdr "Host tuzfal"
  warn "a termek nftables-tuzfala MELLETT az UFW is aktiv. Ket tuzfal: az UFW eldobhatja az SSDP (1900/udp) es mDNS forgalmat, a ViVeSec Box nem talalja meg az AI Boxot. Javaslat: sudo ufw disable"
fi
[ "$(systemctl is-enabled unattended-upgrades 2>/dev/null)" = enabled ] || opt auto-updates || note "az unattended-upgrades nincs bekapcsolva, nincs automatikus biztonsagi frissites (kapcsolo: --enable auto-updates)"

hdr "Osszegzes"
if apply; then
  state_snapshot > "$BK/post.state"
  if diff "$BK/pre.state" "$BK/post.state" > "$BK/state.diff"; then say "   ${c_g}A platform es a termek allapota valtozatlan${c_0} (GPU, vivetech-szolgaltatasok, tuzfal, portok)."
  else say "   ${c_r}[FIGYELEM] valtozott a platform vagy a termek allapota:${c_0}"; sed 's/^/      /' "$BK/state.diff" | tee -a "$LOG"; N_WARN=$((N_WARN+1)); fi
  say "   Beallitva: $N_CHANGE   Mar rendben volt: $N_SAME   Figyelmeztetes: $N_WARN"
  say "   Mentes: $BK"
  say "   Ugyanez mas gepen kerdes nelkul: $CMDLINE --apply"
  say "   Visszaallitas: sudo bash $0 --rollback $BK"
  say "   Ellenorzes:    sudo bash $0 --verify"
  say "   Az audit=1 kernelparameter es a modul-tiltasok a kovetkezo bekapcsolaskor elnek (gyari telepitesnel: az ugyfelnel)."
else
  say "   Valtozna: $N_CHANGE   Mar rendben van: $N_SAME   Figyelmeztetes: $N_WARN"
  say "   Ez dry-run volt. Alkalmazas: futtasd ujra es valaszd az apply modot, vagy kerdes nelkul:"
  say "     $CMDLINE --apply"
fi
[ "$N_WARN" -eq 0 ]
