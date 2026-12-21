#!/usr/bin/env python3
"""The result of an AI Box installation from a stick (aibox-usb.sh install), for the person who ran it.

    python3 usb_report.py write --dir DIR --result ok|failed [--step STEP] ...   RESULT.txt + result.json in DIR
    python3 usb_report.py password                                            a new random password
    python3 usb_report.py os-password --dir DIR --user USER --state pending|changed|unchanged
                                       the report of aibox-usb.sh os-password (a new OS password only)
    python3 usb_report.py mac                                                 "<MAC> <folder>": the box's MAC
                                       address and its stick folder (the MAC's last 4 hex digits)
    python3 usb_report.py passwords --result result.json --stick DIR          the passwords of result.json
                                       appended to DIR/passwords.txt (Linux) and DIR/ai_passwords.txt (AI)

The OS user's new password comes in REPORT_OS_PASSWORD (never on the command line, which `ps` shows).
Both files are 0600: they hold the Matrix admin's temporary password and the OS user's new one.
passwords.txt and ai_passwords.txt hold one tab-separated line per box and password, the MAC address
first, so the files of several sticks can be concatenated.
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
HARDENING = {"ok": "rendben lefutott", "warnings": "lefutott, figyelmeztetésekkel (hardening.log)",
             "failed": "HIBÁVAL leállt (hardening.log): az OS-jelszó nem változott, a gép nem kapcsolt ki",
             "missing": "NEM futott (a vivesec-hardening.sh hiányzik a pendrive-ról)",
             "skipped": "kihagyva (--no-hardening)"}
MODELS = {"stick": "a pendrive-ról", "stick-download": "letöltve a pendrive-ra, onnan másolva",
          "download": "letöltve", "present": "már a gépen voltak",
          "none": "nem kellett (a Dokumentum AI Ollamáját használja)"}
# The web front's app per instance (/_app/<id>); the Matrix is the instance "main".
APP_NAMES = {"office": "Office AI", "main": "Matrix AI"}


def policy_ok(password):
    """The hardened box's password rule (vivesec-hardening.sh, pam_pwquality): upper and lower case, a digit,
    a non-letter, no character 4 times in a row, no run of 4 (abcd, 4321)."""
    if not all(re.search(c, password) for c in (r"[A-Z]", r"[a-z]", r"[0-9]", r"[^A-Za-z0-9]")):
        return False
    if re.search(r"(.)\1{3}", password):
        return False
    steps = [ord(b) - ord(a) for a, b in zip(password, password[1:])]
    return not any(steps[i] == steps[i + 1] == steps[i + 2] and steps[i] in (1, -1) for i in range(len(steps) - 2))


def new_password(groups=4, size=5):
    """About 117 bits, in groups a person can type: Xk7pQ-2mRtv-... Drawn again until the hardened box's
    rule takes it (about 1 in 25 draws has no digit)."""
    while True:
        password = "-".join("".join(secrets.choice(ALPHABET) for _ in range(size)) for _ in range(groups))
        if policy_ok(password):
            return password


def primary_mac(net_dir=Path("/sys/class/net"), default_dev=None):
    """(interface, MAC) the box is known by: a wired physical interface, the one of the default route
    first, then one that is not a ConnectX (mlx5) port, by name; ("", "") when there is none."""
    def read_link(path):
        try:
            return os.path.basename(os.readlink(path))
        except OSError:
            return ""
    found = []
    for path in sorted(Path(net_dir).iterdir()) if Path(net_dir).is_dir() else []:
        mac = read(path / "address").upper()
        if not (path / "device").exists() or not re.match(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", mac) \
                or mac == "00:00:00:00:00:00":
            continue
        wireless = (path / "wireless").exists() or (path / "phy80211").exists()
        found.append((wireless, path.name != default_dev, read_link(path / "device" / "driver") == "mlx5_core",
                      path.name, mac))
    if not found:
        return "", ""
    best = min(found)
    return best[3], best[4]


def default_route_dev():
    try:
        out = subprocess.run(("ip", "-4", "route", "show", "default"), capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\bdev (\S+)", out)
    return match.group(1) if match else None


def mac_folder(mac):
    """The stick folder of a box: the last 4 hex digits of its MAC address."""
    return mac.replace(":", "")[-4:] if mac else "no-mac"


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
    interface, mac = primary_mac(default_dev=default_route_dev())
    return {"hostname": socket.gethostname(), "addresses": addresses(),
            "product": " ".join(filter(None, (read(DMI / "sys_vendor"), read(DMI / "product_name")))),
            "serial": read(DMI / "product_serial"), "mac": mac, "mac_interface": interface,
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


def app_addresses(facts, conf_text):
    """[{id, name, urls}] of the apps on the web front (/_app/<id> picks one), the Office AI first and the
    Matrix ("main") last; [] without a web front."""
    if not conf_value(conf_text, "MATRIX_WEB_PORT"):
        return []
    bases = [url for url in web_addresses(facts, conf_text) if url.startswith("https://")]
    ids = [item for item in re.split(r"[\s,]+", conf_value(conf_text, "MATRIX_INSTANCES")) if item]
    ids = sorted(set(ids) - {"main"}, key=lambda item: (item != "office", item)) + ["main"]
    return [{"id": item, "name": APP_NAMES.get(item, item), "urls": [base + "/_app/" + item for base in bases]}
            for item in ids]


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
        "apps": app_addresses(facts, conf_text) if ok else [],
        "admin": admin,
        "os_user": {"name": args.os_user or None, "password_changed": args.os_password_state == "changed",
                    "password": os_password or None, "note": args.os_note or None},
        "log": args.log, "error": None if ok else last_lines(args.log),
        "hardening": getattr(args, "hardening", "") or None,
    }
    return report


def os_password_report(user, state, note, facts, now=None):
    """aibox-usb.sh os-password: a new OS password on a box installed already."""
    password = os.environ.get("REPORT_OS_PASSWORD", "")
    return {"format": 1, "kind": "os-password", "box": facts,
            "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now or time.time())),
            "os_user": {"name": user, "password_changed": state == "changed", "password": password or None,
                        "note": note or None}}


def box_rows(row, box):
    row("Box", "%s (%s)" % (box["hostname"], ", ".join(box["addresses"]) or "nincs IP"))
    if box["product"] or box["serial"]:
        row("Gép", "%s%s" % (box["product"], ", sorozatszám %s" % box["serial"] if box["serial"] else ""))
    if box.get("mac"):
        row("MAC", "%s (%s), mappa a pendrive-on: %s" % (box["mac"], box.get("mac_interface") or "?",
                                                         mac_folder(box["mac"])))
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
        lines += ["ViVeSec AI Box - az OS-felhasználó új jelszava", "=" * 52, ""]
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
    lines += ["ViVeSec AI Box telepítés - EREDMÉNY: %s" % ("SIKERES" if ok else "SIKERTELEN"), "=" * 52, ""]
    box_rows(row, report["box"])
    row("Verzió", "%s (előtte: %s)" % (version["installed"] or version["kit"] or "?", version["previous"] or "nem volt"))
    row("Mód", MODES.get(report["mode"], report["mode"]))
    row("Modellek", MODELS.get(report["models"], report["models"]))
    if report.get("hardening"):
        row("OS hardening", HARDENING.get(report["hardening"], report["hardening"]))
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
        for app in report.get("apps") or []:
            for index, url in enumerate(app["urls"]):
                row(app["name"] if index == 0 else "", url)
        admin_label = "Admin (%s)" % ", ".join(app["name"] for app in report.get("apps") or []) \
            if report.get("apps") else "Matrix admin"
        if report["admin"]:
            row(admin_label, "%s / %s  (ideiglenes: első belépéskor újat kér)"
                % (report["admin"]["user"], report["admin"]["password"]))
        else:
            row(admin_label, "már létezett, a jelszava nem változott")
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


def password_lines(report):
    """{file name: line} of the passwords a report holds for the stick's root: the OS user's once it is
    set, the AI administrator's once it is created. Tab-separated, the MAC address first."""
    box = report.get("box") or {}
    when = (report.get("finished") or "")[:19].replace("T", " ")
    common = [box.get("mac") or "no-mac", box.get("hostname") or "", box.get("serial") or ""]
    lines = {}
    user = report.get("os_user") or {}
    if user.get("password_changed") and user.get("password"):
        lines["passwords.txt"] = common + [user["name"] or "", user["password"], when]
    admin = report.get("admin") or {}
    if admin.get("password"):
        apps = " + ".join(app["name"] for app in report.get("apps") or []) or "Matrix AI"
        lines["ai_passwords.txt"] = common + [admin["user"], admin["password"], apps,
                                              "temporary" if admin.get("temporary") else "", when]
    return {name: "\t".join(fields) for name, fields in lines.items()}


