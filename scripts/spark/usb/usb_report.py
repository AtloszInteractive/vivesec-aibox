#!/usr/bin/env python3
"""The result of a Matrix AI installation from a stick (matrix-usb.sh install), for the person who ran it.

    python3 usb_report.py write --dir DIR --result ok|failed [--step STEP] ...   RESULT.txt + result.json in DIR
    python3 usb_report.py password                                            a new random password
    python3 usb_report.py os-password --dir DIR --user USER --state pending|changed|unchanged
                                       the report of matrix-usb.sh os-password (a new OS password only)

The OS user's new password comes in REPORT_OS_PASSWORD (never on the command line, which `ps` shows).
Both files are 0600: they hold the Matrix admin's temporary password and the OS user's new one.
Stdlib only: it runs on a fresh DGX OS before anything is installed.
"""
import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

# No 0/O, 1/l/I: the password is read off a printout or a screen.
ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
UPDATER_STATE = Path("/var/lib/vivesec-matrix/updater/state.json")
CONF = Path("/etc/vivesec-matrix/matrix.conf")
DMI = Path("/sys/class/dmi/id")
MODES = {"online": "online (a frissítési csatornáról)", "offline": "offline (minden a pendrive-ról)"}
MODELS = {"stick": "a pendrive-ról", "download": "letöltve", "present": "már a gépen voltak",
          "none": "nem kellett (a Dokumentum AI Ollamáját használja)"}


