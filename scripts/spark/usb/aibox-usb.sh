#!/bin/bash
# The ViVeSec AI Box (Office AI, Matrix AI) on a DGX Spark from a USB stick (E07), or from a
# copy of the stick the deploy tool (deploy.py) uploaded. pack_usb.py puts the stick together.
#
# The stick (exFAT or ext4) holds this script, usb_report.py, usb_models.py, aibox.conf (the box's
# matrix.conf), one aibox-kit-<version>.tgz (a release kit, pack_release.py), the OS hardening
# (vivesec-hardening.sh),
# the data sheet (vivesec-adatlap.py, adatlap-sablon.docx, adatlap.conf) and, optionally:
#   models/           the models that kit pins; what it lacks, install downloads onto the stick first
#                     (MATRIX_MODEL_SOURCE, registry by default; usb_models.py, which also fills it on
#                     a PC), so the next box copies them from the stick. Each file is checked against the pins
#   offline/          the release's signed metadata and images (and .deb packages): an
#                     installation without internet; without it the images come from the channel
#   sudo bash /media/<user>/<stick>/aibox-usb.sh install     everything: tools, models, installation, admin,
#                                                            hardening, new OS password, data sheet, power-off
#        [--yes]                  overwrite an installed version without asking
#        [--keep-os-password]     leave the OS user's password (else: a new one, in the report)
#        [--timezone Area/City]   MATRIX_TIMEZONE of the box (else asked on a new matrix.conf; empty: the host's)
#        [--report-dir DIR]       where the log and the report go (else /var/log/vivesec-matrix-usb/install-<time>)
#        [--no-hardening]         skip the OS hardening (vivesec-hardening.sh, run after a successful install)
#        [--no-poweroff]          stay on at the end (else: power off once everything is on the stick)
#   sudo bash .../aibox-usb.sh models                        only the models (stick or download; then: Updates tab)
#   sudo bash .../aibox-usb.sh own-ollama                    switch an installed box to its own Ollama
#   sudo bash .../aibox-usb.sh admin                         local administrator (web page) of the Matrix AI and
#                                                            the other instances (Office AI), temporary password
#   sudo bash .../aibox-usb.sh os-password                   a new password for the user who ran sudo (after an
#                                                            installation that kept it), in <MAC>/RESULT.txt and
#                                                            passwords.txt on the stick, set once it is there
#   sudo bash .../aibox-usb.sh ids                           ViVeSecBox users the box knows, and refused ones
#   sudo bash .../aibox-usb.sh admin-vvs <VVS-User>          that ViVeSecBox user administers the box
#   sudo bash .../aibox-usb.sh map <VVS-User> <user>         let a ViVeSecBox user in as an existing <user>
#   sudo bash .../aibox-usb.sh status
# A ViVeSecBox user's first visit creates its own analyst in the default rooms
# (MATRIX_TUNNEL_AUTOCREATE, MATRIX_TUNNEL_DEFAULT_DRIVES). The owner of the
# ViVeSecBox becomes the administrator on its own visit (MATRIX_TUNNEL_OWNER_ADMIN);
# admin-vvs is only needed when that is off or for a further administrator.
# Later versions come through the administration page (Updates tab).
# What install leaves on the stick, so the sticks of several installers can be merged:
#   <MAC>/            the last 4 hex digits of the box's MAC address (5BD3): RESULT.txt, result.json,
#                     install.log, installer.log, hardening*.txt/log/diff, the data sheet (.docx);
#                     a rerun on the same box overwrites them
#   passwords.txt     the OS user's new password, ai_passwords.txt the AI administrator's: one
#                     tab-separated line per box, the MAC address first (usb_report.py passwords)
# After a successful installation it hardens the OS; only when that went well too is the OS
# password changed (once the report holding it is on the stick), and the Spark powers off once
# everything is on the stick: the installer only packs the box and collects the stick.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONF=/etc/vivesec-matrix/matrix.conf
KIT_DIR=/opt/vivesec-matrix-kit
OLLAMA_DIR=/var/lib/vivesec-matrix-ollama
INCOMING=/var/lib/vivesec-matrix-ollama.incoming
VLLM_DIR=/var/lib/vivesec-matrix-models
VLLM_INCOMING=/var/lib/vivesec-matrix-models.incoming
OFFLINE_DIR="$HERE/offline"
ADMIN_FILE=/root/matrix-admin-password.txt
MANAGE=(docker exec vivesec-auth python /app/auth_service/manage.py)
LOG=
STEP=
WORK=
STICK_DIR=

die() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run with sudo"

step() {
  STEP=$1
  echo "== [$(date +%H:%M:%S)] $1"
}

offline() { [ -f "$OFFLINE_DIR/release.json" ]; }

