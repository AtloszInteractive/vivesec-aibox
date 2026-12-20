#!/usr/bin/env python3
"""Install the Matrix AI on DGX Sparks over the network, from a laptop (E07): no login, no screen.

    pip install paramiko
    python deploy.py discover [--subnet 192.168.0.0/24] [--user vvs]
    python deploy.py install --kit matrix-usb-26.12.1.1.zip --user vvs [--overwrite] [--parallel 4] \\
        [--out deployments] [--keep-os-password] [--keep-upload] HOST [HOST ...]

`discover` lists what answers on the network (SSH banner, mDNS name, web ports) and changes
nothing; with --user it signs in and shows the DGX OS and the installed Matrix version.

`install` takes the kit pack_usb.py wrote (the zip or its folder) and, on each box, in parallel:
signs in with the factory user (the password from MATRIX_DEPLOY_PASSWORD, else asked once:
never on the command line), checks that it is a Spark and what is installed (an installed version
is overwritten only with --overwrite), uploads the kit to /var/tmp/matrix-usb-<version>/ (a second
run sends only what is missing), and starts `matrix-usb.sh install` as a systemd unit: a broken
connection does not stop the installation, the next poll picks it up again. Its log comes to
OUT/<host>-<time>/install.log as it is written; at the end RESULT.txt, result.json and
installer.log follow. After a successful installation the user's password is replaced by a new
random one: it is written to the box's RESULT.txt and to OUT/passwords.csv on this laptop first,
then set, then checked by signing in with it (--keep-os-password leaves it).
OUT/summary-<time>.csv lists every box. The files in OUT hold passwords: keep the folder safe.

Host keys: a box seen for the first time is accepted and remembered in OUT/known_hosts; a box
that later shows another key is refused (a different machine, or one reinstalled: remove its line).
"""
import argparse
import concurrent.futures
import csv
import getpass
import ipaddress
import json
import os
import random
import re
import shlex
import shutil
import socket
import struct
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "usb"))

import usb_report  # noqa: E402

UNIT = "vivesec-matrix-usb-install"
REMOTE_BASE = "/var/tmp/matrix-usb-"
REPORT_BASE = "/var/log/vivesec-matrix-usb/deploy-"
POLL_SECONDS = 5
FOLLOW_HOURS = 12
RECONNECT_MINUTES = 20
# A file this big the box holds in the same size is not sent again (models and images, named by their
# content); the stick's scripts and settings are small and always sent, an edit may keep their size.
KEEP_SENT_FROM = 64 << 20
# Lines of the box's log worth showing on the console; the whole log goes to the file.
CONSOLE = re.compile(r"^(== \[|ERROR|WARNING|MATRIX_INSTALL|loading |\[\d\d:\d\d:\d\d\] "
                     r"(PHASE|ERROR|WARNING|MODEL_DOWNLOAD|MODEL_FETCHED|MODELS_READY|OLLAMA_MODEL|INSTANCE_CHECKS))")
PRINT = threading.Lock()


def say(host, message):
    with PRINT:
        print("%-15s %s" % (host, message), flush=True)


class DeployError(Exception):
    pass


# What an installation leaves on a used stick: never sent to another box (it holds passwords).
STICK_OUTPUT_DIR = re.compile(r"^(logs|[0-9A-F]{4}|nomac-.+)$")
STICK_OUTPUT_FILES = {"passwords.txt", "ai_passwords.txt"}


def stick_output(relative):
    parts = relative.parts
    return parts[0] in STICK_OUTPUT_FILES if len(parts) == 1 else bool(STICK_OUTPUT_DIR.match(parts[0]))


# ---------------------------------------------------------------- the kit

