import json
import os
import tempfile
import unittest

import box_timezone


class ZoneChannelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.now = 1_800_000_000
        self.channel = box_timezone.ZoneChannel(self.dir, "Europe/Budapest", clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def host(self, **state):
        with open(os.path.join(self.dir, box_timezone.STATE), "w", encoding="utf-8") as handle:
            json.dump(state, handle)

    def test_only_known_fields_of_the_host_state_reach_the_page(self):
        self.host(zone="Europe/Berlin", confirmed="yes", status="exploded", error="Traceback ...",
                  by="x" * 500, zones=["Europe/Berlin", "../etc", 5, "posix/Europe/Berlin"], secret="k")
        view = self.channel.view()
        self.assertEqual((view["zone"], view["running_zone"], view["confirmed"], view["status"], view["error"]),
                         ("Europe/Berlin", "Europe/Budapest", False, None, "apply_failed"))
        self.assertEqual((len(view["by"]), view["zones"]), (64, ["Europe/Berlin"]))
        self.assertNotIn("secret", view)
        self.assertNotIn("zones", self.channel.summary())

    def test_a_request_is_written_once_and_a_running_change_waits(self):
        self.host(zone="Europe/Budapest", zones=[], status="applied")
        with self.assertRaises(box_timezone.ZoneRefused) as caught:
            self.channel.request("Europe/Berlin\nMATRIX_X=1", "local:admin")
        self.assertEqual(caught.exception.code, "unknown_zone")
        body = self.channel.request("America/Argentina/Buenos_Aires", "local:admin")
        self.assertEqual(body, {"zone": "America/Argentina/Buenos_Aires", "by": "local:admin", "at": self.now})
        self.now += box_timezone.STUCK_SECONDS + 1
        self.assertTrue(self.channel.summary()["pending"]["stuck"])
        with self.assertRaises(box_timezone.ZoneRefused) as caught:
            self.channel.request("Europe/Berlin", "local:admin")
        self.assertEqual(caught.exception.code, "request_pending")
        os.remove(os.path.join(self.dir, box_timezone.REQUEST))
        self.host(zone="Europe/Budapest", status="running")
        with self.assertRaises(box_timezone.ZoneRefused) as caught:
            self.channel.request("Europe/Berlin", "local:admin")
        self.assertEqual(caught.exception.code, "running")

    def test_without_the_host_side_the_running_zone_is_shown(self):
        self.assertEqual(box_timezone.ZoneChannel.from_env("Etc/UTC", env={}).view(),
                         {"available": False, "zone": "Etc/UTC", "running_zone": "Etc/UTC", "confirmed": False,
                          "zones": []})


if __name__ == "__main__":
    unittest.main()