stick_dir() {
  # The box's folder right under the stick's root: the last 4 hex digits of its MAC address (5BD3),
  # no further levels, so the folders of several sticks can be merged.
  [ -n "$STICK_DIR" ] && return 0
  local mac= name=
  read -r mac name < <(python3 "$HERE/usb_report.py" mac 2>/dev/null) || true
  STICK_DIR="$HERE/${name:-nomac-$(hostname)}"
  echo "MAC ${mac:--}: the stick folder of this box is ${STICK_DIR##*/}/"
}

log_to() {
  mkdir -p /var/log/vivesec-matrix-usb
  LOG="/var/log/vivesec-matrix-usb/$1-$(date +%Y%m%d-%H%M%S).log"
  exec > >(tee -a "$LOG") 2>&1
  echo "log: $LOG"
}

copy_log() {
  # The stick may be read-only or gone; the log stays on the Spark anyway.
  [ -n "$LOG" ] && stick_dir >/dev/null && mkdir -p "$STICK_DIR" 2>/dev/null && cp "$LOG" "$STICK_DIR/" 2>/dev/null || true
}

ensure_tools() {
  # DGX OS brings docker and python3; the installer needs nginx (binary only) and nft too.
  local packages=() debs=()
  [ -x /usr/sbin/nginx ] || packages+=(nginx-core)
  command -v nft >/dev/null 2>&1 || [ -x /usr/sbin/nft ] || packages+=(nftables)
  [ ${#packages[@]} -eq 0 ] && return
  echo "== ${packages[*]}"
  # The packaged nginx service would take port 80, which belongs to the paired instance
  # (or, on a box that still carries it, the Dokumentum AI): the tunnel front runs its own instance.
  systemctl mask nginx.service
  if offline; then
    debs=("$OFFLINE_DIR"/debs/*.deb)
    [ -f "${debs[0]}" ] || die "${packages[*]} missing and no internet: the stick brings no offline/debs/ (pack_usb.py --debs)"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-download "${debs[@]}"
    return
  fi
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${packages[@]}"
}

blob_size() { stat -c %s "$1" 2>/dev/null || echo -1; }

stage_store() {
  # Namespace decides the store; the signed installer rechecks every blob before serving it.
  local namespace=$1 installed=$2 incoming=$3 src="$HERE/models" rows name size need=0 free done_=0
  [ -d "$src/manifests/$namespace" ] || return 0
  [ ! -L "$src/manifests/$namespace" ] || die "model namespace is a symlink"
  rows=$(python3 - "$src/manifests/$namespace" <<'PY'
import json, re, sys
from pathlib import Path
blobs = {}
for path in Path(sys.argv[1]).rglob('*'):
    if path.is_symlink():
        raise SystemExit('a model manifest is a symlink')
    if not path.is_file():
        continue
    obj = json.loads(path.read_bytes())
    for entry in [obj['config']] + obj['layers']:
        digest, size = entry['digest'], entry['size']
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or type(size) is not int or size < 0:
            raise SystemExit('invalid model blob')
        if digest in blobs and blobs[digest] != size:
            raise SystemExit('conflicting model blob sizes')
        blobs[digest] = size
for digest, size in sorted(blobs.items()):
    print(digest.replace(':', '-'), size)
PY
  ) || die "invalid $namespace manifests on the stick"
  echo "== models: $src ($namespace) -> $incoming"
  mkdir -p "$incoming/blobs" "$incoming/manifests"
  chmod 700 "$incoming"
  rm -rf "$incoming/manifests/$namespace"
  cp -rP "$src/manifests/$namespace" "$incoming/manifests/$namespace"
  while read -r name size; do
    [ -n "$name" ] || continue
    [ -f "$src/blobs/$name" ] && [ ! -L "$src/blobs/$name" ] || die "missing model blob $name"
    [ "$(blob_size "$installed/blobs/$name")" = "$size" ] || [ "$(blob_size "$incoming/blobs/$name")" = "$size" ] \
      || need=$((need + size))
  done <<< "$rows"
  free=$(df --output=avail -B1 "$incoming" | tail -1)
  [ "$((need + 1073741824))" -lt "$free" ] || die "$incoming has $((free >> 30)) GB free, the models need $((need >> 30)) GB"
  while read -r name size; do
    [ -n "$name" ] || continue
    if [ "$(blob_size "$installed/blobs/$name")" = "$size" ] || [ "$(blob_size "$incoming/blobs/$name")" = "$size" ]; then
      continue
    fi
    echo "   $name ($((size >> 20)) MB)"
    cp "$src/blobs/$name" "$incoming/blobs/.$name.part"
    mv "$incoming/blobs/.$name.part" "$incoming/blobs/$name"
    done_=$((done_ + size))
  done <<< "$rows"
  echo "== models copied ($((done_ >> 20)) MB); the installer checks them against the kit"
}

stage_models() {
  [ -d "$HERE/models/manifests" ] && [ -d "$HERE/models/blobs" ] || return 1
  local folder namespace
  for folder in "$HERE"/models/manifests/*; do
    [ -d "$folder" ] || continue
    namespace=${folder##*/}
    if [ "$namespace" = huggingface.co ]; then
      stage_store "$namespace" "$VLLM_DIR" "$VLLM_INCOMING"
    else
      stage_store "$namespace" "$OLLAMA_DIR" "$INCOMING"
    fi
  done
  sync
}

models_present() {
  [ -d "$HERE/models/manifests" ] || [ -d "$INCOMING/manifests" ] \
    || [ -d "$OLLAMA_DIR/manifests/registry.ollama.ai" ] || [ -d "$VLLM_INCOMING/manifests" ] \
    || [ -d "$VLLM_DIR/manifests/huggingface.co" ]
}

conf_value() {
  sed -n "s/^$1=//p" "$CONF" | tail -1
}

unpack_kit() {
  # What runs before the signed check: the update client and the installer, in a scratch folder.
  WORK=$(mktemp -d /var/tmp/matrix-bootstrap.XXXXXX)
  tar -xzf "$1" -C "$WORK" KIT.json src/matrix_updater src/scripts/spark wheels
}

fetch_models() {
  # The models the stick lacks, from MATRIX_MODEL_SOURCE into $INCOMING (resumable: run again
  # after a broken connection). The pins come from the stick's kit; the installer checks every
  # file against the signed kit again before either model server sees it.
  echo "== models: download what the box lacks (MATRIX_MODEL_SOURCE=$(conf_value MATRIX_MODEL_SOURCE))"
  python3 -B "$WORK/src/scripts/spark/spark_install.py" models
}

stick_models() {
  # The models the stick lacks, downloaded onto the stick first (usb_models.py: each blob checked by
  # its sha256, the manifest last, an interrupted download continues), so the next box with this
  # stick copies them instead of downloading them again. STICK_MODELS=incomplete when the stick
  # cannot take them (read-only, full, FAT32): the box then downloads the rest itself (fetch_models).
  STICK_MODELS=complete
  local source
  source=$(conf_value MATRIX_MODEL_SOURCE)
  source=${source:-registry}
  python3 -B "$HERE/usb_models.py" --kit "$1" --out "$HERE/models" --check && return 0
  if [ "$source" = off ]; then
    STICK_MODELS=incomplete
    return 0
  fi
  echo "== models: downloading what the stick lacks onto the stick ($HERE/models)"
  if python3 -B "$HERE/usb_models.py" --kit "$1" --out "$HERE/models" --source "$source"; then
    MODELS=stick-download
  else
    STICK_MODELS=incomplete
    echo "WARNING: the models could not be put on the stick: this box downloads the rest itself"
  fi
}

models_step() {
  # $1: the stick's kit. The stick's models onto the disk, what is still missing downloaded there.
  local own=0
  [ "$(conf_value MATRIX_OLLAMA)" = own ] && own=1
  STICK_MODELS=incomplete
  [ "$own" = 1 ] && [ -f "$HERE/usb_models.py" ] && stick_models "$1"
  if stage_models; then
    [ "$MODELS" = stick-download ] || MODELS=stick
  fi
  if [ "$own" = 1 ] && [ "$STICK_MODELS" = incomplete ]; then
    # Before anything changes on the box: a download that fails stops here, and continues next time.
    fetch_models
    MODELS=download
  elif [ "$own" = 0 ] && [ "$MODELS" = none ]; then
    fetch_models
  fi
}

set_conf() {
  if grep -q "^$1=" "$CONF"; then
    sed -i "s|^$1=.*|$1=$2|" "$CONF"
  else
    printf '%s=%s\n' "$1" "$2" >> "$CONF"
  fi
}

own_ollama() {
  [ -f "$CONF" ] || die "$CONF missing: install first"
  # A rollback reinstalls the previous version with this file: switch only with the models
  # at hand (or downloadable), so the release that brings them can start the own Ollama.
  models_present || [ "$(conf_value MATRIX_MODEL_SOURCE)" != off ] \
    || die "no models on the stick (models/) nor on the box, and MATRIX_MODEL_SOURCE=off"
  cp -p "$CONF" "$CONF.bak-$(date +%Y%m%d-%H%M%S)"
  set_conf MATRIX_OLLAMA own
  set_conf MATRIX_OLLAMA_URL http://127.0.0.1:11435
  echo "== $CONF: MATRIX_OLLAMA=own on 127.0.0.1:11435 (previous file kept as $CONF.bak-*)"
  echo "Next: sudo bash $0 install (or: $0 models, then approve the release on the Updates tab)"
}

kit_label() {
  python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("label", "?"))' "$1" 2>/dev/null || echo "?"
}

confirm_overwrite() {
  # An installed version is replaced only on purpose: without a data copy or a way back (the
  # Updates tab has both), and an older version may not read the data the newer one wrote.
  [ -f "$KIT_DIR/KIT.json" ] || return 0
  PREVIOUS=$(kit_label "$KIT_DIR/KIT.json")
  local new message answer
  new=$(kit_label "$WORK/KIT.json")
  message="AI Box $PREVIOUS is installed on this box; the stick brings $new"
  if [ "$PREVIOUS" != "$new" ] && [ "$(printf '%s\n%s\n' "$PREVIOUS" "$new" | sort -V | tail -1)" = "$PREVIOUS" ]; then
    message="$message, AN OLDER VERSION (it may not read the data the newer one wrote)"
  fi
  if [ "$YES" = 1 ]; then
    echo "== $message: overwritten (--yes)"
    return 0
  fi
  [ -t 0 ] || die "$message. Overwrite with: install --yes"
  read -r -p "$message. Overwrite it? Type yes or igen: " answer
  case "$answer" in
    yes|igen) echo "== overwrite confirmed" ;;
    *) die "not overwritten" ;;
  esac
}

