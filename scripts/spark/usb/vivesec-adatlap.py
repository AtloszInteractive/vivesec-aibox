#!/usr/bin/env python3
"""ViVeSec AI Box - installation data sheet from the result of an installation (matrix-usb.sh install, at the end).

    python3 vivesec-adatlap.py --result result.json --template adatlap-sablon.docx --out DATASHEET.docx
                               [--conf adatlap.conf] [--hardening-dir DIR] [--append RESULT.txt]

Fills the {{ field }} placeholders of the template: from result.json (host name, serial number, MAC
address, IP, the Office AI and Matrix AI addresses, passwords, versions), from the box itself (OS,
kernel, GPU, driver, Docker, Secure Boot, swap, theft protection, CA fingerprint) and from the result of
the hardening. adatlap.conf gives the texts that are the same on every box (site, instructions). What it
cannot tell stays a dotted line: to be filled in by hand.
Stdlib only: it runs on DGX OS without installing anything. The output is 0600 (it holds passwords).
"""
import argparse
import hashlib
import json
import os
import platform
import re
import ssl
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

BLANK = "________________________________________"
CA_CERT = Path("/var/lib/vivesec-matrix/web-tls/ca/ca.crt")
VAULT_IMAGE = Path("/var/lib/vivesec-matrix-vault.img")
MATRIX_CONF = Path("/etc/vivesec-matrix/matrix.conf")
NOT_PAIRED = "Not paired (pairing happens at the customer's site)"


def run(*command):
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def conf_file(path):
    values = {}
    for line in read(path).splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def os_name():
    release = conf_file("/etc/os-release")
    dgx = conf_file("/etc/dgx-release")
    name = release.get("PRETTY_NAME", "")
    dgx_version = dgx.get("DGX_SWBUILD_VERSION") or dgx.get("DGX_OTA_VERSION") or ""
    return "%s%s" % (name, ", DGX OS %s" % dgx_version if dgx_version else "")


def gpu():
    line = run("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader").splitlines()
    if not line:
        return "", ""
    parts = [part.strip() for part in line[0].split(",")]
    return parts[0], parts[1] if len(parts) > 1 else ""


def secure_boot():
    state = run("mokutil", "--sb-state").lower()
    if "enabled" in state:
        return "Enabled"
    if "disabled" in state:
        return "Disabled"
    return ""


def swap():
    lines = read("/proc/swaps").splitlines()[1:]
    if not lines:
        return "Disabled"
    total_kb = sum(int(line.split()[2]) for line in lines if len(line.split()) > 2)
    return "Enabled (%.0f GB)" % (total_kb / 1048576)


def ca_fingerprint():
    try:
        der = ssl.PEM_cert_to_DER_cert(CA_CERT.read_text())
    except (OSError, ValueError):
        return ""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def theft_protection():
    """The product's LUKS2 vault (MATRIX_VAULT, aibox-vault.service)."""
    matrix = conf_file(MATRIX_CONF)
    if not VAULT_IMAGE.exists() and matrix.get("MATRIX_VAULT", "off") != "on":
        return "Disabled", "-"
    unlock = matrix.get("MATRIX_VAULT_UNLOCK", "keyfile")
    status = "Enabled (LUKS2, unlocked by %s)" % ("USB key (AIBOX-KEY)" if unlock == "usb" else "a key file on the box")
    recovery = matrix.get("MATRIX_VAULT_RECOVERY_OUT", "")
    code = read(recovery) if recovery else ""
    return status, code


def hardening(directory):
    if not directory:
        return ""
    state = conf_file(Path(directory) / "STATE.txt").get("hardening", "")
    verify = re.sub(r"\x1b\[[0-9;]*m", "", read(Path(directory) / "verify.txt"))
    summary = next((line.strip() for line in verify.splitlines() if line.startswith("Eredmeny")), "")
    names = {"ok": "completed", "warnings": "completed with warnings (hardening.log)",
             "failed": "FAILED (hardening.log)", "missing": "NOT run (missing from the stick)",
             "skipped": "skipped (--no-hardening)"}
    text = "OS hardening: %s" % names.get(state, state or "unknown")
    # vivesec-hardening.sh --verify: "Eredmeny: 40 rendben, 2 elter, 3 tajekoztato."
    match = re.search(r"(\d+)\s+rendben\D+(\d+)\s+elter\D+(\d+)\s+tajekoztato", summary)
    if match:
        text += "; check: %s passed, %s differ, %s informational" % match.groups()
    return text


def app_url(result, app_id):
    app = next((app for app in result.get("apps") or [] if app.get("id") == app_id), None)
    return ", ".join((app or {}).get("urls") or [])