class Kit:
    """The folder pack_usb.py wrote (a zip is unpacked next to it once)."""

    def __init__(self, path, cache):
        path = Path(path)
        if path.suffix.lower() == ".zip":
            target = Path(cache) / path.stem
            # Named by the zip's size and time: a zip packed again under the same name is unpacked again.
            stamp = "%d %d" % (path.stat().st_size, path.stat().st_mtime_ns)
            done = target / ".complete"
            if not done.is_file() or done.read_text().strip() != stamp:
                if target.exists():
                    shutil.rmtree(target)
                with zipfile.ZipFile(path) as archive:
                    archive.extractall(target)
                done.write_text(stamp)
            path = target
        found = sorted(path.rglob("matrix-usb.sh"))
        if not found:
            raise DeployError("%s holds no matrix-usb.sh: give the zip or folder pack_usb.py wrote" % path)
        self.folder = found[0].parent
        kits = sorted(self.folder.glob("matrix-kit-*.tgz"))
        if len(kits) != 1:
            raise DeployError("%s must hold exactly one matrix-kit-<version>.tgz" % self.folder)
        self.label = kits[0].name[len("matrix-kit-"):-len(".tgz")]
        self.files = sorted(p for p in self.folder.rglob("*") if p.is_file() and not stick_output(
            p.relative_to(self.folder)) and p.name != ".complete")
        self.offline = (self.folder / "matrix-offline" / "release.json").is_file()

    def size(self):
        return sum(p.stat().st_size for p in self.files)


# ---------------------------------------------------------------- a box over SSH

class SshBox:
    """One Spark over SSH (paramiko): commands, sudo through stdin, SFTP."""

    def __init__(self, host, user, password, known_hosts, port=22):
        self.host, self.user, self.password, self.port = host, user, password, port
        self.known_hosts = Path(known_hosts)
        self.client = None

    def connect(self):
        try:
            import paramiko
        except ImportError:
            raise DeployError("paramiko is missing on this machine: pip install paramiko")
        client = paramiko.SSHClient()
        if self.known_hosts.is_file():
            client.load_host_keys(str(self.known_hosts))
        # A fresh box is seen for the first time; once remembered, another key is refused.
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(self.host, port=self.port, username=self.user, password=self.password, timeout=20,
                           banner_timeout=30, auth_timeout=30, allow_agent=False, look_for_keys=False)
        except paramiko.BadHostKeyException:
            raise DeployError("%s shows another host key than before: another machine, or reinstalled "
                              "(then remove its line from %s)" % (self.host, self.known_hosts))
        except paramiko.AuthenticationException:
            raise DeployError("sign-in as %s refused (wrong password, or changed already)" % self.user)
        except (OSError, paramiko.SSHException) as e:
            raise DeployError("no SSH connection: %s" % e)
        with PRINT:
            self.known_hosts.parent.mkdir(parents=True, exist_ok=True)
            client.save_host_keys(str(self.known_hosts))
        transport = client.get_transport()
        transport.set_keepalive(30)
        self.client = client
        key = transport.get_remote_server_key()
        return "%s %s" % (key.get_name(), key.get_fingerprint().hex())

    def run(self, command, stdin=None, timeout=600):
        stdin_f, stdout_f, stderr_f = self.client.exec_command(command, timeout=timeout)
        if stdin:
            stdin_f.write(stdin)
            stdin_f.flush()
        stdin_f.channel.shutdown_write()
        out, err = stdout_f.read(), stderr_f.read()
        return stdout_f.channel.recv_exit_status(), out, err

    def remote_size(self, path):
        sftp = self.client.open_sftp()
        try:
            return sftp.stat(path).st_size
        except OSError:
            return None
        finally:
            sftp.close()

    def put(self, local, remote, report=None):
        sftp = self.client.open_sftp()
        try:
            parts = remote.split("/")
            for index in range(2, len(parts)):
                folder = "/".join(parts[:index])
                try:
                    sftp.stat(folder)
                except OSError:
                    sftp.mkdir(folder, 0o700)
            sftp.put(str(local), remote + ".part", callback=report)
            sftp.posix_rename(remote + ".part", remote)
        finally:
            sftp.close()

    def close(self):
        if self.client:
            self.client.close()
            self.client = None


# ---------------------------------------------------------------- one box

def sudo(box, command, stdin=""):
    """`command` as root: the password goes through stdin (sudo -S), never on a command line. A user
    without a password for sudo (NOPASSWD) gets none: it would be read as the command's first line."""
    if getattr(box, "sudo_nopasswd", None) is None:
        box.sudo_nopasswd = box.run("sudo -n true")[0] == 0
    if box.sudo_nopasswd:
        return box.run("sudo -n " + command, stdin=stdin or None)
    return box.run("sudo -S -p '' " + command, stdin=box.password + "\n" + stdin)


