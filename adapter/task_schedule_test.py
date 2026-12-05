"""F2: the schedule runner (task_schedule.py) on a fake clock, with fake hooks."""
import datetime
import tempfile
import unittest
import zoneinfo

import recurrence
import schedstore
import task_schedule

TZ = zoneinfo.ZoneInfo("Europe/Budapest")
DRIVE = "/storage/drives/finance"
CONF = {"enabled": True, "max_per_user": 0, "catchup_hours": 12.0, "min_lead_minutes": 15}


def ts(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=TZ).timestamp()


def local(moment):
    return recurrence.local_text(moment, TZ)


class Hooks:
    def __init__(self):
        self.launched, self.skips = [], []
        self.status = {}
        self.answer = None

    def job_status(self, record):
        return self.status.get(record["pending"]["job_id"])

    def launch(self, record, due, catchup, manual=False):
        if self.answer:
            return self.answer
        job_id = "job%d" % (len(self.launched) + 1)
        self.launched.append((record["schedule_id"], local(due), catchup) +
                             (("manual",) if manual else ()))
        self.status[job_id] = "queued"
        return task_schedule.LAUNCHED, job_id

    def skipped(self, record, due, reason, count):
        self.skips.append((record["schedule_id"], local(due), reason, count))


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = schedstore.ScheduleStore(self.dir.name)
        self.hooks = Hooks()
        self.now = ts("2026-12-07 05:00")
        self.runner = task_schedule.Runner(self.store, self.hooks, CONF, TZ,
                                           clock=lambda: self.now)

    def add(self, rule, sid="a" * 32, **extra):
        rule = recurrence.parse(rule)
        record = dict({"schedule_id": sid, "state": "active", "recurrence": rule,
                       "created": self.now, "template_seconds": 600,
                       "next_due": recurrence.next_due(rule, self.now, TZ)}, **extra)
        return self.store.create("anna", DRIVE, record)

    def at(self, text):
        self.now = ts(text)
        return self.runner.tick()

    def record(self, sid="a" * 32):
        return self.store.get("anna", DRIVE, sid)


class TimingTest(RunnerCase):
    def test_the_run_starts_its_lead_before_the_deadline(self):
        self.add({"freq": "daily", "time": "07:00"})
        # first run: 1.5 x the template run's 10 minutes, at least 15 minutes
        self.assertEqual(self.at("2026-12-07 06:44"), [])
        self.assertEqual(self.at("2026-12-07 06:45"), [("a" * 32, "queued")])
        self.assertEqual(self.hooks.launched, [("a" * 32, "2026-12-07 07:00", False)])
        record = self.record()
        self.assertEqual(local(record["next_due"]), "2026-12-08 07:00")
        self.assertEqual(record["pending"]["job_id"], "job1")
        self.hooks.status["job1"] = "done"
        self.assertEqual(self.at("2026-12-07 07:10"), [])
        self.assertIsNone(self.record()["pending"])

    def test_the_lead_follows_the_own_runs(self):
        record = {"durations": [1200, 1800, 2400, 3000], "template_seconds": 60}
        self.assertEqual(task_schedule.lead_seconds(record, CONF), 2550 * 1.25)
        self.assertEqual(task_schedule.lead_seconds({"template_seconds": 60}, CONF), 900)
        self.assertEqual(task_schedule.lead_seconds({"durations": [40000]}, CONF), 6 * 3600)

    def test_close_deadlines_are_lined_up_backwards(self):
        starts = task_schedule.plan_starts([("a", 1000, 300), ("b", 1100, 300), ("c", 9e9, 10)], 0)
        self.assertEqual(starts, {"b": 800, "a": 500, "c": 9e9 - 10})

    def test_a_schedule_made_late_starts_at_once(self):
        self.now = ts("2026-12-07 06:55")
        self.add({"freq": "daily", "time": "07:00"})
        self.assertEqual(self.at("2026-12-07 06:55"), [("a" * 32, "queued")])

    def test_a_paused_schedule_does_not_run(self):
        self.add({"freq": "daily", "time": "07:00"}, state="paused")
        self.assertEqual(self.at("2026-12-07 06:50"), [])


