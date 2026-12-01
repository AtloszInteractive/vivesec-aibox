#!/bin/sh
# Matrix AI from this stick on the Spark's desktop (E07). GNOME offers to run this file when
# the stick is plugged in ("...contains software intended to be automatically started"): a
# terminal opens, asks for the user's password (sudo) and installs; RESULT.txt lands in logs/
# on the stick. Without a desktop, or if GNOME does not offer it, in a terminal:
#   sudo bash /media/<user>/<stick>/matrix-usb.sh install
HERE=$(cd "$(dirname "$0")" && pwd)
RUN='sudo bash "$1" install; echo; read -r -p "Enter: bezaras / close " _'
for terminal in gnome-terminal x-terminal-emulator xterm; do
  command -v "$terminal" >/dev/null 2>&1 || continue
  if [ "$terminal" = gnome-terminal ]; then
    exec gnome-terminal --title "Matrix AI" -- bash -c "$RUN" _ "$HERE/matrix-usb.sh"
  fi
  exec "$terminal" -e bash -c "$RUN" _ "$HERE/matrix-usb.sh"
done
echo "no terminal found; run: sudo bash $HERE/matrix-usb.sh install" >&2
exit 1