def facts_of(box):
    code, out, _ = box.run(
        "echo arch=$(uname -m); test -f /etc/dgx-release && echo dgx=yes; echo host=$(hostname); "
        "test -f /opt/vivesec-matrix-kit/KIT.json && echo installed=$(python3 -c "
        "'import json; print(json.load(open(\"/opt/vivesec-matrix-kit/KIT.json\")).get(\"label\", \"?\"))' "
        "2>/dev/null || echo '?')")
    facts = dict(line.split("=", 1) for line in out.decode("utf-8", "replace").splitlines() if "=" in line)
    return {"arch": facts.get("arch", ""), "dgx": facts.get("dgx") == "yes", "hostname": facts.get("host", ""),
            "installed": facts.get("installed") or None}


def upload(box, kit, remote, host):
    sent = 0
    for path in kit.files:
        target = remote + "/" + path.relative_to(kit.folder).as_posix()
        size = path.stat().st_size
        if size >= KEEP_SENT_FROM and box.remote_size(target) == size:
            continue  # sent by an earlier run (models and images are named by their content)
        if size > 256 << 20:
            say(host, "upload %s (%d MB)" % (path.name, size >> 20))
        box.put(path, target)
        sent += size
    return sent


def follow(box, connect, log_path, report_dir, host, poll=POLL_SECONDS, hours=FOLLOW_HOURS):
    """The box's install.log into `log_path` until the unit ends; reconnects when the connection breaks."""
    offset, deadline, broken = 0, time.time() + hours * 3600, None
    remote_log = report_dir + "/install.log"
    with open(log_path, "ab") as local:
        while time.time() < deadline:
            try:
                code, out, _ = sudo(box, "sh -c %s" % shlex.quote(
                    "systemctl is-active %s; echo @@; tail -c +%d %s 2>/dev/null" % (UNIT, offset + 1, remote_log)))
                broken = None
            except Exception as e:  # paramiko raises several kinds when the line drops
                broken = broken or time.time()
                if time.time() - broken > RECONNECT_MINUTES * 60:
                    raise DeployError("the connection is gone for %d minutes (the installation may still run: "
                                      "deploy again to see it)" % RECONNECT_MINUTES)
                say(host, "connection lost (%s); retrying" % (str(e) or e.__class__.__name__))
                time.sleep(poll * 3)
                try:
                    box.close()
                    connect()
                except DeployError:
                    pass
                continue
            state, _, data = out.partition(b"@@\n")
            if data:
                local.write(data)
                local.flush()
                offset += len(data)
                for line in data.decode("utf-8", "replace").splitlines():
                    if CONSOLE.match(line):
                        say(host, line.strip()[:150])
            if state.strip() not in (b"active", b"activating"):
                return
            time.sleep(poll)
    raise DeployError("the installation still runs after %d hours" % hours)


def fetch_report(box, report_dir, folder):
    files = {}
    for name in ("result.json", "RESULT.txt", "installer.log", "install.log"):
        code, out, _ = sudo(box, "cat %s" % shlex.quote(report_dir + "/" + name))
        if code == 0:
            (folder / name).write_bytes(out)
            files[name] = out
    try:
        return json.loads(files["result.json"].decode("utf-8"))
    except (KeyError, ValueError):
        return None


