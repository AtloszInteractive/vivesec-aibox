import json
import os
import shutil
import tempfile
import unittest

import box_power

BOOT = "a1cae9ab-cefd-428a-8947-163eb5088a23"
OLD_BOOT = "ea952c34-9c8f-4551-b822-a3ece1250a74"


class PowerChannelTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [1_800_000_000]
        self.channel = box_power.PowerChannel(self.dir, clock=lambda: self.now[0], boot_id=BOOT)
        self.host(enabled=True)

    def write(self, name, data):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as handle:
            return json.load(handle)

    def host(self, **fields):
        data = {"at": self.now[0] - 30, "boot_id": BOOT, "enabled": True}
        data.update(fields)
        self.write("host.json", data)

    def refused(self, code, *args, **kwargs):
        with self.assertRaises(box_power.PowerRefused) as refused:
            self.channel.request(*args, **kwargs)
        self.assertEqual(refused.exception.code, code)
        return refused.exception

    def test_a_request_names_the_choice_the_caller_and_this_boot(self):
        body = self.channel.request("poweroff", "local:anna", mode="wait")
        self.assertEqual(self.read("request.json"), body)
        self.assertEqual(body, {"action": "poweroff", "mode": "wait", "by": "local:anna",
                                "at": self.now[0], "boot_id": BOOT})
        self.assertEqual(self.channel.pending()["action"], "poweroff")
        self.refused("request_pending", "reboot", "anna", mode="now")
        self.now[0] += box_power.STUCK_SECONDS + 1
        self.assertTrue(self.channel.pending()["stuck"])

    def test_no_request_without_a_running_host_side(self):
        self.assertEqual(self.refused("unknown_mode", "poweroff", "anna", mode="later").status, 400)
        self.assertEqual(self.refused("unknown_action", "halt", "anna", mode="now").status, 400)
        self.host(at=self.now[0] - box_power.HOST_STALE_SECONDS - 1)
        self.assertEqual(self.refused("host_unavailable", "poweroff", "anna", mode="now").status, 503)
        self.host(boot_id=OLD_BOOT)  # written before the last restart
        self.refused("host_unavailable", "poweroff", "anna", mode="now")
        self.host(enabled=False)
        self.refused("power_off", "poweroff", "anna", mode="now")
        os.remove(os.path.join(self.dir, "host.json"))
        self.refused("host_unavailable", "poweroff", "anna", mode="now")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "request.json")))
        channel = box_power.PowerChannel.from_env({"ADAPTER_POWER_DIR": " "})
        self.assertFalse(channel.enabled)
        with self.assertRaises(box_power.PowerRefused) as refused:
            channel.request("poweroff", "anna", mode="now")
        self.assertEqual(refused.exception.status, 404)

    def test_not_while_an_update_installs(self):
        self.refused("update_running", "poweroff", "anna", mode="now", update_state={"status": "installing"})
        self.refused("update_running", "reboot", "anna", mode="now",
                     update_state={"status": "current", "pending": {"since_seconds": 3}})
        self.host(update_busy=True)
        self.refused("update_running", "poweroff", "anna", mode="wait")

    def test_cancel_and_now_only_while_draining(self):
        self.refused("not_draining", "cancel", "anna")
        self.refused("not_draining", "now", "anna")
        self.write("state.json", {"phase": "draining", "boot_id": BOOT, "action": "poweroff", "mode": "wait"})
        self.assertTrue(self.channel.draining())
        self.refused("already_shutting_down", "reboot", "anna", mode="now")
        body = self.channel.request("cancel", "anna")
        self.assertNotIn("mode", body)

    def test_a_shutdown_of_an_earlier_boot_is_over(self):
        self.write("state.json", {"phase": "stopping", "boot_id": OLD_BOOT, "action": "poweroff", "by": "anna",
                                  "last": {"action": "reboot", "by": "bela", "issued_at": 5,
                                           "services_stopped_seconds": 12}})
        state = self.channel.state()
        self.assertEqual((state["phase"], state["action"], state["by"]), ("idle", None, None))
        self.assertEqual(state["last"]["services_stopped_seconds"], 12)
        self.assertFalse(self.channel.draining())
        # Without a readable boot id nothing counts as a shutdown under way either.
        channel = box_power.PowerChannel(self.dir, clock=lambda: self.now[0], boot_id="")
        self.write("state.json", {"phase": "draining", "boot_id": BOOT})
        self.assertFalse(channel.draining())

    def test_draining_while_waiting_for_tasks_phase(self):
        self.write("state.json", {"phase": "draining", "boot_id": BOOT, "action": "reboot", "mode": "wait"})
        self.assertTrue(self.channel.draining())
        self.write("state.json", {"phase": "draining", "boot_id": BOOT, "action": "poweroff", "mode": "wait"})
        self.assertTrue(self.channel.draining())

    def test_jobs_are_reported_for_the_host(self):
        self.channel.report_jobs(1, 2)
        self.assertEqual(self.read("jobs.json"), {"running": 1, "queued": 2, "at": self.now[0], "boot_id": BOOT})

    def test_what_the_host_wrote_is_reduced_to_known_fields(self):
        self.host(load=[1.5, 2, "x"], memory={"total": 128, "available": -1},
                  disks=[{"name": "system", "total": 10, "free": 4}, {"name": "/etc", "total": 1}],
                  gpu={"name": "NVIDIA GB10", "util": 9, "temp_c": 49, "power_w": 12.8, "extra": 1},
                  containers=[{"name": "vivesec-adapter", "state": "running", "health": "<b>"},
                              {"name": "../x", "state": "running"}, {"name": "vivesec-rag", "state": "odd"}],
                  units=[{"name": "vivesec-matrix-web.service", "active": "active", "sub": "running" * 10}],
                  secret="key")
        host, current = self.channel.host()
        self.assertTrue(current)
        self.assertNotIn("secret", host)
        self.assertIsNone(host["load"])
        self.assertEqual(host["memory"], {"total": 128, "available": None})
        self.assertEqual(host["disks"], [{"name": "system", "total": 10, "free": 4}])
        self.assertEqual(host["gpu"], {"name": "NVIDIA GB10", "util": 9.0, "temp_c": 49.0, "power_w": 12.8})
        self.assertEqual(host["containers"], [{"name": "vivesec-adapter", "state": "running", "health": None},
                                              {"name": "vivesec-rag", "state": "unknown", "health": None}])
        self.assertEqual(len(host["units"][0]["sub"]), 24)
        self.write("state.json", {"phase": "draining", "boot_id": BOOT, "reason": "<script>", "by": "a b",
                                  "instances": [{"name": "office", "running": 1, "queued": "2"}, {"name": "X"}]})
        state = self.channel.state()
        self.assertEqual((state["reason"], state["by"]), ("other", None))
        self.assertEqual(state["instances"], [{"name": "office", "running": 1, "queued": None, "reported": False}])

    def test_the_source_of_a_shutdown_reaches_the_page(self):
        self.write("state.json", {"phase": "draining", "boot_id": BOOT, "source": "button", "update_busy": True,
                                  "last": {"action": "poweroff", "source": "system"}})
        state = self.channel.state()
        self.assertEqual((state["source"], state["update_busy"], state["last"]["source"]),
                         ("button", True, "system"))
        self.write("state.json", {"phase": "stopping", "boot_id": BOOT, "source": "shell", "reason": "system",
                                  "update_busy": True, "last": {"action": "reboot"}})
        state = self.channel.state()
        self.assertEqual((state["source"], state["reason"], state["update_busy"], state["last"]["source"]),
                         ("page", "system", False, "page"))


if __name__ == "__main__":
    unittest.main()