def new_password(groups=4, size=5):
    """About 117 bits, in groups a person can type: Xk7pQ-2mRtv-..."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(size)) for _ in range(groups))


def read(path, default=""):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def addresses(listing=None, net_dir=Path("/sys/class/net")):
    """The IPv4 addresses of the physical interfaces (not docker0, veth, bridges), as
    firewall_lan.lan_addresses picks them: those the web front answers to."""
    if listing is None:
        try:
            listing = subprocess.run(("ip", "-4", "-o", "address", "show", "scope", "global"),
                                     capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    found = []
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) < 4 or fields[2] != "inet" or not (net_dir / fields[1].split("@")[0] / "device").exists():
            continue
        address = fields[3].split("/")[0]
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", address) and not address.startswith(("127.", "169.254.")):
            found.append(address)
    return sorted(set(found), key=lambda item: tuple(int(part) for part in item.split(".")))


def conf_value(text, key):
    for line in reversed(text.splitlines()):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def box_facts():
    release = dict(line.split("=", 1) for line in read("/etc/dgx-release").splitlines() if "=" in line)
    return {"hostname": socket.gethostname(), "addresses": addresses(),
            "product": " ".join(filter(None, (read(DMI / "sys_vendor"), read(DMI / "product_name")))),
            "serial": read(DMI / "product_serial"),
            "dgx_os": release.get("DGX_SWBUILD_VERSION", release.get("DGX_OTA_VERSION", "")).strip('"')}


def installed_version():
    try:
        return json.loads(UPDATER_STATE.read_text(encoding="utf-8")).get("installed")
    except (OSError, ValueError):
        return None


def web_addresses(facts, conf_text):
    urls = ["http://127.0.0.1:8080 (a boxon, vagy SSH-alagúton át)"]
    port = conf_value(conf_text, "MATRIX_WEB_PORT")
    if port:
        # What the web front answers to: MATRIX_WEB_DNS (else the host name), MATRIX_WEB_IPS (else the addresses).
        names = re.split(r"[\s,]+", conf_value(conf_text, "MATRIX_WEB_DNS").strip())
        ips = re.split(r"[\s,]+", conf_value(conf_text, "MATRIX_WEB_IPS").strip())
        hosts = [name for name in names if name] or [facts["hostname"]]
        hosts += [ip for ip in ips if ip] or facts["addresses"]
        urls = ["https://%s:%s" % (host, port) for host in hosts] + urls
    return urls


def last_lines(log, count=25):
    lines = read(log).splitlines()
    return [line for line in lines if line.strip()][-count:]


def build(args, facts, conf_text, now=None):
    now = now or time.time()
    ok = args.result == "ok"
    admin = None
    if args.admin_file and Path(args.admin_file).is_file():
        parts = read(args.admin_file).split()
        if len(parts) == 2:
            admin = {"user": parts[0], "password": parts[1], "temporary": True}
    os_password = os.environ.get("REPORT_OS_PASSWORD", "")
    report = {
        "format": 1, "result": args.result, "failed_step": None if ok else (args.step or "?"),
        "box": facts, "version": {"installed": installed_version() if ok else None,
                                  "kit": args.kit, "previous": args.previous or None},
        "mode": args.mode, "models": args.models,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(args.started)),
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "minutes": round((now - args.started) / 60, 1),
        "web": web_addresses(facts, conf_text) if ok else [],
        "admin": admin,
        "os_user": {"name": args.os_user or None, "password_changed": args.os_password_state == "changed",
                    "password": os_password or None, "note": args.os_note or None},
        "log": args.log, "error": None if ok else last_lines(args.log),
    }
    return report


def os_password_report(user, state, note, facts, now=None):
    """matrix-usb.sh os-password: a new OS password on a box installed already."""
    password = os.environ.get("REPORT_OS_PASSWORD", "")
    return {"format": 1, "kind": "os-password", "box": facts,
            "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now or time.time())),
            "os_user": {"name": user, "password_changed": state == "changed", "password": password or None,
                        "note": note or None}}


def box_rows(row, box):
    row("Box", "%s (%s)" % (box["hostname"], ", ".join(box["addresses"]) or "nincs IP"))
    if box["product"] or box["serial"]:
        row("Gép", "%s%s" % (box["product"], ", sorozatszám %s" % box["serial"] if box["serial"] else ""))
    if box["dgx_os"]:
        row("DGX OS", box["dgx_os"])


def user_row(row, user):
    if user["password_changed"]:
        row("OS-felhasználó", "%s - ÚJ JELSZÓ: %s" % (user["name"], user["password"]))
    elif user["password"]:
        row("OS-felhasználó", "%s - új jelszó (még NEM állította be): %s" % (user["name"], user["password"]))
    else:
        row("OS-felhasználó", "%s - a jelszó nem változott%s"
            % (user["name"], " (%s)" % user["note"] if user["note"] else ""))


def text(report):
    lines = []
    row = lambda label, value: lines.append("%-16s %s" % (label + ":", value))  # noqa: E731
    if report.get("kind") == "os-password":
        lines += ["Matrix AI - az OS-felhasználó új jelszava", "=" * 52, ""]
        box_rows(row, report["box"])
        row("Időpont", report["finished"][:19].replace("T", " "))
        lines.append("")
        user_row(row, report["os_user"])
        lines.append("")
        if report["os_user"]["password"]:
            lines.append("Ez a fájl jelszót tartalmaz: tárold biztonságos helyen, a pendrive-ról töröld.")
        return "\n".join(lines) + "\n"
    ok = report["result"] == "ok"
    version = report["version"]
    lines += ["Matrix AI telepítés - EREDMÉNY: %s" % ("SIKERES" if ok else "SIKERTELEN"), "=" * 52, ""]
    box_rows(row, report["box"])
    row("Verzió", "%s (előtte: %s)" % (version["installed"] or version["kit"] or "?", version["previous"] or "nem volt"))
    row("Mód", MODES.get(report["mode"], report["mode"]))
    row("Modellek", MODELS.get(report["models"], report["models"]))
    row("Időtartam", "%s - %s (%s perc)" % (report["started"][:19].replace("T", " "),
                                            report["finished"][11:19], report["minutes"]))
    if not ok:
        lines += ["", "HIBA a(z) '%s' lépésben. A napló utolsó sorai:" % report["failed_step"], ""]
        lines += ["  " + line for line in report["error"] or []]
        lines += ["", "Javítás után a telepítés újraindítható: ami kész, azt nem csinálja újra."]
    else:
        lines.append("")
        for index, url in enumerate(report["web"]):
            row("Webes felület" if index == 0 else "", url)
        if report["admin"]:
            row("Matrix admin", "%s / %s  (ideiglenes: első belépéskor újat kér)"
                % (report["admin"]["user"], report["admin"]["password"]))
        else:
            row("Matrix admin", "már létezett, a jelszava nem változott")
    user = report["os_user"]
    if user["name"]:
        lines.append("")
        user_row(row, user)
    lines += ["", "Napló: %s" % report["log"], ""]
    if user["password"] or report["admin"]:
        lines.append("Ez a fájl jelszavakat tartalmaz: tárold biztonságos helyen, a pendrive-ról töröld.")
    return "\n".join(lines) + "\n"


def redacted(report):
    """The report for the screen and the log: the passwords only in RESULT.txt."""
    shown = json.loads(json.dumps(report))
    for section in ("admin", "os_user"):
        if shown.get(section) and shown[section].get("password"):
            shown[section]["password"] = "(RESULT.txt)"
    return shown


def write(directory, report):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in (("result.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n"),
                       ("RESULT.txt", text(report))):
        path = directory / name
        temp = path.with_name("." + name + ".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
        os.replace(temp, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("password")
    w = sub.add_parser("write")
    w.add_argument("--dir", required=True)
    w.add_argument("--result", required=True, choices=("ok", "failed"))
    w.add_argument("--step", default="")
    w.add_argument("--started", type=float, required=True)
    w.add_argument("--kit", default="")
    w.add_argument("--previous", default="")
    w.add_argument("--mode", default="online", choices=tuple(MODES))
    w.add_argument("--models", default="none", choices=tuple(MODELS))
    w.add_argument("--log", default="")
    w.add_argument("--admin-file", default="")
    w.add_argument("--os-user", default="")
    w.add_argument("--os-password-state", default="unchanged", choices=("unchanged", "pending", "changed"))
    w.add_argument("--os-note", default="")
    o = sub.add_parser("os-password")
    o.add_argument("--dir", required=True)
    o.add_argument("--user", required=True)
    o.add_argument("--state", required=True, choices=("unchanged", "pending", "changed"))
    o.add_argument("--note", default="")
    args = parser.parse_args(argv)
    if args.command == "password":
        print(new_password())
        return 0
    if args.command == "os-password":
        report = os_password_report(args.user, args.state, args.note, box_facts())
        write(args.dir, report)
        sys.stdout.write(text(redacted(report)))
        return 0
    report = build(args, box_facts(), read(CONF))
    write(args.dir, report)
    sys.stdout.write(text(redacted(report)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
