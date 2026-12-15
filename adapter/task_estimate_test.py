"""R-A1: the estimated remaining time of a task. Plain numbers, no model."""
import unittest

import task_estimate as te


def finished(seconds, kind="office_task", status="done"):
    return {"request": {"kind": kind}, "status": status, "started": 1000.0,
            "finished": 1000.0 + seconds}


def running(started, done=0, total=0):
    return {"status": "running", "started": started, "progress_done": done,
            "progress_total": total}


class DurationsTest(unittest.TestCase):
    def test_only_finished_tasks_count(self):
        jobs = [finished(60), finished(90, kind="ask"), finished(40, status="error"),
                {"request": {"kind": "office_task"}, "status": "done", "started": None},
                finished(120)]
        self.assertEqual(te.durations(jobs), [60.0, 120.0])

    def test_newest_twenty(self):
        self.assertEqual(len(te.durations([finished(10)] * 30)), te.HISTORY)


class RunningTest(unittest.TestCase):
    def test_no_number_without_data(self):
        out = te.estimate(running(0, done=1, total=5), 0, [], 100)
        self.assertEqual(out, {"known": False, "reason": te.UNKNOWN_RUNNING})

    def test_steps_after_the_second(self):
        out = te.estimate(running(0, done=2, total=6), 0, [], 100)
        # 50 s per step, 4 steps left: 200 s, band 0.7-1.4
        self.assertEqual((out["basis"], out["low"], out["high"]), ("steps", 140, 280))

    def test_every_step_done_gives_no_band(self):
        # AK16: 53 minutes in "Correcting a step" with "under 1 min" shown all along
        out = te.estimate(running(0, done=6, total=6), 0, [], 3180)
        self.assertEqual(out, {"known": False, "reason": te.UNKNOWN_FINISHING})

    def test_every_step_done_takes_the_history_while_it_holds(self):
        past = [600, 700, 800, 900]
        self.assertEqual(te.estimate(running(0, done=6, total=6), 0, past, 300)["basis"],
                         "history")
        self.assertEqual(te.estimate(running(0, done=6, total=6), 0, past, 3180),
                         {"known": False, "reason": te.UNKNOWN_FINISHING})

    def test_history_before_the_steps(self):
        out = te.estimate(running(0, done=0, total=0), 0, [60, 120, 90, 100], 40)
        self.assertEqual(out["basis"], "history")
        self.assertGreater(out["high"], out["low"])
        self.assertLess(out["high"], 120)

    def test_past_the_history_gives_no_band(self):
        out = te.estimate(running(0), 0, [60, 70], 500)
        self.assertEqual(out, {"known": False, "reason": te.UNKNOWN_LONGER})


class QueuedTest(unittest.TestCase):
    def test_no_history_no_number(self):
        self.assertEqual(te.estimate({"status": "queued"}, 1, [60], 0),
                         {"known": False, "reason": te.UNKNOWN_QUEUED})

    def test_grows_with_position(self):
        first = te.estimate({"status": "queued"}, 1, [60, 60, 60, 60], 0)
        third = te.estimate({"status": "queued"}, 3, [60, 60, 60, 60], 0)
        self.assertEqual((first["low"], first["high"]), (60, 120))
        self.assertEqual((third["low"], third["high"]), (180, 240))

    def test_finished_job_has_none(self):
        self.assertIsNone(te.estimate({"status": "done"}, None, [60, 60], 0))


if __name__ == "__main__":
    unittest.main()