class MissedTest(RunnerCase):
    def test_a_deadline_within_twelve_hours_is_caught_up_once(self):
        self.add({"freq": "daily", "time": "07:00"})
        # the box was off from 05:00 to 18:00 (11 hours after the deadline)
        self.assertEqual(self.at("2026-12-07 18:00"), [("a" * 32, "queued")])
        self.assertEqual(self.hooks.launched, [("a" * 32, "2026-12-07 07:00", True)])
        self.assertEqual(local(self.record()["next_due"]), "2026-12-08 07:00")
        self.assertEqual(self.hooks.skips, [])

    def test_an_older_deadline_is_skipped_and_said(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.assertEqual(self.at("2026-12-07 20:00"), [("a" * 32, "missed")])
        self.assertEqual(self.hooks.launched, [])
        self.assertEqual(self.hooks.skips, [("a" * 32, "2026-12-07 07:00", "missed", 1)])
        self.assertEqual(local(self.record()["next_due"]), "2026-12-08 07:00")

    def test_after_days_off_only_the_latest_runs(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.at("2026-12-10 08:00")
        self.assertEqual(self.hooks.launched, [("a" * 32, "2026-12-10 07:00", True)])
        self.assertEqual(self.hooks.skips, [("a" * 32, "2026-12-07 07:00", "missed", 3)])

    def test_no_catch_up_when_it_is_off(self):
        self.runner.conf = dict(CONF, catchup_hours=0.0)
        self.add({"freq": "daily", "time": "07:00"})
        self.assertEqual(self.at("2026-12-07 07:30"), [("a" * 32, "missed")])


class OverlapTest(RunnerCase):
    def test_a_run_still_going_skips_the_next(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.at("2026-12-07 06:50")
        self.hooks.status["job1"] = "running"
        self.assertEqual(self.at("2026-12-08 06:50"), [("a" * 32, "overlap")])
        self.assertEqual(self.hooks.skips, [("a" * 32, "2026-12-08 07:00", "overlap", 1)])
        self.assertEqual(local(self.record()["next_due"]), "2026-12-09 07:00")
        self.hooks.status["job1"] = "done"
        self.assertEqual(self.at("2026-12-09 06:50"), [("a" * 32, "queued")])


class RetryAndPauseTest(RunnerCase):
    def test_an_unavailable_source_is_tried_again_until_the_deadline(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.hooks.answer = (task_schedule.RETRY, task_schedule.SOURCE_UNAVAILABLE)
        self.assertEqual(self.at("2026-12-07 06:45"), [("a" * 32, "retry")])
        self.assertEqual(self.at("2026-12-07 06:50"), [])
        self.assertEqual(self.at("2026-12-07 06:55"), [("a" * 32, "retry")])
        self.assertEqual(self.at("2026-12-07 07:06"), [("a" * 32, "source_unavailable")])
        self.assertEqual(self.hooks.skips,
                         [("a" * 32, "2026-12-07 07:00", "source_unavailable", 1)])
        self.assertIsNone(self.record()["retry_reason"])

    def test_a_lost_drive_pauses_the_schedule(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.hooks.answer = (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE)
        self.assertEqual(self.at("2026-12-07 06:45"), [("a" * 32, "pause")])
        record = self.record()
        self.assertEqual((record["state"], record["paused_reason"]), ("paused", "out_of_scope"))
        self.assertEqual(self.hooks.skips, [("a" * 32, "2026-12-07 07:00", "out_of_scope", 1)])
        self.assertEqual(self.at("2026-12-08 06:50"), [])


class RestartTest(RunnerCase):
    def test_a_restarted_runner_goes_on_from_the_records(self):
        self.add({"freq": "weekly", "time": "08:00", "days": [0]})
        self.at("2026-12-07 07:45")
        self.assertEqual(self.hooks.launched, [("a" * 32, "2026-12-07 08:00", False)])
        # the adapter restarts: the job store marks the run interrupted
        hooks = Hooks()
        hooks.status["job1"] = "interrupted"
        self.hooks = hooks
        self.runner = task_schedule.Runner(schedstore.ScheduleStore(self.dir.name), hooks, CONF,
                                           TZ, clock=lambda: self.now)
        self.assertEqual(self.at("2026-12-07 08:20"), [("a" * 32, "queued")])
        self.assertEqual(hooks.launched, [("a" * 32, "2026-12-07 08:00", True)])
        self.assertTrue(self.record()["pending"]["again"])
        self.assertEqual(local(self.record()["next_due"]), "2026-12-14 08:00")
        # interrupted once more: not again
        hooks.status["job1"] = "interrupted"
        self.at("2026-12-07 08:40")
        record = self.record()
        self.assertIsNone(record["pending"])
        self.assertEqual(record["last"]["outcome"], "interrupted")
        self.assertEqual(len(hooks.launched), 1)


class RunNowTest(RunnerCase):
    def test_run_now_keeps_the_next_deadline(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.now = ts("2026-12-07 05:10")
        self.assertEqual(self.runner.run_now("anna", DRIVE, "a" * 32),
                         (task_schedule.LAUNCHED, "job1"))
        self.assertEqual(self.hooks.launched, [("a" * 32, "2026-12-07 05:10", False, "manual")])
        record = self.record()
        self.assertEqual(local(record["next_due"]), "2026-12-07 07:00")
        self.assertTrue(record["pending"]["manual"])
        # while it goes on: not twice
        self.assertEqual(self.runner.run_now("anna", DRIVE, "a" * 32),
                         (task_schedule.OVERLAP, "job1"))
        self.hooks.status["job1"] = "done"
        self.assertEqual(self.at("2026-12-07 06:45"), [("a" * 32, "queued")])
        self.assertEqual(self.hooks.launched[-1], ("a" * 32, "2026-12-07 07:00", False))

    def test_a_run_now_still_going_skips_the_run_on_time(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.runner.run_now("anna", DRIVE, "a" * 32)
        self.hooks.status["job1"] = "running"
        self.assertEqual(self.at("2026-12-07 06:45"), [("a" * 32, "overlap")])

    def test_a_lost_drive_pauses_without_moving_the_deadline(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.hooks.answer = (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE)
        self.assertEqual(self.runner.run_now("anna", DRIVE, "a" * 32),
                         (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE))
        record = self.record()
        self.assertEqual((record["state"], record["paused_reason"], local(record["next_due"])),
                         ("paused", "out_of_scope", "2026-12-07 07:00"))
        self.assertEqual(self.hooks.skips, [("a" * 32, "2026-12-07 05:00", "out_of_scope", 1)])

    def test_an_unavailable_source_changes_nothing(self):
        self.add({"freq": "daily", "time": "07:00"})
        self.hooks.answer = (task_schedule.RETRY, task_schedule.SOURCE_UNAVAILABLE)
        self.assertEqual(self.runner.run_now("anna", DRIVE, "a" * 32)[0], task_schedule.RETRY)
        record = self.record()
        self.assertEqual((record["state"], record.get("retry_reason")), ("active", None))

    def test_a_schedule_waiting_for_approval_does_not_run(self):
        self.add({"freq": "daily", "time": "07:00"}, state=task_schedule.STATE_AWAITING,
                 next_due=None)
        self.assertEqual(self.runner.run_now("anna", DRIVE, "a" * 32),
                         (task_schedule.SKIP, task_schedule.STATE_AWAITING))
        self.assertEqual(self.at("2026-12-07 06:50"), [])
        self.assertIsNone(self.runner.run_now("anna", DRIVE, "b" * 32))


class SettingsTest(unittest.TestCase):
    def test_invalid_values_fall_back(self):
        self.assertEqual(task_schedule.settings({}), CONF)
        self.assertFalse(task_schedule.settings({"ADAPTER_TASK_SCHEDULE": "maybe"})["enabled"])
        self.assertFalse(task_schedule.settings({"ADAPTER_TASK_SCHEDULE": "off"})["enabled"])
        conf = task_schedule.settings({"ADAPTER_SCHEDULE_CATCHUP_HOURS": "x",
                                       "ADAPTER_SCHEDULE_MAX_PER_USER": "-1",
                                       "ADAPTER_SCHEDULE_MIN_LEAD_MINUTES": "5"})
        self.assertEqual((conf["catchup_hours"], conf["max_per_user"], conf["min_lead_minutes"]),
                         (12.0, 0, 5))


if __name__ == "__main__":
    unittest.main()