zone_known() {
  [ -f "/usr/share/zoneinfo/$1" ] && [[ "$1" =~ ^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}$ ]]
}

choose_timezone() {
  # MATRIX_TIMEZONE: the zone the box's schedules, dates and document stamps run in. A box
  # abroad must not stay on the factory's UTC, and no zone is guessed: --timezone names it, else
  # a person is asked once (an empty answer keeps the host's zone, UTC with a warning from the
  # verify phase). The installer sets the host to it (timedatectl) and the containers' TZ.
  local zone=$TIMEZONE answer
  if [ -z "$zone" ]; then
    zone=$(conf_value MATRIX_TIMEZONE)
    [ -z "$zone" ] || { echo "MATRIX_TIMEZONE=$zone (matrix.conf)"; return 0; }
    if [ "$NEW_CONF" != 1 ] || [ ! -t 0 ]; then
      echo "MATRIX_TIMEZONE is not set: the host's zone ($(timedatectl show -p Timezone --value 2>/dev/null || echo '?')) stays; set it with install --timezone <Area/City>"
      return 0
    fi
    while :; do
      read -r -p "Time zone of this box, e.g. Europe/Berlin (Enter: keep the host's, now $(timedatectl show -p Timezone --value 2>/dev/null || echo '?')): " answer
      [ -n "$answer" ] || { echo "MATRIX_TIMEZONE left empty"; return 0; }
      if zone_known "$answer"; then zone=$answer; break; fi
      echo "'$answer' is not an IANA time zone name (timedatectl list-timezones)"
    done
  fi
  zone_known "$zone" || die "--timezone $zone is not an IANA time zone name (timedatectl list-timezones)"
  set_conf MATRIX_TIMEZONE "$zone"
  echo "MATRIX_TIMEZONE=$zone written to $CONF"
}

