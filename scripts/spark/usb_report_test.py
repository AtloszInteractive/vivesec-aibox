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


if __name__ == "__main__":
    unittest.main()
