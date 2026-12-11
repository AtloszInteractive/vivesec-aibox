import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import power

BOOT = "a1cae9ab-cefd-428a-8947-163eb5088a23"
OLD_BOOT = "ea952c34-9c8f-4551-b822-a3ece1250a74"


class FakeSystem(power.System):
    def __init__(self, now=1_800_000_000):
        self.time = now
        self.boot = BOOT
        self.calls = []
        self.codes = {}
        self.outputs = {}
        self.on_sleep = None
        self.files = {}

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds
        if self.on_sleep:
            self.on_sleep(self)

    def boot_id(self):
        return self.boot

    def uptime(self):
        return 120.5

    def output(self, args, timeout=20):
        self.calls.append(list(args))
        key = args[0] if args[0] != "systemctl" else " ".join(args[:2])
        return self.codes.get(key, 0 if key != "systemctl is-active" else 3), self.outputs.get(key, "")

    def read(self, path, limit=1 << 16):
        return self.files.get(str(path).replace("\\", "/"))

    def statvfs(self, path):
        return 1000, 400

    def loadavg(self):
        return [0.5, 0.25, 0.1]

    def thermal_temps(self):
        return [41.0, 47.54]

    def ismount(self, path):
        return True

    def exists(self, path):
        return True


class PowerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "instances" / "office" / "adapter").mkdir(parents=True)
        # The installer makes every instance's adapter folder; the host creates only `power` in it.
        (self.root / "adapter").mkdir()
        self.settings = power.Settings({"MATRIX_INSTANCES": "office", "MATRIX_POWER_DRAIN_MINUTES": "2"},
                                       root=self.root)
        self.system = FakeSystem()
        self.main = self.root / "adapter" / "power"
        self.office = self.root / "instances" / "office" / "adapter" / "power"

    def put(self, folder, name, data):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        stamp = self.system.time
        os.utime(folder / name, (stamp, stamp))

    def request(self, folder, action, mode=None, by="local:anna", **extra):
        body = {"action": action, "by": by, "at": int(self.system.time), "boot_id": BOOT}
        if mode:
            body["mode"] = mode
        body.update(extra)
        self.put(folder, "request.json", body)

    def jobs(self, folder, running, queued):
        self.put(folder, "jobs.json", {"running": running, "queued": queued, "at": int(self.system.time),
                                       "boot_id": BOOT})

    def shared(self, folder, name="state.json"):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    def stops(self):
        return [call for call in self.system.calls if call[0] == "systemctl" and call[1] in ("poweroff", "reboot")]

    def test_now_goes_down_at_once_and_every_page_sees_it(self):
        self.request(self.office, "reboot", "now")
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"], state["by"], state["instance"]),
                         ("stopping", "now", "local:anna", "office"))
        self.assertEqual(self.stops(), [["systemctl", "reboot"]])
        self.assertEqual(self.shared(self.main)["phase"], "stopping")
        self.assertEqual(self.shared(self.office)["boot_id"], BOOT)
        self.assertFalse((self.office / "request.json").exists())
        pending = json.loads((self.settings.state_dir / "pending.json").read_text(encoding="utf-8"))
        self.assertEqual((pending["action"], pending["boot_id"]), ("reboot", BOOT))

    def test_wait_goes_down_once_every_instance_is_idle(self):
        self.request(self.main, "poweroff", "wait")
        rounds = []

        def adapters(system):
            rounds.append(system.time)
            if len(rounds) == 1:
                self.jobs(self.main, 1, 2)
                self.jobs(self.office, 0, 0)
            elif len(rounds) == 2:
                self.assertEqual(self.shared(self.office)["instances"],
                                 [{"name": "main", "running": 1, "queued": 2, "reported": True},
                                  {"name": "office", "running": 0, "queued": 0, "reported": True}])
                self.jobs(self.main, 0, 0)
                self.jobs(self.office, 0, 0)

        self.system.on_sleep = adapters
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"]), ("stopping", "jobs_done"))
        self.assertEqual(len(rounds), 2)
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])

    def test_a_silent_adapter_is_taken_as_down_and_the_deadline_wins(self):
        self.request(self.main, "poweroff", "wait")

        def busy_main(system):
            self.jobs(self.main, 0, 1)

        self.system.on_sleep = busy_main
        start = self.system.time
        state = power.handle_requests(self.settings, self.system)
        # The office never reported: idle after SILENT_SECONDS; the Matrix stayed busy until the deadline.
        self.assertEqual((state["phase"], state["reason"]), ("stopping", "timeout"))
        self.assertGreaterEqual(self.system.time - start, 120)
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])

    def test_cancel_and_now_while_draining(self):
        self.request(self.main, "poweroff", "wait")

        rounds = []

        def cancel(system):
            rounds.append(1)
            self.jobs(self.main, 1, 0)
            self.request(self.office, "reboot", "now", by="bela")  # ignored: already shutting down
            if len(rounds) == 3:
                self.request(self.main, "cancel", by="bela")

        self.system.on_sleep = cancel
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"]), ("cancelled", "cancelled"))
        self.assertEqual(self.stops(), [])
        self.assertEqual(self.shared(self.office)["phase"], "cancelled")

        self.request(self.main, "reboot", "wait")
        self.system.on_sleep = lambda system: (self.jobs(self.main, 3, 3), self.request(self.office, "now"))
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"], state["action"]), ("stopping", "now", "reboot"))
        self.assertEqual(self.stops(), [["systemctl", "reboot"]])

    def test_requests_that_must_not_shut_down(self):
        self.request(self.main, "poweroff", "now", boot_id=OLD_BOOT)  # written before the last restart
        self.request(self.office, "poweroff", "now", at=int(self.system.time) - power.REQUEST_MAX_AGE - 5)
        power.handle_requests(self.settings, self.system)
        self.put(self.main, "request.json", "{not json")
        self.request(self.office, "halt", "now")
        power.handle_requests(self.settings, self.system)
        self.request(self.main, "poweroff", "later")
        self.request(self.office, "cancel")  # nothing to cancel
        power.handle_requests(self.settings, self.system)
        self.assertEqual(self.stops(), [])
        self.assertFalse((self.main / "request.json").exists())

        self.system.codes["systemctl is-active"] = 0  # an update installs
        self.request(self.office, "poweroff", "now")
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"], state["instance"]), ("refused", "update_running", "office"))
        off = power.Settings({"MATRIX_POWER_CONTROL": "maybe"}, root=self.root)
        self.assertEqual((off.enabled, bool(off.problem)), (False, True))
        self.request(self.main, "poweroff", "now")
        self.assertEqual(power.handle_requests(off, self.system)["reason"], "power_off")
        self.assertEqual(self.stops(), [])

    def test_a_failed_systemctl_is_reported(self):
        self.system.codes["systemctl poweroff"] = 1
        self.request(self.main, "poweroff", "now")
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"]), ("failed", "failed"))
        self.assertFalse((self.settings.state_dir / "pending.json").exists())

    def button(self, boot=BOOT):
        power.updater.write_json(self.settings.state_dir / power.BUTTON_FILE,
                                 {"boot_id": boot, "at": int(self.system.time)}, 0o600)

    def test_the_button_waits_for_the_jobs_and_an_update_and_a_second_press_is_now(self):
        # The pages may not shut the box down; the button still does.
        self.settings = power.Settings({"MATRIX_INSTANCES": "office", "MATRIX_POWER_CONTROL": "off"},
                                       root=self.root)
        self.system.codes["systemctl is-active"] = 0  # an update installs
        self.button()
        rounds = []

        def adapters(system):
            rounds.append(1)
            self.jobs(self.main, 0, 0)
            self.jobs(self.office, 0, 0)
            if len(rounds) == 2:
                self.assertTrue(self.shared(self.office)["update_busy"])
                self.assertEqual(self.shared(self.office)["source"], "button")
            if len(rounds) == 3:
                self.button()

        self.system.on_sleep = adapters
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"], state["source"], state["action"], state["by"]),
                         ("stopping", "now", "button", "poweroff", None))
        self.assertNotIn("update_busy", state)
        self.assertEqual(len(rounds), 3)
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])
        pending = json.loads((self.settings.state_dir / "pending.json").read_text(encoding="utf-8"))
        self.assertEqual(pending["source"], "button")

    def test_the_button_goes_down_once_idle_and_a_stale_press_is_ignored(self):
        self.button(OLD_BOOT)
        self.assertEqual(power.handle_requests(self.settings, self.system)["phase"], "idle")
        self.assertFalse((self.settings.state_dir / power.BUTTON_FILE).exists())
        self.button()
        self.system.on_sleep = lambda system: (self.jobs(self.main, 0, 0), self.jobs(self.office, 0, 0))
        state = power.handle_requests(self.settings, self.system)
        self.assertEqual((state["phase"], state["reason"]), ("stopping", "jobs_done"))
        # Pressed again while the box goes down: nothing more.
        self.button()
        self.assertEqual(power.handle_requests(self.settings, self.system)["phase"], "stopping")
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])

    def test_a_press_nothing_takes_powers_off(self):
        self.system.exists = lambda path: Path(path).exists()
        self.settings.state_dir.mkdir(parents=True)
        path = self.settings.state_dir / power.BUTTON_FILE
        # The request unit takes it.
        self.system.on_sleep = lambda system: path.unlink()
        self.assertTrue(power.press(self.settings, self.system))
        self.assertIn(["systemctl", "start", "--no-block", power.REQUEST_UNIT], self.system.calls)
        self.assertEqual(self.stops(), [])
        # It never does (the volume is closed): poweroff after BUTTON_HANDOFF_SECONDS.
        self.system.on_sleep = None
        start = self.system.time
        self.assertFalse(power.press(self.settings, self.system))
        self.assertGreaterEqual(self.system.time - start, power.BUTTON_HANDOFF_SECONDS)
        self.assertFalse(path.exists())
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])
        # The unit cannot be started: at once.
        self.system.codes["systemctl start"] = 5
        start = self.system.time
        self.assertFalse(power.press(self.settings, self.system))
        self.assertEqual(self.system.time, start)
        self.assertEqual(len(self.stops()), 2)

    def test_watching_the_button(self):
        presses = []
        self.system.power_buttons = lambda: [Path("/dev/input/event0")]

        def events(paths):
            for step in (0, 0.2, 5, 5.5):
                self.system.time += step
                yield

        self.system.button_presses = events
        original = power.press
        power.press = lambda settings, system: presses.append(system.time)
        self.addCleanup(setattr, power, "press", original)
        self.assertEqual(power.watch_button(self.settings, self.system), 0)
        self.assertEqual(len(presses), 3)  # the second one bounced
        presses.clear()
        off = power.Settings({"MATRIX_POWER_BUTTON": "off"}, root=self.root)
        self.assertEqual(power.watch_button(off, self.system), 0)
        self.assertEqual(presses, [])

    def test_a_shutdown_from_elsewhere_is_shown_and_measured(self):
        self.system.outputs["systemctl is-system-running"] = "running\n"
        self.assertIsNone(power.stopping(self.settings, self.system))  # the unit stopped by hand
        self.assertFalse((self.main / "state.json").exists())
        self.system.outputs["systemctl is-system-running"] = "stopping\n"
        self.system.outputs["systemctl list-jobs"] = "1234 reboot.target start waiting\n"
        state = power.stopping(self.settings, self.system)
        self.assertEqual((state["phase"], state["action"], state["source"], state["reason"]),
                         ("stopping", "reboot", "system", "system"))
        self.assertEqual(self.shared(self.office)["phase"], "stopping")
        pending = json.loads((self.settings.state_dir / "pending.json").read_text(encoding="utf-8"))
        self.assertEqual((pending["action"], pending["source"]), ("reboot", "system"))
        # Our own shutdown is left as it is.
        self.request(self.main, "poweroff", "now")
        power.handle_requests(self.settings, self.system)
        self.system.outputs["systemctl list-jobs"] = ""
        state = power.stopping(self.settings, self.system)
        self.assertEqual((state["source"], state["action"], state["by"]), ("page", "poweroff", "local:anna"))

    def test_boot_measures_the_last_shutdown_and_clears_the_folders(self):
        self.request(self.main, "poweroff", "now")
        power.handle_requests(self.settings, self.system)
        issued = int(self.system.time)
        self.system.boot = OLD_BOOT.replace("ea95", "bb95")
        self.system.time += 600
        self.system.outputs["journalctl"] = json.dumps({"__REALTIME_TIMESTAMP": str((issued + 14) * 1000000)})
        self.request(self.office, "reboot", "now")  # left over from before
        self.jobs(self.main, 1, 0)
        state = power.boot(self.settings, self.system)
        self.assertEqual(state["phase"], "idle")
        self.assertEqual(state["last"], {"action": "poweroff", "by": "local:anna", "source": "page",
                                         "issued_at": issued,
                                         "booted_at": int(self.system.time - 120.5),
                                         "services_stopped_seconds": 14})
        journal = [call for call in self.system.calls if call[0] == "journalctl"][0]
        self.assertEqual(journal[2], BOOT.replace("-", ""))
        self.assertFalse((self.office / "request.json").exists())
        self.assertFalse((self.main / "jobs.json").exists())
        self.assertFalse((self.settings.state_dir / "pending.json").exists())
        self.assertEqual(self.shared(self.office, "host.json")["boot_id"], self.system.boot)
        self.assertEqual(self.stops(), [["systemctl", "poweroff"]])

    def test_status_of_the_machine(self):
        self.system.outputs["nvidia-smi"] = "NVIDIA GB10, 7, 48, [N/A]\n"
        self.system.outputs["docker"] = ("vivesec-adapter\trunning\tUp 2 hours (healthy)\n"
                                         "vivesec-adapter-prev-1700\texited\tExited (0) 3 days ago\n"
                                         "vivesec-rag-office\trunning\tUp 2 hours (health: starting)\n"
                                         "other\trunning\tUp\n")
        self.system.outputs["systemctl list-units"] = (
            "vivesec-matrix-web.service loaded active running Matrix web front\n"
            "aibox-vault.service loaded active exited Vault\n"
            "sshd.service loaded active running ssh\n")
        self.system.files["/proc/meminfo"] = "MemTotal:       128000 kB\nMemAvailable:    64000 kB\n"
        self.system.files[str(power.VAULT_CONF).replace("\\", "/")] = "AIBOX_VAULT_FILE=/x.img\n"
        status = power.write_status(self.settings, self.system)
        self.assertEqual(self.shared(self.office, "host.json"), status)
        self.assertEqual(status["gpu"], {"name": "NVIDIA GB10", "util": 7.0, "temp_c": 48.0, "power_w": None})
        self.assertEqual(status["memory"], {"total": 128000 * 1024, "available": 64000 * 1024})
        self.assertEqual(status["cpu_temp_c"], 47.5)
        self.assertEqual([disk["name"] for disk in status["disks"]], ["system", "data", "models"])
        self.assertEqual(status["containers"], [{"name": "vivesec-adapter", "state": "running", "health": "healthy"},
                                                {"name": "vivesec-rag-office", "state": "running",
                                                 "health": "starting"}])
        self.assertEqual([unit["name"] for unit in status["units"]],
                         ["vivesec-matrix-web.service", "aibox-vault.service"])
        self.assertEqual((status["vault"], status["enabled"], status["update_busy"], status["drain_minutes"]),
                         ({"configured": True, "open": True}, True, False, 2))


if __name__ == "__main__":
    unittest.main()