to_stick() {
  # The files into the stick's folder $1, each compared after the copy. No cp -p: a FAT or exFAT
  # stick takes no owner or mode, and cp -p then fails although the file is written.
  local target=$1 file
  shift
  mkdir -p "$target" 2>/dev/null || return 1
  for file in "$@"; do
    cp --preserve=timestamps "$file" "$target/" 2>/dev/null && cmp -s "$file" "$target/${file##*/}" || return 1
  done
  sync
}

stick_copy() {
  # The report into the box's folder on the stick, flat, each file checked: the new OS password must
  # be there before it is set. The logs, the hardening's files and the data sheet go with it.
  stick_dir >/dev/null
  to_stick "$STICK_DIR" "$REPORT_DIR"/RESULT.txt "$REPORT_DIR"/result.json || return 1
  local file extra=()
  for file in "$LOG" "$REPORT_DIR"/installer.log "${DATASHEET:-}"; do
    [ -n "$file" ] && [ -f "$file" ] && extra+=("$file")
  done
  [ ${#extra[@]} -eq 0 ] || to_stick "$STICK_DIR" "${extra[@]}" || return 1
  for file in "$REPORT_DIR"/hardening/*; do
    [ -f "$file" ] || continue
    case "${file##*/}" in
      hardening.log) cp "$file" "$STICK_DIR/hardening.log" ;;
      *) cp "$file" "$STICK_DIR/hardening-${file##*/}" ;;
    esac 2>/dev/null || return 1
  done
  sync
}

stick_passwords() {
  # The passwords of the final report into passwords.txt / ai_passwords.txt at the stick's root.
  python3 "$HERE/usb_report.py" passwords --result "$1" --stick "$HERE"
}

