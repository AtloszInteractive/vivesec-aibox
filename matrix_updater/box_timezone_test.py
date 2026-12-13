import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import box_timezone
import updater


class FakeSystem(box_timezone.System):
    def __init__(self, settings, zoneinfo, host="Europe/Budapest", zones=("Europe/Berlin", "Europe/Budapest"),
                 fail=0):
        super().__init__(settings, zoneinfo=zoneinfo)
        self.host = host
        self.listed = list(zones) if zones is not None else None
        self.fail = fail
        self.applied = []
        self.conf_path = None

    def zones(self):
        return self.listed

    def host_zone(self):
        return self.host

    def apply(self):
        conf = updater.parse_conf(Path(self.conf_path).read_text(encoding="utf-8"))
        self.applied.append(conf.get("MATRIX_TIMEZONE"))
        if self.fail:
            self.fail -= 1
            return 1
        self.host = conf.get("MATRIX_TIMEZONE") or self.host
        return 0


class BoxTimezoneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.share = base / "share"
        self.root = base / "root"
        self.settings = updater.Settings({"MATRIX_INSTANCES": "office"}, state_dir=base / "state",
                                         share_dir=self.share, root=self.root)
        (self.root / "instances" / "office" / "adapter").mkdir(parents=True)
        self.office_share = self.root / "instances" / "office" / "adapter" / "updates"
        self.zoneinfo = base / "zoneinfo"
        for name in ("Europe/Berlin", "Europe/Budapest", "Asia/Tokyo"):
            (self.zoneinfo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.zoneinfo / name).write_bytes(b"TZif2 fake")
        (self.zoneinfo / "Europe" / "Fake").write_bytes(b"not a zone")
        self.conf = base / "matrix.conf"
        self.conf.write_text("# box\nMATRIX_INSTANCES=office\nMATRIX_TIMEZONE=Europe/Budapest\nMATRIX_X=1\n",
                             encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def system(self, **kwargs):
        system = FakeSystem(self.settings, self.zoneinfo, **kwargs)
        system.conf_path = self.conf
        return system

    def request(self, zone, by="local:admin", share=None):
        share = share or self.share
        share.mkdir(parents=True, exist_ok=True)
        (share / box_timezone.REQUEST).write_text(json.dumps({"zone": zone, "by": by}))

    def run_request(self, system):
        return box_timezone.handle_request(self.settings, system, conf_path=self.conf)

    def shared(self, share=None):
        return json.loads(((share or self.share) / box_timezone.STATE).read_text())

    def test_a_new_zone_goes_into_matrix_conf_and_core_runs_once(self):
        system = self.system()
        self.request("Europe/Berlin", share=self.office_share)
        state = self.run_request(system)
        self.assertEqual(system.applied, ["Europe/Berlin"])
        text = self.conf.read_text(encoding="utf-8")
        self.assertEqual(text, "# box\nMATRIX_INSTANCES=office\nMATRIX_TIMEZONE=Europe/Berlin\nMATRIX_X=1\n")
        self.assertEqual((state["status"], state["zone"], state["confirmed"], state["confirmed_by"],
                          state["instance"], state["restarted"]),
                         ("applied", "Europe/Berlin", True, "local:admin", "office", True))
        # Every page shows the same machine zone.
        self.assertEqual(self.shared()["zone"], "Europe/Berlin")
        self.assertTrue(self.shared(self.office_share)["confirmed"])
        self.assertEqual(self.shared()["zones"], ["Europe/Berlin", "Europe/Budapest"])

    def test_the_zone_the_box_runs_in_is_only_confirmed(self):
        system = self.system()
        self.assertFalse(self.run_request(system)["confirmed"])  # set at installation, not confirmed
        self.request("Europe/Budapest")
        state = self.run_request(system)
        self.assertEqual((system.applied, state["confirmed"], state["restarted"]), ([], True, False))
        # An installation that brings another zone undoes the confirmation.
        self.conf.write_text("MATRIX_TIMEZONE=Asia/Tokyo\n", encoding="utf-8")
        system.host = "Asia/Tokyo"
        state = box_timezone.save_state(self.settings, box_timezone.read_state(self.settings), self.conf, system)
        self.assertEqual((state["zone"], state["confirmed"]), ("Asia/Tokyo", False))

    def test_a_box_without_a_configured_zone_confirms_the_host_zone_without_a_restart(self):
        self.conf.write_text("# box\nMATRIX_INSTANCES=office\nMATRIX_X=1\n", encoding="utf-8")
        system = self.system()
        self.request("Europe/Budapest")
        state = self.run_request(system)
        self.assertEqual((system.applied, state["confirmed"], state["restarted"]), ([], True, False))
        self.assertIn("MATRIX_TIMEZONE=Europe/Budapest\n", self.conf.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_the_host_zone_follows_the_localtime_link_over_an_old_etc_timezone(self):
        etc = Path(self.tmp.name) / "etc"
        etc.mkdir()
        (etc / "timezone").write_text("Europe/Budapest\n", encoding="utf-8")
        (etc / "localtime").symlink_to(self.zoneinfo / "Europe" / "Berlin")
        self.assertEqual(box_timezone.System(self.settings, zoneinfo=self.zoneinfo, etc=etc).host_zone(),
                         "Europe/Berlin")

    def test_hostile_or_unknown_zones_change_nothing(self):
        before = self.conf.read_text(encoding="utf-8")
        for zone in ("../../etc/passwd", "Europe/Fake", "Asia/Tokyo", "posix/Europe/Berlin", "Europe/Berlin\nX=1",
                     42, "Europe/" + "a" * 70):
            self.request(zone)
            state = self.run_request(self.system())
            self.assertEqual((state["status"], state["error"]), ("failed", "unknown_zone"), zone)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), before)
        # Without the host's list the zone database decides.
        self.request("Asia/Tokyo")
        self.assertEqual(self.run_request(self.system(zones=None))["status"], "applied")

    def test_a_failed_core_run_brings_the_previous_conf_back(self):
        before = self.conf.read_text(encoding="utf-8")
        system = self.system(fail=1)
        self.request("Europe/Berlin")
        state = self.run_request(system)
        self.assertEqual(system.applied, ["Europe/Berlin", "Europe/Budapest"])
        self.assertEqual(self.conf.read_text(encoding="utf-8"), before)
        self.assertEqual((state["status"], state["error"], state["zone"], state["confirmed"]),
                         ("failed", "apply_failed", "Europe/Budapest", False))

    def test_an_empty_conf_gets_the_line_and_a_request_while_installing_waits(self):
        self.conf.write_text("MATRIX_X=1", encoding="utf-8")
        self.assertEqual(box_timezone.set_conf_value("MATRIX_X=1", "MATRIX_TIMEZONE", "Asia/Tokyo"),
                         "MATRIX_X=1\n# Set on the administration page (the box's time zone).\n"
                         "MATRIX_TIMEZONE=Asia/Tokyo\n")
        self.assertEqual(box_timezone.set_conf_value("A=1\nMATRIX_TIMEZONE=X\n# MATRIX_TIMEZONE=Y\n"
                                                     "MATRIX_TIMEZONE = Z\n", "MATRIX_TIMEZONE", "Asia/Tokyo"),
                         "A=1\nMATRIX_TIMEZONE=Asia/Tokyo\n# MATRIX_TIMEZONE=Y\n")
        self.request("Asia/Tokyo")
        with mock.patch.object(updater.locked, "__enter__", lambda self: False):
            state = self.run_request(self.system())
        self.assertEqual((state["status"], state["error"]), ("failed", "busy"))
        self.assertEqual(self.conf.read_text(encoding="utf-8"), "MATRIX_X=1")

    def test_a_request_without_a_valid_administrator_is_refused(self):
        system = self.system()
        self.request("Europe/Berlin", by="bad user!")
        state = self.run_request(system)
        self.assertEqual((state["status"], state["error"], state["by"], system.applied),
                         ("failed", "unknown_request", None, []))
        self.assertFalse(state["confirmed"])


if __name__ == "__main__":
    unittest.main()
