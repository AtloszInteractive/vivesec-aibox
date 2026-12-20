import csv
import io
import json
import struct
import sys
import tempfile
import time
import unittest
import zipfile
from argparse import Namespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "usb"))

import deploy  # noqa: E402
import usb_report  # noqa: E402

FACTS = {"hostname": "aitopatom-5b14", "addresses": ["192.168.0.223"], "product": "GIGABYTE AI TOP ATOM",
         "serial": "", "dgx_os": "7.2.3"}


def box_report(result="ok"):
    args = Namespace(dir="", result=result, step="models", started=time.time() - 60, kit="26.12.1.1", previous="",
                     mode="online", models="download", log="/var/log/x/install.log", admin_file="", os_user="",
                     os_password_state="unchanged", os_note="--keep-os-password")
    with mock.patch.object(usb_report, "installed_version", return_value="26.12.1.1"):
        return usb_report.build(args, FACTS, "")


class FakeBox:
    """A Spark as deploy.py sees it over SSH."""

    def __init__(self, test, installed=None, arch="aarch64", result="ok", nopasswd=False, chpasswd_code=0):
        self.test, self.host, self.user, self.password = test, "192.168.0.223", "vvs", "factory"
        self.installed, self.arch, self.result, self.nopasswd = installed, arch, result, nopasswd
        self.chpasswd_code = chpasswd_code
        self.commands, self.files, self.polls, self.log = [], {}, 0, b""
        self.passwords_seen_before_chpasswd = None
        self.closed = 0

    def connect(self):
        return "ssh-ed25519 ab12"

    def close(self):
        self.closed += 1

    def remote_size(self, path):
        return self.files.get(path)

    def put(self, local, remote):
        self.commands.append(("put", remote, None))
        self.files[remote] = Path(local).stat().st_size

    def run(self, command, stdin=None, timeout=600):
        self.commands.append(("run", command, stdin))
        if command == "sudo -n true":
            return (0 if self.nopasswd else 1), b"", b""
        if command.startswith("echo arch="):
            out = "arch=%s\n%shost=aitopatom-5b14\n" % (self.arch, "dgx=yes\n")
            if self.installed:
                out += "installed=%s\n" % self.installed
            return 0, out.encode(), b""
        if "systemd-run" in command:
            return 0, b"", b""
        if "tail -c +" in command:
            self.polls += 1
            chunk = {1: b"== [10:00:00] the stick\n", 2: b"== [10:00:05] models\n"}.get(self.polls, b"MATRIX_INSTALLED\n")
            self.log += chunk
            return 0, (b"active\n@@\n" if self.polls < 3 else b"inactive\n@@\n") + chunk, b""
        if "systemctl is-active" in command:
            return 3, b"inactive\n", b""
        if " cat " in command:
            name = command.rsplit("/", 1)[1].strip("'")
            if name == "result.json":
                return 0, json.dumps(box_report(self.result)).encode(), b""
            if name == "install.log":
                return 0, self.log, b""
            return 0, ("%s of the box\n" % name).encode(), b""
        if "chpasswd" in command:
            path = Path(self.test.out) / "passwords.csv"
            self.passwords_seen_before_chpasswd = path.read_text(encoding="utf-8") if path.is_file() else ""
            return self.chpasswd_code, b"", b"" if self.chpasswd_code == 0 else b"chpasswd: bad"
        return 0, b"", b""

    def ran(self, fragment):
        return [command for kind, command, _ in self.commands if kind == "run" and fragment in command]


class DeployTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.out = base / "deployments"
        self.out.mkdir()
        folder = base / "matrix-usb-26.12.1.1"
        folder.mkdir()
        for name in ("matrix-usb.sh", "usb_report.py", "matrix.conf"):
            (folder / name).write_text("# %s\n" % name)
        (folder / "matrix-kit-26.12.1.1.tgz").write_bytes(b"kit" * 100)
        (folder / "logs").mkdir()
        (folder / "logs" / "old.log").write_text("not sent")
        # A stick that installed boxes already: its passwords and box folders stay off other boxes.
        (folder / "5BD3").mkdir()
        (folder / "5BD3" / "RESULT.txt").write_text("not sent")
        for name in ("passwords.txt", "ai_passwords.txt"):
            (folder / name).write_text("not sent")
        self.folder = folder
        self.kit = deploy.Kit(folder, base / ".kits")
        self.sleep = mock.patch.object(deploy.time, "sleep")
        self.sleep.start()
        self.quiet = mock.patch.object(deploy, "say")
        self.quiet.start()

    def tearDown(self):
        self.sleep.stop()
        self.quiet.stop()
        self.tmp.cleanup()

    def options(self, **values):
        return Namespace(**dict(dict(overwrite=False, keep_os_password=False, keep_upload=False), **values))

    def test_a_broken_connection_is_picked_up_again_where_the_log_stood(self):
        box = FakeBox(self)
        real_run, drops = box.run, [1]

        def flaky(command, stdin=None, timeout=600):
            if "tail -c +" in command and box.polls == 1 and drops:
                drops.pop()
                raise EOFError("connection reset")
            return real_run(command, stdin, timeout)
        box.run = flaky
        reconnects = []
        log = Path(self.tmp.name) / "follow.log"
        deploy.follow(box, lambda: reconnects.append(1), log, "/var/log/x", "h")
        self.assertEqual(reconnects, [1])
        self.assertEqual(log.read_bytes(), b"== [10:00:00] the stick\n== [10:00:05] models\nMATRIX_INSTALLED\n")
        offsets = [command.split("tail -c +")[1].split()[0] for command in box.ran("tail -c +")]
        self.assertEqual(offsets, ["1", "25", "46"])  # after the drop it asks again from the same byte

    def test_a_running_installation_is_followed_again_not_started_twice(self):
        box = FakeBox(self, installed="26.12.1.1")  # the kit is in place halfway through
        real_run = box.run

        def running(command, stdin=None, timeout=600):
            if command.endswith("systemctl is-active vivesec-matrix-usb-install"):
                box.commands.append(("run", command, stdin))
                return 0, b"active\n", b""
            if "ls -1d" in command:
                box.commands.append(("run", command, stdin))
                return 0, b"/var/log/vivesec-matrix-usb/deploy-20261130-213059\n", b""
            return real_run(command, stdin, timeout)
        box.run = running
        row = deploy.deploy(box, self.kit, self.options(), self.out, reconnect=lambda p: True)
        self.assertEqual(row["result"], "ok")
        self.assertEqual((box.ran("systemd-run"), [c for c in box.commands if c[0] == "put"]), ([], []))
        self.assertTrue(any("deploy-20261130-213059/install.log" in c for c in box.ran("tail -c +")))

    def test_a_fresh_box_is_installed_and_gets_a_new_password_kept_here_first(self):
        box = FakeBox(self)
        checked = []
        row = deploy.deploy(box, self.kit, self.options(), self.out,
                            reconnect=lambda password: checked.append(password) or True)
        self.assertEqual((row["result"], row["os_password"], row["note"]), ("ok", "changed", ""))
        started = box.ran("systemd-run")[0]
        self.assertIn("--keep-os-password", started)
        self.assertNotIn("--yes", started)
        new = checked[0]
        self.assertIn(new, box.passwords_seen_before_chpasswd)  # on this laptop before it was set
        chpasswd = [stdin for kind, command, stdin in box.commands if "chpasswd" in command][0]
        self.assertEqual(chpasswd, "factory\nvvs:%s\n" % new)  # sudo's password, then chpasswd's line
        self.assertEqual(box.password, new)
        folder = Path(row["folder"])
        self.assertIn("ÚJ JELSZÓ: %s" % new, (folder / "RESULT.txt").read_text(encoding="utf-8"))
        self.assertIn(b"== [10:00:05] models", (folder / "install.log").read_bytes())
        states = [r["state"] for r in csv.DictReader(io.StringIO((self.out / "passwords.csv").read_text("utf-8")))]
        self.assertEqual(states, ["pending", "set and checked"])
        # The upload went away before the password changed; logs/ of the stick was not sent.
        commands = [command for _, command, _ in box.commands]
        self.assertLess(next(i for i, c in enumerate(commands) if "rm -rf" in c),
                        next(i for i, c in enumerate(commands) if "chpasswd" in c))
        self.assertFalse(any("logs/" in remote for kind, remote, _ in box.commands if kind == "put"))

    def test_an_installed_box_is_left_alone_without_overwrite(self):
        box = FakeBox(self, installed="26.11.1.1")
        row = deploy.deploy(box, self.kit, self.options(), self.out)
        self.assertEqual(row["result"], "skipped")
        self.assertEqual((box.ran("systemd-run"), [c for c in box.commands if c[0] == "put"]), ([], []))
        box = FakeBox(self, installed="26.11.1.1")
        row = deploy.deploy(box, self.kit, self.options(overwrite=True), self.out, reconnect=lambda p: True)
        self.assertEqual(row["result"], "ok")
        self.assertIn("--yes", box.ran("systemd-run")[0])

    def test_a_failed_installation_keeps_the_password_and_the_upload(self):
        box = FakeBox(self, result="failed")
        row = deploy.deploy(box, self.kit, self.options(), self.out)
        self.assertEqual((row["result"], row["os_password"]), ("failed", "unchanged"))
        self.assertEqual((box.ran("chpasswd"), box.ran("rm -rf")), ([], []))
        self.assertFalse((self.out / "passwords.csv").exists())

    def test_what_is_not_a_spark_is_not_touched(self):
        box = FakeBox(self, arch="x86_64")
        row = deploy.deploy(box, self.kit, self.options(), self.out)
        self.assertEqual(row["result"], "failed")
        self.assertIn("not a DGX Spark", row["note"])
        self.assertEqual(box.ran("systemd-run"), [])

    def test_passwordless_sudo_gets_no_password_line_and_a_failed_chpasswd_is_reported(self):
        box = FakeBox(self, nopasswd=True, chpasswd_code=1)
        row = deploy.deploy(box, self.kit, self.options(), self.out, reconnect=lambda p: True)
        chpasswd = [stdin for kind, command, stdin in box.commands if "chpasswd" in command][0]
        self.assertFalse(chpasswd.startswith("factory"))
        self.assertEqual((row["result"], row["os_password"]), ("ok", "unchanged"))
        self.assertEqual(box.password, "factory")

    def test_a_second_upload_sends_the_small_files_again_and_keeps_the_big_ones(self):
        box = FakeBox(self)
        sent = deploy.upload(box, self.kit, "/var/tmp/matrix-usb-26.12.1.1", "h")
        self.assertEqual(sent, self.kit.size())
        big = (self.folder / "matrix-kit-26.12.1.1.tgz").stat().st_size
        self.assertEqual(deploy.upload(box, self.kit, "/var/tmp/matrix-usb-26.12.1.1", "h"), self.kit.size())
        with mock.patch.object(deploy, "KEEP_SENT_FROM", big):
            self.assertEqual(deploy.upload(box, self.kit, "/var/tmp/matrix-usb-26.12.1.1", "h"),
                             self.kit.size() - big)

    def test_a_zip_is_unpacked_once(self):
        archive = Path(self.tmp.name) / "matrix-usb-26.12.1.1.zip"

        def pack(script):
            (self.folder / "matrix-usb.sh").write_text(script)
            with zipfile.ZipFile(archive, "w") as handle:
                for path in self.folder.rglob("*"):
                    handle.write(path, "matrix-usb-26.12.1.1/" + path.relative_to(self.folder).as_posix())
            return deploy.Kit(archive, Path(self.tmp.name) / "cache")
        kit = pack("# one\n")
        self.assertEqual((kit.label, kit.offline), ("26.12.1.1", False))
        self.assertEqual(sorted(p.name for p in kit.files),
                         ["matrix-kit-26.12.1.1.tgz", "matrix-usb.sh", "matrix.conf", "usb_report.py"])
        with mock.patch.object(deploy.zipfile, "ZipFile", side_effect=AssertionError("unpacked again")):
            deploy.Kit(archive, Path(self.tmp.name) / "cache")
        kit = pack("# two\n")  # packed again under the same name, the same size: unpacked again
        self.assertEqual((kit.folder / "matrix-usb.sh").read_text(), "# two\n")

    def test_discovery_reads_mdns_answers_and_names_sparks(self):
        name = b"\x0e" + b"aitopatom-5b14" + b"\x05local\x00"
        question = b"".join(bytes([len(p)]) + p.encode() for p in "223.0.168.192.in-addr.arpa".split(".")) + b"\0"
        packet = (struct.pack(">HHHHHH", 0, 0x8400, 1, 1, 0, 0) + question + struct.pack(">HH", 12, 1)
                  + b"\xc0\x0c" + struct.pack(">HHIH", 12, 1, 120, len(name)) + name)
        self.assertEqual(deploy.ptr_answer(packet), "aitopatom-5b14.local")
        spark = {"ip": "192.168.0.223", "ssh": "SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13.20", "ports": [22],
                 "name": "aitopatom-5b14.local"}
        jetson = {"ip": "192.168.0.181", "ssh": "SSH-2.0-OpenSSH_8.2p1 Ubuntu-4ubuntu0.7", "ports": [22, 80, 443],
                  "name": "vivesec-aibox.local"}
        self.assertEqual((deploy.likely_spark(spark), deploy.likely_spark(jetson)), (True, False))
        spark["spark"], jetson["spark"] = True, False
        table = deploy.discover_table([spark, jetson])
        self.assertLess(table.index("192.168.0.181"), table.index("192.168.0.223"))
        self.assertIn("aitopatom-5b14.local", table)


if __name__ == "__main__":
    unittest.main()
