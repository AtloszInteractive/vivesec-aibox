#!/bin/sh
# The ViVeSec AI Box from this stick on the Spark's desktop (E07). GNOME offers to run this file when
# the stick is plugged in ("...contains software intended to be automatically started"): a
# terminal opens, asks for the user's password (sudo) and installs; RESULT.txt lands in the box's
# <MAC4>/ folder on the stick. GNOME looks for this file at the root of the stick only. Without a desktop, or if
# GNOME does not offer it, in a terminal (it finds the stick):
#   sudo bash "$(ls /media/$USER/*/aibox-usb.sh /media/$USER/*/*/aibox-usb.sh 2>/dev/null | head -1)" install
HERE=$(cd "$(dirname "$0")" && pwd)
RUN='sudo bash "$1" install; echo; read -r -p "Enter: bezaras / close " _'
for terminal in gnome-terminal x-terminal-emulator xterm; do
  command -v "$terminal" >/dev/null 2>&1 || continue
  if [ "$terminal" = gnome-terminal ]; then
    exec gnome-terminal --title "ViVeSec AI Box" -- bash -c "$RUN" _ "$HERE/aibox-usb.sh"
  fi
  exec "$terminal" -e bash -c "$RUN" _ "$HERE/aibox-usb.sh"
done
echo "no terminal found; run: sudo bash $HERE/aibox-usb.sh install" >&2
exit 1
