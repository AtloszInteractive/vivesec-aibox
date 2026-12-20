import json
import os
import sys
import tempfile
import time
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "usb"))

import usb_report as ur  # noqa: E402

FACTS = {"hostname": "aitopatom-5b14", "addresses": ["192.168.0.223"], "product": "GIGABYTE AI TOP ATOM",
         "serial": "SN123", "dgx_os": "7.2.3"}


def args(tmp, **overrides):
    values = dict(dir=tmp, result="ok", step="administrator", started=time.time() - 2520, kit="26.12.1.1",
                  previous="", mode="online", models="download", log=str(Path(tmp) / "install.log"),
                  admin_file=str(Path(tmp) / "admin.txt"), os_user="vvs", os_password_state="changed", os_note="")
    values.update(overrides)
    return Namespace(**values)


class ReportTest(unittest.TestCase):
    def test_a_successful_installation_reports_where_to_go_and_the_new_passwords(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "admin.txt").write_text("admin Temp-Pass_1\n")
            with mock.patch.dict(os.environ, {"REPORT_OS_PASSWORD": "Ab3de-Fg4hj"}), \
                    mock.patch.object(ur, "installed_version", return_value="26.12.1.1"):
                report = ur.build(args(tmp), FACTS, "MATRIX_WEB_PORT=9443\n")
            ur.write(tmp, report)
            text = (Path(tmp) / "RESULT.txt").read_text(encoding="utf-8")
            stored = json.loads((Path(tmp) / "result.json").read_text(encoding="utf-8"))
        self.assertIn("SIKERES", text)
        self.assertIn("https://aitopatom-5b14:9443", text)
        self.assertIn("admin / Temp-Pass_1", text)
        self.assertIn("ÚJ JELSZÓ: Ab3de-Fg4hj", text)
        self.assertIn("(előtte: nem volt)", text)
        self.assertEqual((stored["os_user"]["password"], stored["minutes"]), ("Ab3de-Fg4hj", 42.0))
        shown = ur.text(ur.redacted(report))
        self.assertNotIn("Ab3de-Fg4hj", shown)
        self.assertNotIn("Temp-Pass_1", shown)

    def test_the_report_names_only_the_addresses_the_web_front_answers_to(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("enP7s7", "docker0"):
                Path(tmp, name).mkdir()
            Path(tmp, "enP7s7", "device").mkdir()
            listing = ("2: enP7s7    inet 192.168.0.223/24 brd 192.168.0.255 scope global dynamic enP7s7\n"
                       "4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n")
            self.assertEqual(ur.addresses(listing, Path(tmp)), ["192.168.0.223"])
        self.assertEqual(ur.web_addresses(FACTS, "MATRIX_WEB_PORT=8443\n")[:2],
                         ["https://aitopatom-5b14:8443", "https://192.168.0.223:8443"])
        self.assertEqual(ur.web_addresses(FACTS, "MATRIX_WEB_PORT=8443\nMATRIX_WEB_DNS='matrix.office.lan'\n"
                                                 "MATRIX_WEB_IPS=10.0.0.5\n")[:2],
                         ["https://matrix.office.lan:8443", "https://10.0.0.5:8443"])
        self.assertEqual(len(ur.web_addresses(FACTS, "")), 1)  # no web front: the loopback only

    def test_the_stick_passes_values_that_begin_with_a_dash(self):
        # As matrix-usb.sh's write_report: --name=value, the note of a deploy is "--keep-os-password".
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur, "box_facts", return_value=FACTS), mock.patch.object(ur, "read", return_value=""), \
                mock.patch.object(ur, "installed_version", return_value="26.12.1.1"), \
                mock.patch.object(ur.sys, "stdout"):
            ur.main(["write", "--dir=" + tmp, "--result=ok", "--started=%d" % time.time(), "--kit=26.12.1.1",
                     "--previous=", "--admin-file=", "--os-user=", "--os-note=--keep-os-password"])
            stored = json.loads((Path(tmp) / "result.json").read_text(encoding="utf-8"))
        self.assertIn("--keep-os-password", json.dumps(stored))

    def test_a_failed_installation_names_the_step_and_keeps_the_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "install.log").write_text("== [10:00:01] models\nERROR: downloading failed: HTTP 404\n")
            report = ur.build(args(tmp, result="failed", step="models", os_password_state="unchanged",
                                   admin_file=""), FACTS, "")
        text = ur.text(report)
        self.assertIn("SIKERTELEN", text)
        self.assertIn("'models' lépésben", text)
        self.assertIn("HTTP 404", text)
        self.assertIn("a jelszó nem változott", text)
        self.assertIsNone(report["version"]["installed"])

    def test_an_os_password_change_reports_the_new_password_only_in_the_file(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"REPORT_OS_PASSWORD": "Ab3de-Fg4hj"}), \
                mock.patch.object(ur, "box_facts", return_value=FACTS), \
                mock.patch.object(ur.sys, "stdout") as shown:
            ur.main(["os-password", "--dir=" + tmp, "--user=aibadmin", "--state=pending"])
            pending = (Path(tmp) / "RESULT.txt").read_text(encoding="utf-8")
            ur.main(["os-password", "--dir=" + tmp, "--user=aibadmin", "--state=changed"])
            changed = (Path(tmp) / "RESULT.txt").read_text(encoding="utf-8")
        self.assertIn("aitopatom-5b14 (192.168.0.223)", pending)
        self.assertIn("még NEM állította be): Ab3de-Fg4hj", pending)
        self.assertIn("aibadmin - ÚJ JELSZÓ: Ab3de-Fg4hj", changed)
        self.assertNotIn("Ab3de-Fg4hj", "".join(call.args[0] for call in shown.write.call_args_list))

    def test_passwords_are_readable_and_random(self):
        passwords = {ur.new_password() for _ in range(50)}
        self.assertEqual(len(passwords), 50)
        for password in passwords:
            self.assertRegex(password, r"^[a-km-zA-HJ-NP-Z2-9]{5}(-[a-km-zA-HJ-NP-Z2-9]{5}){3}$")
            self.assertTrue(ur.policy_ok(password))

    def test_the_password_rule_of_the_hardened_box(self):
        self.assertTrue(ur.policy_ok("Xk7pQ-2mRtv-a"))
        self.assertFalse(ur.policy_ok("Xkapq-mRtvw-a"))  # no digit
        self.assertFalse(ur.policy_ok("Xk7pQ-2mmmm-a"))  # 4 in a row
        self.assertFalse(ur.policy_ok("Xk7pQ-2abcd-A"))  # a run of 4

    def test_the_box_is_known_by_the_mac_of_its_wired_default_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            def nic(name, mac, device=True, wireless=False):
                Path(tmp, name).mkdir()
                Path(tmp, name, "address").write_text(mac + "\n")
                if device:
                    Path(tmp, name, "device").mkdir()
                if wireless:
                    Path(tmp, name, "wireless").mkdir()
            nic("docker0", "02:42:ac:11:00:01", device=False)
            nic("enP2p1s0f0np0", "4c:bb:47:00:00:01")
            nic("enP7s7", "48:21:0b:9d:5b:d3")
            nic("wlP9s9", "aa:bb:cc:dd:ee:ff", wireless=True)
            self.assertEqual(ur.primary_mac(Path(tmp), "enP7s7"), ("enP7s7", "48:21:0B:9D:5B:D3"))
            self.assertEqual(ur.primary_mac(Path(tmp), "wlP9s9"), ("enP2p1s0f0np0", "4C:BB:47:00:00:01"))
        self.assertEqual(ur.mac_folder("48:21:0B:9D:5B:D3"), "5BD3")

    def test_the_report_names_the_office_and_the_matrix_app(self):
        conf = "MATRIX_WEB_PORT=8443\nMATRIX_INSTANCES='main office'\n"
        apps = ur.app_addresses(FACTS, conf)
        self.assertEqual([(app["name"], app["urls"][0]) for app in apps],
                         [("Office AI", "https://aitopatom-5b14:8443/_app/office"),
                          ("Matrix AI", "https://aitopatom-5b14:8443/_app/main")])
        self.assertEqual(ur.app_addresses(FACTS, ""), [])

    def test_the_passwords_go_to_the_stick_root_once_with_the_mac_first(self):
        facts = dict(FACTS, mac="48:21:0B:9D:5B:D3", mac_interface="enP7s7")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "admin.txt").write_text("admin Temp-Pass_1\n")
            with mock.patch.dict(os.environ, {"REPORT_OS_PASSWORD": "Ab3de-Fg4hj"}), \
                    mock.patch.object(ur, "installed_version", return_value="26.12.1.1"):
                report = ur.build(args(tmp), facts, "MATRIX_WEB_PORT=8443\nMATRIX_INSTANCES='main office'\n")
            (Path(tmp) / "passwords.txt").write_bytes(b"AA:BB:CC:DD:EE:FF\tother\r\n")
            ur.append_passwords(report, tmp)
            ur.append_passwords(report, tmp)  # a rerun does not add it again
            linux = (Path(tmp) / "passwords.txt").read_bytes().decode("utf-8")
            ai = (Path(tmp) / "ai_passwords.txt").read_bytes().decode("utf-8")
            text = (ur.text(report))
        self.assertEqual(linux.count("\r\n"), 2)
        self.assertTrue(linux.splitlines()[1].startswith("48:21:0B:9D:5B:D3\taitopatom-5b14\tSN123\tvvs\tAb3de-Fg4hj\t"))
        self.assertEqual(ai.count("\r\n"), 1)
        self.assertIn("48:21:0B:9D:5B:D3\taitopatom-5b14\tSN123\tadmin\tTemp-Pass_1\tOffice AI + Matrix AI\ttemporary", ai)
        self.assertIn("mappa a pendrive-on: 5BD3", text)

    def test_an_unchanged_os_password_is_not_written_to_the_stick(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = ur.build(args(tmp, os_password_state="pending", admin_file=""), FACTS, "")
            report["os_user"]["password"] = "Ab3de-Fg4hj"
            self.assertEqual(ur.append_passwords(report, tmp), [])
            self.assertFalse((Path(tmp) / "passwords.txt").exists())


if __name__ == "__main__":
    unittest.main()