write_report() {
  # --name=value: a value may begin with "-" (the note "--keep-os-password").
  REPORT_OS_PASSWORD="${OS_PASSWORD:-}" python3 "$HERE/usb_report.py" write --dir="$REPORT_DIR" --result="$1" \
    --step="$STEP" --started="$STARTED" --kit="$KIT_LABEL" --previous="$PREVIOUS" \
    --mode="$(offline && echo offline || echo online)" --models="$MODELS" --log="$LOG" \
    --admin-file="$( [ "$ADMIN_CREATED" = 1 ] && echo "$ADMIN_FILE" )" --os-user="$OS_USER" \
    --os-password-state="$OS_STATE" --os-note="$OS_NOTE" --hardening="${HARDEN_STATE:-}"
}

rotate_os_password() {
  # The login user's factory password goes; the new one is in the report on the stick first.
  # Returns 1 when it should have changed and did not.
  OS_USER=${SUDO_USER:-}
  if [ "$KEEP_OS_PASSWORD" = 1 ]; then
    OS_NOTE="--keep-os-password"
    return 0
  fi
  if [ -z "$OS_USER" ] || [ "$OS_USER" = root ]; then
    OS_USER=
    return 0
  fi
  step "new password for $OS_USER"
  # usb_report.py draws one the hardened box's password rule (pam_pwquality) takes.
  OS_PASSWORD=$(python3 "$HERE/usb_report.py" password)
  OS_STATE=pending
  write_report ok >/dev/null
  if ! stick_copy; then
    OS_PASSWORD= OS_STATE=unchanged OS_NOTE="the stick is not writable, so the new password could not be kept"
    echo "WARNING: $OS_NOTE: the password of $OS_USER stays as it was"
    return 1
  fi
  if printf '%s:%s\n' "$OS_USER" "$OS_PASSWORD" | chpasswd; then
    OS_STATE=changed
    echo "== the password of $OS_USER is changed: see ${STICK_DIR##*/}/RESULT.txt and passwords.txt on the stick"
  else
    OS_PASSWORD= OS_STATE=unchanged OS_NOTE="chpasswd failed"
    echo "WARNING: chpasswd failed: the password of $OS_USER stays as it was"
    return 1
  fi
}

