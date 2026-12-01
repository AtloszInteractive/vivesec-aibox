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

    def test_passwords_are_readable_and_random(self):
        passwords = {ur.new_password() for _ in range(50)}
        self.assertEqual(len(passwords), 50)
        for password in passwords:
            self.assertRegex(password, r"^[a-km-zA-HJ-NP-Z2-9]{5}(-[a-km-zA-HJ-NP-Z2-9]{5}){3}$")


if __name__ == "__main__":
    unittest.main()
