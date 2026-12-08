"""clamav_deploy.py: settings, the container recipe and the EICAR check."""
import socket
import struct
import threading
import unittest
from unittest import mock

import clamav_deploy


class FakeClamd:
    def __init__(self, find=True):
        self.find = find
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                data = b""
                while not data.endswith(b"\0\0\0\0") and not data.endswith(b"PING\0"):
                    part = conn.recv(65536)
                    if not part:
                        break
                    data += part
                if data.endswith(b"PING\0"):
                    conn.sendall(b"PONG\0")
                elif self.find and b"EICAR-STANDARD" in data:
                    conn.sendall(b"stream: Eicar-Signature FOUND\0")
                else:
                    conn.sendall(b"stream: OK\0")

    def close(self):
        self.sock.close()


class SettingsTest(unittest.TestCase):
    def test_an_image_of_the_same_name_is_no_container(self):
        # A fresh box has the vivesec-clamav image but no container yet.
        def docker(*args):
            if args[:2] == ("docker", "inspect"):
                return '[{"Id": "sha256:1", "RepoTags": ["vivesec-clamav:latest"]}]'
            raise RuntimeError("Error: No such container: " + args[-1])

        with mock.patch.object(clamav_deploy, "command", docker):
            self.assertIsNone(clamav_deploy.inspect(clamav_deploy.CONTAINER))

    def test_defaults(self):
        config = clamav_deploy.settings({})
        self.assertEqual(config, {"image": "clamav/clamav-debian:1.4", "port": 3310,
                                  "max_mb": 300, "memory": "3g", "freshclam": False,
                                  "db_dir": "/var/lib/aibox/clamav"})

    def test_invalid_values_stop(self):
        for env in ({"AIBOX_CLAMAV_PORT": "0"}, {"AIBOX_CLAMAV_PORT": "x"},
                    {"AIBOX_CLAMAV_MAX_MB": "0"}, {"AIBOX_CLAMAV_MEMORY": "lots"},
                    {"AIBOX_CLAMAV_FRESHCLAM": "maybe"}, {"AIBOX_CLAMAV_DB_DIR": "clamav"},
                    {"AIBOX_CLAMAV_DB_DIR": "/var/../etc"}, {"AIBOX_CLAMAV_DB_DIR": "/clamav"}):
            with self.assertRaises(SystemExit, msg=env):
                clamav_deploy.settings(env)


class RecipeTest(unittest.TestCase):
    def test_loopback_only_limits_and_hardening(self):
        args = clamav_deploy.run_args(clamav_deploy.settings({"AIBOX_CLAMAV_MAX_MB": "300"}))
        joined = " ".join(args)
        self.assertIn("-p 127.0.0.1:3310:3310", joined)
        self.assertNotIn("--network host", joined)
        self.assertIn("--cap-drop ALL", joined)
        self.assertIn("no-new-privileges", joined)
        for setting in ("StreamMaxLength=300M", "MaxFileSize=300M", "MaxScanSize=1200M",
                        "AlertExceedsMax=yes"):
            self.assertIn("CLAMD_CONF_" + setting, joined)
        self.assertIn("CLAMAV_NO_FRESHCLAMD=true", joined)
        # uploads are written to clamd's temporary directory: memory only
        self.assertIn("--tmpfs /tmp:rw,nosuid,nodev,mode=1777,size=600m", joined)
        self.assertIn("CLAMD_CONF_TemporaryDirectory=/tmp", joined)
        self.assertIn("-v /var/lib/aibox/clamav:/var/lib/clamav", joined)
        self.assertEqual(args[-1], "clamav/clamav-debian:1.4")
        online = clamav_deploy.run_args(clamav_deploy.settings({"AIBOX_CLAMAV_FRESHCLAM": "on"}))
        self.assertNotIn("CLAMAV_NO_FRESHCLAMD=true", " ".join(online))


SIGTOOL = """== daily.cvd
File: /d/daily.cvd
Build time: 12 Nov 2026 08:21 +0000
Version: 28182
Signatures: 2075123
Functionality level: 90
Builder: raynman
MD5: 0123
Digital signature: abc
Verification OK.
Contents:daily.info
== main.cvd
File: /d/main.cvd
Build time: 16 Dec 2025 23:18 +0000
Version: 63
Verification FAILED.
Contents:main.info
== bytecode.cvd
ERROR: Can't open file
Contents:
"""