harden() {
  # The OS hardening after the product (its nft firewall vivesec_matrix must exist: the hardening
  # leaves it alone and only checks it). Non-interactive; a reboot activates the rest (at the customer).
  HARDEN_STATE=skipped
  [ "$HARDEN" = 1 ] || { echo "== hardening skipped (--no-hardening)"; return 0; }
  if [ ! -f "$HERE/vivesec-hardening.sh" ]; then
    HARDEN_STATE=missing
    echo "WARNING: vivesec-hardening.sh is not on the stick: the OS is not hardened"
    return 0
  fi
  step "hardening"
  local code=0 bk
  bash "$HERE/vivesec-hardening.sh" --yes --apply || code=$?
  bk=$(ls -d /var/backups/vivesec-hardening/*/ 2>/dev/null | tail -1)
  mkdir -p "$REPORT_DIR/hardening"
  [ -n "$bk" ] && cp "$bk"/hardening.log "$bk"/state.diff "$REPORT_DIR/hardening/" 2>/dev/null
  bash "$HERE/vivesec-hardening.sh" --verify > "$REPORT_DIR/hardening/verify.txt" 2>&1 || true
  case "$code" in
    0) HARDEN_STATE=ok ;;
    1) HARDEN_STATE=warnings; echo "WARNING: the hardening finished with warnings (hardening.log)" ;;
    *) HARDEN_STATE=failed; echo "WARNING: the hardening stopped ($code): hardening.log" ;;
  esac
  printf 'hardening=%s\nbackup=%s\n' "$HARDEN_STATE" "${bk%/}" > "$REPORT_DIR/hardening/STATE.txt"
}

on_usb_stick() {
  # Only a run from a stick powers the box off. deploy.py runs this script from a copy in /var/tmp
  # as a systemd unit, and still signs in afterwards (report, new password): that box stays on.
  local source parent
  source=$(findmnt -no SOURCE --target "$HERE" 2>/dev/null) || return 1
  case "$source" in /dev/*) ;; *) return 1 ;; esac
  parent=$(lsblk -no PKNAME "$source" 2>/dev/null | head -1)
  [ "$(lsblk -dno TRAN "/dev/${parent:-${source#/dev/}}" 2>/dev/null)" = usb ] \
    || [ "$(lsblk -dno RM "/dev/${parent:-${source#/dev/}}" 2>/dev/null | tr -d ' ')" = 1 ]
}

datasheet() {
  # The installation data sheet (adatlap-sablon.docx filled by vivesec-adatlap.py) next to the report,
  # and the same data appended to RESULT.txt. Only after a successful installation.
  [ -f "$HERE/vivesec-adatlap.py" ] && [ -f "$HERE/adatlap-sablon.docx" ] || return 0
  DATASHEET="$REPORT_DIR/Installation_data_sheet_$(hostname)_$(date +%Y%m%d).docx"
  python3 "$HERE/vivesec-adatlap.py" --result "$REPORT_DIR/result.json" --template "$HERE/adatlap-sablon.docx" \
    --out "$DATASHEET" --conf "$HERE/adatlap.conf" --hardening-dir "$REPORT_DIR/hardening" \
    --append "$REPORT_DIR/RESULT.txt" || { DATASHEET=; echo "WARNING: the data sheet could not be made"; }
}

poweroff_box() {
  # Everything is on the stick: the installer packs the box. Ctrl+C keeps it on.
  local i
  echo
  echo "=== KESZ / DONE: a gep ${1}s mulva kikapcsol. Utana a pendrive kihuzhato. (Ctrl+C: bekapcsolva marad)"
  for ((i = $1; i > 0; i--)); do printf '\r   %2d ' "$i"; sleep 1; done
  echo
  systemctl poweroff
}

finish() {
  local code=$1 result=failed all_ok=0
  set +e
  trap - EXIT
  # A follower left by a failed step would hold the log open.
  [ -n "${TAIL_PID:-}" ] && kill "$TAIL_PID" 2>/dev/null
  [ "$code" -eq 0 ] && result=ok
  if [ "$result" = ok ]; then
    harden
    case "$HARDEN_STATE" in ok|warnings|skipped) all_ok=1 ;; esac
    # The factory password changes only when everything went well.
    if [ "$all_ok" = 1 ]; then
      rotate_os_password || all_ok=0
    elif [ "$KEEP_OS_PASSWORD" != 1 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then
      OS_USER=$SUDO_USER OS_NOTE="the hardening did not succeed ($HARDEN_STATE), so the password was not changed"
    fi
  fi
  echo
  write_report "$result"
  DATASHEET=
  [ "$result" = ok ] && datasheet
  echo "REPORT_DIR=$REPORT_DIR"
  if [ "$result" != ok ]; then
    echo "MATRIX_INSTALL_FAILED at: $STEP"
  elif [ "$all_ok" = 1 ]; then
    echo "MATRIX_INSTALLED"
  else
    echo "MATRIX_INSTALLED, NOT EVERYTHING OK: hardening $HARDEN_STATE, OS password $OS_STATE (RESULT.txt)"
  fi
  # Let tee write the last lines before the log is copied.
  exec 1>&3 2>&4 3>&- 4>&-
  wait "$TEE_PID" 2>/dev/null
  local on_stick=1
  stick_copy || { on_stick=0; echo "the stick is not writable: the report stays in $REPORT_DIR"; }
  if [ "$on_stick" = 1 ]; then
    stick_passwords "$REPORT_DIR/result.json" \
      || { on_stick=0; echo "WARNING: passwords.txt / ai_passwords.txt on the stick could not be written: see RESULT.txt"; }
    echo "== on the stick: ${STICK_DIR##*/}/ (report, logs, data sheet), passwords.txt, ai_passwords.txt"
  fi
  rm -rf "${WORK:-/nonexistent}"
  # Off only when everything went well and the stick holds it all (with the passwords); else the screen stays.
  if [ "$all_ok" = 1 ] && [ "$on_stick" = 1 ] && [ "$POWEROFF" = 1 ]; then
    if on_usb_stick; then poweroff_box 30; else echo "== not run from a USB stick: the box stays on"; fi
  fi
  exit "$code"
}

