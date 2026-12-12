"""Reindexing a drive (AG8): the run bookkeeping and the loop (reindex.py)."""
import threading
import unittest

import reindex

DRIVE = "/storage/drives/cases"


def quiet(_message):
    pass


class RunTest(unittest.TestCase):
    def setUp(self):
        self.runs = reindex.Runs(clock=lambda: 100.0)
        self.runs.begin(DRIVE, "anna")

    def go(self, steps, index, drop=lambda path: None, cancel=None):
        reindex.run(self.runs, DRIVE, lambda _drive: steps, index, drop, cancel, log=quiet)
        return self.runs.get(DRIVE)

    def test_every_outcome_is_counted_and_a_bad_file_does_not_stop_the_drive(self):
        def index(path):
            if path.endswith("bad.pdf"):
                raise RuntimeError("unreadable")
            return {"status": {"a.pdf": "indexed", "gone.pdf": "gone"}.get(
                path.rsplit("/", 1)[-1], "stored")}

        run = self.go([(reindex.INDEX, DRIVE + "/a.pdf"), (reindex.INDEX, DRIVE + "/bad.pdf"),
                       (reindex.INDEX, DRIVE + "/gone.pdf"), (reindex.INDEX, DRIVE + "/x.dotx"),
                       (reindex.DROP, DRIVE + "/old.pdf")], index)
        self.assertEqual(run["status"], reindex.DONE)
        self.assertEqual((run["total"], run["processed"]), (5, 5))
        self.assertEqual((run["indexed"], run["failed"], run["removed"], run["skipped"]),
                         (1, 1, 2, 1))
        self.assertEqual(run["errors"], [{"path": DRIVE + "/bad.pdf", "error": "unreadable"}])

    def test_an_abort_ends_the_run_with_its_reason(self):
        def index(path):
            raise reindex.Abort("no_channel")

        run = self.go([(reindex.INDEX, DRIVE + "/a.pdf"), (reindex.INDEX, DRIVE + "/b.pdf")], index)
        self.assertEqual((run["status"], run["error"], run["processed"]),
                         (reindex.FAILED, "no_channel", 0))

    def test_a_failing_plan_fails_the_run(self):
        def plan(_drive):
            raise OSError("disk")

        reindex.run(self.runs, DRIVE, plan, lambda p: {}, lambda p: None, log=quiet)
        self.assertEqual(self.runs.get(DRIVE)["status"], reindex.FAILED)

    def test_cancel_stops_between_files(self):
        cancel = threading.Event()
        seen = []

        def index(path):
            seen.append(path)
            cancel.set()
            return {"status": "indexed"}

        run = self.go([(reindex.INDEX, DRIVE + "/a.pdf"), (reindex.INDEX, DRIVE + "/b.pdf")],
                      index, cancel=cancel)
        self.assertEqual((run["status"], seen), (reindex.CANCELLED, [DRIVE + "/a.pdf"]))

    def test_one_run_per_drive(self):
        with self.assertRaises(reindex.Busy):
            self.runs.begin(DRIVE, "bela")
        self.runs.begin(DRIVE + "2", "bela")
        self.runs.update(DRIVE, status=reindex.RUNNING)
        with self.assertRaises(reindex.Busy):
            self.runs.begin(DRIVE, "bela")
        self.runs.finish(DRIVE, reindex.DONE)
        self.assertEqual(self.runs.begin(DRIVE, "bela")["by"], "bela")


if __name__ == "__main__":
    unittest.main()