def append_passwords(report, stick):
    """The report's passwords appended to the stick's passwords.txt / ai_passwords.txt (CRLF, so they open
    on Windows too), each read back. A line already there (a rerun) is not written twice. Returns the
    files that hold their line; raises OSError when one does not."""
    written = []
    for name, line in password_lines(report).items():
        path = Path(stick) / name
        held = read(path).splitlines()
        if line not in held:
            with open(path, "a", encoding="utf-8", newline="") as handle:
                handle.write(line + "\r\n")
                handle.flush()
                os.fsync(handle.fileno())
            if line not in read(path).splitlines():
                raise OSError("%s does not hold the new line" % path)
        written.append(str(path))
    return written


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
    w.add_argument("--hardening", default="", choices=("",) + tuple(HARDENING))
    o = sub.add_parser("os-password")
    o.add_argument("--dir", required=True)
    o.add_argument("--user", required=True)
    o.add_argument("--state", required=True, choices=("unchanged", "pending", "changed"))
    o.add_argument("--note", default="")
    sub.add_parser("mac")
    p = sub.add_parser("passwords")
    p.add_argument("--result", required=True, help="result.json of an installation or an os-password run")
    p.add_argument("--stick", required=True, help="the stick's root folder")
    args = parser.parse_args(argv)
    if args.command == "password":
        print(new_password())
        return 0
    if args.command == "mac":
        _, mac = primary_mac(default_dev=default_route_dev())
        print("%s %s" % (mac or "-", mac_folder(mac) if mac else "nomac-" + socket.gethostname()))
        return 0
    if args.command == "passwords":
        report = json.loads(read(args.result) or "{}")
        try:
            for path in append_passwords(report, args.stick):
                print("PASSWORDS %s" % path)
        except OSError as e:
            print("PASSWORDS_FAILED %s" % e, file=sys.stderr)
            return 1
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