install_all() {
  YES=0 KEEP_OS_PASSWORD=0 REPORT_DIR= TIMEZONE= NEW_CONF=0 HARDEN=1 POWEROFF=1 HARDEN_STATE= DATASHEET=
  while [ $# -gt 0 ]; do
    case "$1" in
      --yes) YES=1 ;;
      --keep-os-password) KEEP_OS_PASSWORD=1 ;;
      --timezone) TIMEZONE=${2:?--timezone Area/City}; shift ;;
      --report-dir) REPORT_DIR=${2:?--report-dir DIR}; shift ;;
      --no-hardening) HARDEN=0 ;;
      --no-poweroff) POWEROFF=0 ;;
      *) die "install: unknown option $1" ;;
    esac
    shift
  done
  STARTED=$(date +%s) STAMP=$(date +%Y%m%d-%H%M%S)
  REPORT_DIR=${REPORT_DIR:-/var/log/vivesec-matrix-usb/install-$STAMP}
  KIT_LABEL= PREVIOUS= MODELS=none ADMIN_CREATED=0 OS_USER= OS_PASSWORD= OS_STATE=unchanged OS_NOTE=
  mkdir -p -m 700 /var/log/vivesec-matrix-usb "$REPORT_DIR"
  chmod 700 "$REPORT_DIR"
  LOG="$REPORT_DIR/install.log"
  exec 3>&1 4>&2
  exec > >(tee -a "$LOG") 2>&1
  TEE_PID=$!
  trap 'finish $?' EXIT
  echo "ViVeSec AI Box installation on $(hostname), $(date '+%Y-%m-%d %H:%M:%S'); log: $LOG"

  step "the stick"
  stick_dir
  local kits=("$HERE"/aibox-kit-*.tgz)
  [ ${#kits[@]} -eq 1 ] && [ -f "${kits[0]}" ] || die "exactly one aibox-kit-<version>.tgz must be next to this script"
  docker info >/dev/null 2>&1 || die "docker does not answer"
  unpack_kit "${kits[0]}"
  KIT_LABEL=$(kit_label "$WORK/KIT.json")
  echo "kit $KIT_LABEL, $(offline && echo "offline (images on the stick)" || echo "online (images from the channel)")"
  confirm_overwrite

  step "tools"
  ensure_tools

  step "settings"
  if [ -f "$CONF" ]; then
    echo "$CONF exists, kept"
  else
    local stick_conf="$HERE/aibox.conf"
    [ -f "$stick_conf" ] || stick_conf="$HERE/matrix.conf"
    [ -f "$stick_conf" ] || die "aibox.conf missing next to this script"
    install -D -m 600 "$stick_conf" "$CONF"
    NEW_CONF=1
    echo "$CONF installed from the stick"
  fi
  choose_timezone
  local instance
  for instance in "$HERE"/instances/*.conf; do
    [ -f "$instance" ] || continue
    if [ -f "/etc/vivesec-matrix/instances/${instance##*/}" ]; then
      echo "/etc/vivesec-matrix/instances/${instance##*/} exists, kept"
    else
      install -D -m 600 "$instance" "/etc/vivesec-matrix/instances/${instance##*/}"
      echo "/etc/vivesec-matrix/instances/${instance##*/} installed from the stick"
    fi
  done
  offline || grep -q '^MATRIX_UPDATE=on' "$CONF" || die "$CONF needs MATRIX_UPDATE=on and the channel (MATRIX_UPDATE_URL)"

  step "models"
  models_step "${kits[0]}"

  step "installation"
  # The updater checks the kit against the signed release before anything is installed.
  mkdir "$WORK/lib"
  for wheel in "$WORK"/wheels/*.whl; do
    python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$wheel" "$WORK/lib"
  done
  local source=()
  offline && source=(--offline "$OFFLINE_DIR")
  echo "${kits[0]##*/}: signed check, images $(offline && echo "from the stick" || echo "from the channel"), install"
  # The installer's own output goes to installer.log; it is followed here, so install.log holds it too.
  : > "$REPORT_DIR/installer.log"
  tail -n +1 -F "$REPORT_DIR/installer.log" 2>/dev/null &
  TAIL_PID=$!
  local code=0
  # The kit right after the command: the updaters of 26.10.1.22 and before, on the Python of
  # DGX OS 7 (3.12.3), read no positional argument after an option.
  PYTHONPATH="$WORK/lib" PYTHONDONTWRITEBYTECODE=1 python3 -S -B "$WORK/src/matrix_updater/updater.py" \
    bootstrap "${kits[0]}" "${source[@]}" --log "$REPORT_DIR/installer.log" || code=$?
  sleep 1
  kill "$TAIL_PID" 2>/dev/null || true
  wait "$TAIL_PID" 2>/dev/null || true
  TAIL_PID=
  [ "$code" -eq 0 ] || die "the installation failed (installer.log)"

  step "state"
  python3 "$KIT_DIR/src/scripts/spark/spark_install.py" status

  step "administrator"
  if admin_exists; then
    echo "the admin user exists already: its password stays"
  else
    create_admin
    ADMIN_CREATED=1
  fi
  admin_apps
}

admin_exists() {
  "${MANAGE[@]}" list-users | grep -q '"username": "admin"'
}

admin_apps() {
  # The account of the Matrix (app main) administers every other instance too (Office AI: app
  # office): the sign-in service keeps members and roles per app, the password per account.
  local app
  for app in $(conf_value MATRIX_INSTANCES | tr -d "'\"" | tr ',' ' '); do
    [ "$app" = main ] && continue
    if "${MANAGE[@]}" list-users --app "$app" | grep -q '"username": "admin"'; then
      echo "admin is a member of $app already"
      continue
    fi
    "${MANAGE[@]}" grant admin --app "$app" --role admin >/dev/null || die "admin could not join the app $app"
    echo "admin administers $app too"
  done
}