def fields(result, conf, hardening_dir):
    box = result.get("box") or {}
    version = result.get("version") or {}
    admin = result.get("admin") or {}
    user = result.get("os_user") or {}
    gpu_name, driver = gpu()
    theft_status, theft_code = theft_protection()
    finished = (result.get("finished") or time.strftime("%Y-%m-%dT%H:%M:%S"))[:10]
    mac = box.get("mac") or ""

    if user.get("password_changed") and user.get("password"):
        linux_password = user["password"]
    else:
        linux_password = "unchanged (%s)" % (user.get("note") or "factory password")
    if admin.get("password"):
        admin_password = admin["password"] + (" (temporary: to be changed at the first sign-in)"
                                              if admin.get("temporary") else "")
    else:
        admin_password = "the earlier password was kept (not a new installation)"

    notes = []
    ok = result.get("result") == "ok"
    notes.append("Installation: %s, %s minutes, %s." % ("successful" if ok else "FAILED (%s)" % result.get("failed_step"),
                                                        result.get("minutes", "?"), result.get("mode", "?")))
    harden = hardening(hardening_dir)
    if harden:
        notes.append(harden + ".")
    notes.append("The audit=1 kernel parameter and the module blocklist take effect at the first power-on "
                 "(at the customer's site).")
    if conf.get("NOTES"):
        notes.append(conf["NOTES"])

    return {
        "installation_date": finished,
        "installation_site": conf.get("SITE", ""),
        "equipment_id": conf.get("EQUIPMENT_ID", ""),
        "ai_hostname": box.get("hostname", ""),
        "ai_serial_number": box.get("serial", ""),
        "ai_mac_address": "%s (%s), stick folder %s" % (mac, box.get("mac_interface") or "?",
                                                        mac.replace(":", "")[-4:]) if mac else "",
        "ai_local_ip": ", ".join(box.get("addresses") or []),
        "linux_username": user.get("name") or "",
        "linux_password": linux_password,
        "office_ai_url": app_url(result, "office"),
        "matrix_ai_url": app_url(result, "main"),
        "ai_admin_username": admin.get("user") or "admin",
        "ai_admin_password": admin_password,
        "ai_os": os_name(),
        "ai_kernel_version": platform.release(),
        "ai_gpu": gpu_name,
        "ai_nvidia_driver_version": driver,
        "ai_docker_version": run("docker", "version", "--format", "{{.Server.Version}}"),
        "ai_secure_boot_status": secure_boot(),
        "ai_package_version": version.get("kit") or "",
        "ai_app_version": version.get("installed") or "",
        "ai_host_version": box.get("dgx_os") or "",
        "pairing_status": conf.get("PAIRING_STATUS") or NOT_PAIRED,
        "pairing_instructions": conf.get("PAIRING_INSTRUCTIONS", ""),
        "swap_status": swap(),
        "theft_protection_status": theft_status,
        "theft_protection_unlock_code": theft_code,
        "theft_protection_instructions": conf.get("THEFT_PROTECTION_INSTRUCTIONS", ""),
        "ai_ca_fingerprint_sha256": ca_fingerprint(),
        "installation_notes": "\n".join(notes),
    }


def xml_value(value):
    """The content of a <w:t>: XML-escaped, a line break becomes <w:br/>."""
    parts = [escape(part) for part in (value or BLANK).split("\n")]
    return '</w:t><w:br/><w:t xml:space="preserve">'.join(parts)


def fill(template, out, values):
    with zipfile.ZipFile(template) as source:
        items = [(info, source.read(info.filename)) for info in source.infolist()]
    missing = set()
    tmp = Path(str(out) + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as target:
        for info, data in items:
            if info.filename.startswith("word/") and info.filename.endswith(".xml"):
                text = data.decode("utf-8")

                def replace(match):
                    key = match.group(1)
                    if key not in values:
                        missing.add(key)
                        return match.group(0)
                    return xml_value(str(values[key]))
                text = re.sub(r"\{\{\s*([a-z0-9_]+)\s*\}\}", replace, text)
                text = text.replace("<w:t>", '<w:t xml:space="preserve">') if "<w:br/>" in text else text
                data = text.encode("utf-8")
            target.writestr(info, data)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass  # a FAT/exFAT stick has no modes
    tmp.replace(out)
    return missing


def append_text(path, values):
    labels = (("Host name", "ai_hostname"), ("Serial number", "ai_serial_number"), ("MAC address", "ai_mac_address"),
              ("IP address", "ai_local_ip"), ("Operating system", "ai_os"), ("Kernel", "ai_kernel_version"),
              ("GPU", "ai_gpu"), ("NVIDIA driver", "ai_nvidia_driver_version"), ("Docker", "ai_docker_version"),
              ("Secure Boot", "ai_secure_boot_status"), ("Installer kit", "ai_package_version"),
              ("Application", "ai_app_version"), ("Host (DGX OS)", "ai_host_version"),
              ("Swap", "swap_status"), ("Theft protection", "theft_protection_status"),
              ("CA SHA-256", "ai_ca_fingerprint_sha256"), ("Notes", "installation_notes"))
    lines = ["", "== Installation data sheet =="]
    for label, key in labels:
        value = (values.get(key) or "-").replace("\n", "\n" + " " * 22)
        lines.append("%-20s  %s" % (label, value))
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--result", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--conf", default="")
    parser.add_argument("--hardening-dir", default="")
    parser.add_argument("--append", default="")
    args = parser.parse_args(argv)
    result = json.loads(read(args.result) or "{}")
    values = fields(result, conf_file(args.conf) if args.conf else {}, args.hardening_dir)
    missing = fill(args.template, args.out, values)
    if args.append:
        append_text(args.append, values)
    empty = sorted(key for key, value in values.items() if not value)
    print("datasheet: %s%s%s" % (args.out, "; to fill in by hand: %s" % ", ".join(empty) if empty else "",
                                 "; unknown field in the template: %s" % ", ".join(sorted(missing)) if missing else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