def append_password(out_dir, row):
    path = Path(out_dir) / "passwords.csv"
    new = not path.is_file()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with PRINT, os.fdopen(fd, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(("time", "host", "hostname", "user", "password", "state"))
        writer.writerow(row)


def rotate_password(box, report, folder, out_dir, host, reconnect):
    """The new password is kept on this laptop (report, passwords.csv) before it is set; then it is checked."""
    user = box.user
    password = usb_report.new_password()
    hostname = report["box"].get("hostname", "")
    report["os_user"] = {"name": user, "password_changed": False, "password": password,
                         "note": "set by deploy.py; check pending"}
    usb_report.write(folder, report)
    append_password(out_dir, (time.strftime("%Y-%m-%d %H:%M:%S"), host, hostname, user, password, "pending"))
    code, _, err = sudo(box, "chpasswd", "%s:%s\n" % (user, password))
    if code:
        report["os_user"].update(password=None, note="chpasswd failed: %s" % err.decode("utf-8", "replace").strip())
        append_password(out_dir, (time.strftime("%Y-%m-%d %H:%M:%S"), host, hostname, user, "", "not set"))
        usb_report.write(folder, report)
        return False
    box.password = password  # sudo asks for the new one from now on
    verified = reconnect(password)
    report["os_user"].update(password_changed=True, note="signed in with it" if verified else
                             "set, but signing in with it failed: check it")
    append_password(out_dir, (time.strftime("%Y-%m-%d %H:%M:%S"), host, hostname, user, password,
                              "set and checked" if verified else "set, check failed"))
    usb_report.write(folder, report)
    return True


def deploy(box, kit, options, out_dir, connect=None, reconnect=None):
    """One box, start to end. Returns its summary row; the details are in its folder."""
    host = box.host
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = Path(out_dir) / ("%s-%s" % (host, stamp))
    folder.mkdir(parents=True, exist_ok=True)
    connect = connect or box.connect
    summary = {"host": host, "hostname": "", "result": "failed", "version": kit.label, "previous": "",
               "minutes": 0, "os_password": "unchanged", "folder": str(folder), "note": ""}
    started = time.time()
    meta = {"host": host, "kit": kit.label, "offline": kit.offline, "started": stamp}
    try:
        meta["host_key"] = connect()
        facts = facts_of(box)
        summary.update(hostname=facts["hostname"], previous=facts["installed"] or "")
        if facts["arch"] != "aarch64" or not facts["dgx"]:
            raise DeployError("not a DGX Spark (arch %s, /etc/dgx-release %s)"
                              % (facts["arch"] or "?", "present" if facts["dgx"] else "missing"))
        remote = REMOTE_BASE + kit.label
        code, out, _ = sudo(box, "systemctl is-active %s" % UNIT)
        if out.strip() in (b"active", b"activating"):
            # An installation started earlier (this laptop stopped following it): follow it again.
            code, out, _ = sudo(box, "sh -c %s" % shlex.quote("ls -1d %s* 2>/dev/null | tail -1" % REPORT_BASE))
            report_dir = out.decode("utf-8", "replace").strip()
            if not report_dir:
                raise DeployError("an installation runs on this box already, without a report folder")
            say(host, "an installation runs already: following it (%s)" % report_dir)
            meta["attached"] = report_dir
            summary["previous"] = ""
        else:
            if facts["installed"] and not options.overwrite:
                summary.update(result="skipped",
                               note="Matrix AI %s is installed: --overwrite replaces it" % facts["installed"])
                say(host, summary["note"])
                return summary
            say(host, "%s: uploading the kit (%d MB, what the box lacks)" % (facts["hostname"], kit.size() >> 20))
            meta["uploaded_mb"] = upload(box, kit, remote, host) >> 20
            report_dir = REPORT_BASE + stamp
            command = ["systemd-run", "--unit", UNIT, "--collect", "--description",
                       "Matrix AI installation (deploy.py)", "bash", remote + "/matrix-usb.sh", "install",
                       "--keep-os-password", "--report-dir", report_dir]
            if options.overwrite:
                command.append("--yes")
            code, _, err = sudo(box, " ".join(shlex.quote(part) for part in command))
            if code:
                raise DeployError("the installation did not start: %s" % err.decode("utf-8", "replace").strip())
            say(host, "installation started (%s); log: %s" % (UNIT, folder / "install.log"))
        follow(box, connect, folder / "install.log", report_dir, host)
        report = fetch_report(box, report_dir, folder)
        if report is None:
            raise DeployError("the installation ended without a report (see install.log)")
        summary["result"] = report["result"]
        if report["result"] != "ok":
            summary["note"] = "failed at: %s" % report.get("failed_step")
        else:
            if not options.keep_upload:
                sudo(box, "rm -rf %s" % shlex.quote(remote))
            if not options.keep_os_password and rotate_password(box, report, folder, out_dir, host,
                                                                reconnect or (lambda password: False)):
                summary["os_password"] = "changed"
                if not report["os_user"]["note"].startswith("signed in"):
                    summary["note"] = report["os_user"]["note"]
    except DeployError as e:
        summary["note"] = str(e)
        say(host, "ERROR %s" % e)
    finally:
        summary["minutes"] = round((time.time() - started) / 60, 1)
        meta.update(summary=summary, finished=time.strftime("%Y%m%d-%H%M%S"))
        (folder / "deploy.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        box.close()
    say(host, "%s%s" % (summary["result"].upper(), " - %s" % summary["note"] if summary["note"] else ""))
    return summary


# ---------------------------------------------------------------- discovery

def mdns_name(ip, timeout=1.5):
    """The box's own name over mDNS (spark-xxxx.local, aitopatom-xxxx.local), None when it does not answer."""
    name = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    query = struct.pack(">HHHHHH", random.randint(0, 65535), 0, 1, 0, 0, 0) + b"".join(
        bytes([len(part)]) + part.encode() for part in name.split(".")) + b"\0" + struct.pack(">HH", 12, 0x8001)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(query, (ip, 5353))
        data, _ = sock.recvfrom(2048)
        return ptr_answer(data)
    except (OSError, IndexError, struct.error):
        return None
    finally:
        sock.close()


def ptr_answer(data):
    def read(offset):
        labels = []
        while True:
            size = data[offset]
            if size == 0:
                return ".".join(labels), offset + 1
            if size >= 0xC0:
                labels.append(read(((size & 0x3F) << 8) | data[offset + 1])[0])
                return ".".join(labels), offset + 2
            labels.append(data[offset + 1:offset + 1 + size].decode("utf-8", "replace"))
            offset += 1 + size
    questions, answers = struct.unpack(">HH", data[4:8])
    offset = 12
    for _ in range(questions):
        offset = read(offset)[1] + 4
    for _ in range(answers):
        offset = read(offset)[1]
        kind, _, _, length = struct.unpack(">HHIH", data[offset:offset + 10])
        offset += 10
        if kind == 12:
            return read(offset)[0]
        offset += length
    return None


def probe(ip, ports=(22, 80, 443)):
    found = {"ip": ip, "ssh": None, "ports": []}
    for port in ports:
        sock = socket.socket()
        sock.settimeout(0.8)
        try:
            sock.connect((ip, port))
            found["ports"].append(port)
            if port == 22:
                sock.settimeout(2)
                try:
                    found["ssh"] = sock.recv(100).decode("utf-8", "replace").strip()
                except OSError:
                    found["ssh"] = ""
        except OSError:
            if port == 22:
                return None
        finally:
            sock.close()
    found["name"] = mdns_name(ip)
    return found


def local_subnet():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))  # no packet is sent: only the route is looked up
        return str(ipaddress.ip_network(sock.getsockname()[0] + "/24", strict=False))
    finally:
        sock.close()