os_password() {
  # A new password for the login user of a box installed already (its installation kept the
  # factory one), under install's rule: set only once the report holding it is on the stick.
  local user=${SUDO_USER:-} stamp dir password state=unchanged note=
  [ -n "$user" ] && [ "$user" != root ] || die "run it with sudo as the user whose password changes"
  stamp=$(date +%Y%m%d-%H%M%S)
  dir=/var/log/vivesec-matrix-usb/os-password-$stamp
  stick_dir
  mkdir -p -m 700 /var/log/vivesec-matrix-usb "$dir"
  chmod 700 "$dir"
  password=$(python3 "$HERE/usb_report.py" password)
  REPORT_OS_PASSWORD="$password" python3 "$HERE/usb_report.py" os-password --dir="$dir" --user="$user" \
    --state=pending >/dev/null
  if ! to_stick "$STICK_DIR" "$dir/RESULT.txt"; then
    rm -rf "$dir"
    die "the stick is not writable ($STICK_DIR): the password of $user stays as it was"
  fi
  if printf '%s:%s\n' "$user" "$password" | chpasswd; then
    state=changed
  else
    password= note="chpasswd failed"
  fi
  REPORT_OS_PASSWORD="$password" python3 "$HERE/usb_report.py" os-password --dir="$dir" --user="$user" \
    --state="$state" --note="$note"
  to_stick "$STICK_DIR" "$dir/RESULT.txt" || echo "WARNING: the final report did not reach the stick: $dir/RESULT.txt"
  [ "$state" = changed ] || die "chpasswd failed: the password of $user stays as it was"
  stick_passwords "$dir/result.json" || echo "WARNING: passwords.txt on the stick could not be written: see RESULT.txt"
  echo "== the password of $user is changed: ${STICK_DIR##*/}/RESULT.txt and passwords.txt on the stick"
}

create_admin() {
  local password
  if admin_exists; then
    die "the admin user exists already (reset: docker exec -it vivesec-auth python /app/auth_service/manage.py reset-password admin --temporary)"
  fi
  password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')
  printf '%s\n' "$password" | docker exec -i vivesec-auth python /app/auth_service/manage.py \
    create-user admin --role admin --temporary --password-stdin >/dev/null
  (umask 077; printf 'admin %s\n' "$password" > /root/matrix-admin-password.txt)
  echo "admin created; its temporary password is in /root/matrix-admin-password.txt (sudo cat ...)."
  echo "Sign in on this Spark at http://127.0.0.1:8080 and set a new password."
}

admin() {
  create_admin
  admin_apps
}

ids() {
  # The ViVeSecBox users the box knows (newest first), then identities it refused.
  local map users
  map=$("${MANAGE[@]}" tunnel-map show)
  users=$("${MANAGE[@]}" list-users)
  MAP="$map" USERS="$users" python3 - <<'EOF'
import json, os, time
mapping = json.loads(os.environ["MAP"])["users"]
users = {u["username"]: u for u in json.loads(os.environ["USERS"])}
rows = []
for vvs, name in mapping.items():
    u = users.get(name, {})
    rows.append((u.get("created_at") or 0, vvs, name, ",".join(u.get("roles") or []) or "-",
                 len(u.get("drives") or []), u.get("status", "missing")))
print("%-19s  %-28s  %-16s  %-14s  %5s  %s" % ("created", "VVS-User", "user", "roles", "rooms", "status"))
for created, vvs, name, roles, rooms, status in sorted(rows, reverse=True):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(created)) if created else "-"
    print("%-19s  %-28s  %-16s  %-14s  %5d  %s" % (stamp, vvs, name, roles, rooms, status))
EOF
  echo "-- refused in the last 7 days:"
  journalctl -u vivesec-matrix-tunnel --since -7d --no-pager -o cat \
    | sed -n 's/.*identity not accepted: VVS-User=//p' | sort | uniq -c | sort -rn
}

case "${1:-}" in
  install) shift; install_all "$@" ;;
  models)
    log_to models
    trap 'copy_log; rm -rf "${WORK:-/nonexistent}"' EXIT
    kits=("$HERE"/aibox-kit-*.tgz)
    if [ -f "$CONF" ] && [ ${#kits[@]} -eq 1 ] && [ -f "${kits[0]}" ]; then
      unpack_kit "${kits[0]}"
      MODELS=none
      models_step "${kits[0]}"
    else
      stage_models \
        || die "no models/, and $CONF missing (install first) or not exactly one aibox-kit-<version>.tgz (whose models to download) next to this script"
    fi
    echo "Next: approve the release on the Updates tab (or: sudo bash $0 install)"
    ;;
  own-ollama) own_ollama ;;
  admin) admin ;;
  os-password) os_password ;;
  ids) ids ;;
  admin-vvs)
    [ $# -eq 2 ] || die "usage: admin-vvs <VVS-User>"
    "${MANAGE[@]}" tunnel-map promote "$2"
    ;;
  map)
    [ $# -eq 3 ] || die "usage: map <VVS-User> <user>"
    "${MANAGE[@]}" tunnel-map set "$2" "$3"
    ;;
  status) python3 "$KIT_DIR/src/scripts/spark/spark_install.py" status; "${MANAGE[@]}" tunnel-map show ;;
  *) sed -n '2,/^set -euo pipefail/p' "$0" | sed '$d'; exit 2 ;;
esac