class DefinitionsTest(unittest.TestCase):
    def test_parse_sigtool(self):
        info = clamav_deploy.parse_sigtool(SIGTOOL)
        self.assertEqual(info["daily.cvd"], {"version": 28182, "build": "12 Nov 2026 08:21 +0000",
                                             "signed": True, "content": "daily.info"})
        self.assertEqual((info["main.cvd"]["version"], info["main.cvd"]["signed"]), (63, False))
        self.assertEqual(info["bytecode.cvd"], {"version": None, "build": None, "signed": False,
                                                "content": None})

    def test_plan_only_signed_and_newer(self):
        signed = lambda v, c="daily.info": {"version": v, "build": "x", "signed": True, "content": c}  # noqa: E731
        current = {"daily": signed(28181), "main": signed(63, "main.info")}
        self.assertEqual(clamav_deploy.plan_update({"daily.cvd": signed(28182), "main.cvd": signed(63, "main.info")},
                                                   current), ["daily.cvd"])
        self.assertEqual(clamav_deploy.plan_update({"bytecode.cvd": signed(339, "bytecode.info")}, current),
                         ["bytecode.cvd"])
        with self.assertRaises(SystemExit):
            clamav_deploy.plan_update({"daily.cvd": signed(28180)}, current)
        self.assertEqual(clamav_deploy.plan_update({"daily.cvd": signed(28180)}, current, allow_older=True),
                         ["daily.cvd"])
        for bad in ({"version": 28190, "build": "x", "signed": False, "content": "main.info"},
                    {"version": None, "build": None, "signed": True, "content": "main.info"}):
            with self.assertRaises(SystemExit):
                clamav_deploy.plan_update({"daily.cvd": signed(28190), "main.cvd": bad}, current)

    def test_a_signed_file_under_another_database_name_is_refused(self):
        # bytecode.cvd (version 339) renamed main.cvd (63) would look newer and replace main.
        current = {"main": {"version": 63, "build": "x", "signed": True, "content": "main.info"}}
        for content in ("bytecode.info", None):
            renamed = {"main.cvd": {"version": 339, "build": "x", "signed": True, "content": content}}
            with self.assertRaises(SystemExit):
                clamav_deploy.plan_update(renamed, current)

    def test_skip_older_leaves_out_what_is_older(self):
        signed = lambda v, c: {"version": v, "build": "x", "signed": True, "content": c}  # noqa: E731
        current = {"daily": signed(28210, "daily.info"), "main": signed(62, "main.info")}
        new = {"daily.cvd": signed(28203, "daily.info"), "main.cvd": signed(63, "main.info")}
        self.assertEqual(clamav_deploy.plan_update(new, current, skip_older=True), ["main.cvd"])

    def test_sig_info_checks_the_archive_without_network(self):
        self.assertIn("tail -c +513", clamav_deploy.SIG_INFO)
        self.assertIn("tar -tzf -", clamav_deploy.SIG_INFO)
        calls = []
        with mock.patch.object(clamav_deploy, "command", lambda *a: calls.append(a) or ""):
            clamav_deploy.sig_info(clamav_deploy.settings({}), "/tmp/x", ["daily.cvd"])
        self.assertEqual(calls[0][calls[0].index("--network") + 1], "none")
        self.assertIn("/tmp/x:/d:ro", calls[0])

    def test_swap_script_keeps_the_previous_files(self):
        self.assertIn("/db/.prev", clamav_deploy.SWAP)
        self.assertIn('rm -f "/db/$b.cld"', clamav_deploy.SWAP)
        self.assertIn("cp -p /db/.prev/* /db/", clamav_deploy.UNDO)


class RefreshFromImageTest(unittest.TestCase):
    """A redeploy (a new release's image) brings the image's newer definitions, never older ones."""

    def run_refresh(self, image, current, seeded=False):
        scripts = []

        def helper(config, script, mounts, args=(), network="none"):
            scripts.append((script, list(args)))
            return "SEEDED" if seeded and "SEEDED" in script else ""

        config = clamav_deploy.settings({"AIBOX_CLAMAV_DB_DIR": "/var/lib/x/clamav"})
        with mock.patch.object(clamav_deploy, "helper", helper), \
                mock.patch.object(clamav_deploy, "sig_info", lambda c, d, names: image), \
                mock.patch.object(clamav_deploy, "installed_info", lambda c: current), \
                mock.patch.object(clamav_deploy.os.path, "isfile", lambda p: True):
            plan = clamav_deploy.refresh_db(config)
        return plan, scripts

    def signed(self, version, content):
        return {"version": version, "build": "x", "signed": True, "content": content}

    def test_newer_image_files_are_swapped_in_and_the_copy_removed(self):
        image = {"daily.cvd": self.signed(28203, "daily.info"), "main.cvd": self.signed(63, "main.info"),
                 "bytecode.cvd": self.signed(339, "bytecode.info")}
        current = {"daily": self.signed(28188, "daily.info"), "main": self.signed(63, "main.info"),
                   "bytecode": self.signed(339, "bytecode.info")}
        plan, scripts = self.run_refresh(image, current)
        self.assertEqual(plan, ["daily.cvd"])
        self.assertIn((clamav_deploy.SWAP, ["daily.cvd"]), scripts)
        self.assertEqual(scripts[-1][0], "rm -rf /db/.image")

    def test_installed_newer_definitions_stay(self):
        image = {"daily.cvd": self.signed(28203, "daily.info")}
        plan, scripts = self.run_refresh(image, {"daily": self.signed(28210, "daily.info")})
        self.assertEqual(plan, [])
        self.assertNotIn(clamav_deploy.SWAP, [s for s, _ in scripts])

    def test_a_bad_image_file_keeps_the_installed_ones(self):
        image = {"daily.cvd": dict(self.signed(28203, "daily.info"), signed=False)}
        plan, scripts = self.run_refresh(image, {"daily": self.signed(28188, "daily.info")})
        self.assertEqual(plan, [])
        self.assertNotIn(clamav_deploy.SWAP, [s for s, _ in scripts])
        self.assertEqual(scripts[-1][0], "rm -rf /db/.image")

    def test_a_first_deploy_only_seeds(self):
        plan, scripts = self.run_refresh({}, {}, seeded=True)
        self.assertEqual((plan, len(scripts)), ([], 1))


class EicarTest(unittest.TestCase):
    def test_found_and_clean(self):
        fake = FakeClamd()
        self.addCleanup(fake.close)
        self.assertTrue(clamav_deploy.ready(fake.port, seconds=5))
        self.assertTrue(clamav_deploy.check_eicar(fake.port).endswith("FOUND"))

    def test_scanner_that_finds_nothing_fails(self):
        fake = FakeClamd(find=False)
        self.addCleanup(fake.close)
        with self.assertRaises(RuntimeError):
            clamav_deploy.check_eicar(fake.port)

    def test_eicar_framing(self):
        self.assertEqual(len(clamav_deploy.EICAR), 68)
        self.assertEqual(struct.pack(">I", 0), b"\0\0\0\0")


if __name__ == "__main__":
    unittest.main()