def likely_spark(entry):
    """Ubuntu 24.04 (DGX OS 7) over SSH, or a Spark-like mDNS name."""
    name = (entry.get("name") or "").lower()
    return "Ubuntu-3ubuntu13" in (entry.get("ssh") or "") or name.startswith(("spark", "aitopatom", "gx10", "dgx"))


def discover(subnet, user=None, password=None, known_hosts=None):
    network = ipaddress.ip_network(subnet, strict=False)
    if network.num_addresses > 1024:
        raise DeployError("%s is larger than a /22: name a smaller network" % subnet)
    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        found = [entry for entry in pool.map(probe, [str(ip) for ip in network.hosts()]) if entry]
    for entry in found:
        entry["spark"] = likely_spark(entry)
        if user and entry["spark"]:
            box = SshBox(entry["ip"], user, password, known_hosts)
            try:
                box.connect()
                facts = facts_of(box)
                entry.update(dgx=facts["dgx"], installed=facts["installed"] or "-", hostname=facts["hostname"])
            except DeployError as e:
                entry["installed"] = "(%s)" % e
            finally:
                box.close()
    return found


def discover_table(found):
    rows = ["%-15s %-28s %-5s %-9s %s" % ("IP", "name (mDNS)", "Spark", "web", "SSH / installed")]
    for entry in sorted(found, key=lambda e: ipaddress.ip_address(e["ip"])):
        web = ",".join(str(port) for port in entry["ports"] if port != 22) or "-"
        detail = entry.get("installed") or (entry.get("ssh") or "").replace("SSH-2.0-", "")
        rows.append("%-15s %-28s %-5s %-9s %s" % (entry["ip"], entry.get("name") or "-",
                                                  "yes" if entry["spark"] else "", web, detail))
    return "\n".join(rows)


# ---------------------------------------------------------------- main

def factory_password(path=None):
    """From --password-file (its first line), MATRIX_DEPLOY_PASSWORD, or asked once."""
    if path:
        try:
            password = Path(path).read_text(encoding="utf-8").splitlines()[0].strip()
        except (OSError, IndexError):
            raise DeployError("%s holds no password" % path)
        if not password:
            raise DeployError("%s holds no password" % path)
        return password
    password = os.environ.get("MATRIX_DEPLOY_PASSWORD")
    return password if password else getpass.getpass("Password of the factory user: ")


def write_summary(out_dir, rows):
    path = Path(out_dir) / ("summary-%s.csv" % time.strftime("%Y%m%d-%H%M%S"))
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("host", "hostname", "result", "version", "previous", "minutes",
                                                    "os_password", "note", "folder"))
        writer.writeheader()
        writer.writerows(rows)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("discover", help="list the boxes on the network (changes nothing)")
    find.add_argument("--subnet", help="e.g. 192.168.0.0/24 (default: this laptop's /24)")
    find.add_argument("--user", help="sign in as this user to show the installed version")
    find.add_argument("--password-file", help="the factory password in a file (first line)")
    find.add_argument("--out", default="deployments")
    run = sub.add_parser("install", help="install on the boxes named")
    run.add_argument("hosts", nargs="+", metavar="HOST")
    run.add_argument("--kit", required=True, help="the zip or folder pack_usb.py wrote")
    run.add_argument("--user", required=True, help="the factory user of the fresh boxes")
    run.add_argument("--password-file", help="the factory password in a file (first line); "
                                             "else MATRIX_DEPLOY_PASSWORD, else asked")
    run.add_argument("--overwrite", action="store_true", help="replace an installed version")
    run.add_argument("--keep-os-password", action="store_true", help="leave the user's password as it is")
    run.add_argument("--keep-upload", action="store_true", help="leave the uploaded kit on the box")
    run.add_argument("--parallel", type=int, default=4)
    run.add_argument("--out", default="deployments", help="where the logs, reports and passwords go")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    known_hosts = out_dir / "known_hosts"
    try:
        if args.command == "discover":
            password = factory_password(args.password_file) if args.user else None
            subnet = args.subnet or local_subnet()
            print("searching %s ..." % subnet, flush=True)
            print(discover_table(discover(subnet, args.user, password, known_hosts)))
            return 0
        kit = Kit(args.kit, out_dir / ".kits")
        password = factory_password(args.password_file)
    except DeployError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    print("kit %s (%s, %d MB) -> %s" % (kit.label, "offline" if kit.offline else "online", kit.size() >> 20,
                                       ", ".join(args.hosts)), flush=True)

    def one(host):
        box = SshBox(host, args.user, password, known_hosts)

        def reconnect(new_password):
            check = SshBox(host, args.user, new_password, known_hosts)
            try:
                check.connect()
                return check.run("true")[0] == 0
            except DeployError:
                return False
            finally:
                check.close()
        return deploy(box, kit, args, out_dir, reconnect=reconnect)

    with concurrent.futures.ThreadPoolExecutor(max(1, args.parallel)) as pool:
        rows = list(pool.map(one, args.hosts))
    path = write_summary(out_dir, rows)
    print()
    print("%-15s %-22s %-8s %-12s %-10s %s" % ("host", "hostname", "result", "version", "password", "note"))
    for row in rows:
        print("%-15s %-22s %-8s %-12s %-10s %s" % (row["host"], row["hostname"][:22], row["result"], row["version"],
                                                   row["os_password"], row["note"][:70]))
    print("\nsummary: %s; new passwords: %s" % (path, out_dir / "passwords.csv"))
    return 0 if all(row["result"] in ("ok", "skipped") for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
