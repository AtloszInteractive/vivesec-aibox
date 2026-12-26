"""Reindexing a drive over HTTP (AG8): who may start it, what it sends through
the index (new, changed, removed, `_kizart` files), one run at a time, the audit
entry, and the ViVeSecBox drive's ws-fs path. The RAG, the scheduler's model and
the box are fakes."""
import io
import os
import threading
import time
import unittest
from unittest.mock import patch

import reindex
import wsfs
from store_http_test import OTHER, ROOM, StandaloneHttpCase

LIST = "/api/v1/ui/admin/reindex/list"
START = "/api/v1/ui/admin/reindex/start"


class ReindexHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(self.service, "REINDEX", reindex.Runs())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store.create_room("cases")

    def admin(self, method, path, body=None, **who):
        who.setdefault("drive", ROOM + "/")
        return self.call(method, path, body, **who)

    def put(self, name, data=b"text"):
        path = os.path.join(self.store.root, "rooms", "cases", *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return ROOM + "/" + name

    def wait_run(self, drive=ROOM, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            run = self.service.REINDEX.get(drive)
            if run and run["status"] not in reindex.ACTIVE:
                return run
            time.sleep(0.02)
        self.fail("the run did not finish: %r" % self.service.REINDEX.get(drive))

    def test_only_an_administrator_starts_it(self):
        self.put("a.txt")
        for path, body in ((LIST, {}), (START, {"drive": ROOM})):
            status, answer = self.admin("POST", path, body, roles=("analyst",))
            self.assertEqual((status, answer.get("error")), (403, "forbidden"), path)
        self.assertEqual(self.rag.calls, [])
        self.assertIsNone(self.service.REINDEX.get(ROOM))

    def test_an_unknown_drive_is_refused(self):
        self.put("a.txt")
        for drive in (OTHER, "", ROOM + "/a.txt", ROOM + "/../other", "/etc"):
            status, answer = self.admin("POST", START, {"drive": drive})
            self.assertEqual((status, answer.get("error")), (404, "unknown drive"), drive)
        self.assertEqual(self.rag.calls, [])

    def test_the_drive_is_listed_with_its_run(self):
        self.mirror.upsert(ROOM + "/a.txt", file=True, mtime=1, size=4)
        status, body = self.admin("POST", LIST, {})
        self.assertEqual(status, 200)
        self.assertEqual([(d["drive"], d["kind"], d["files"], d["run"]) for d in body["drives"]],
                         [(ROOM, "store", 1, None)])

    def test_the_listing_counts_files_without_queueing_for_the_mirror_per_file(self):
        # AK26: a sync persists the mirror under its lock on every write; a
        # listing that took the lock once per file waited minutes behind it.
        for i in range(200):
            self.mirror.upsert("%s/f/%d.txt" % (ROOM, i), file=True, mtime=1, size=1)
        self.mirror.upsert(ROOM + "/f", file=False, mtime=1, size=0)
        self.mirror.upsert(ROOM + " dev/x.txt", file=True, mtime=1, size=1)
        lock, taken = self.mirror._lock, []

        class Counting:
            def __enter__(self):
                taken.append(1)
                return lock.__enter__()

            def __exit__(self, *exc):
                return lock.__exit__(*exc)

        with patch.object(self.mirror, "_lock", Counting()):
            status, body = self.admin("POST", LIST, {})
        self.assertEqual(status, 200)
        files = {d["drive"]: d["files"] for d in body["drives"]}
        self.assertEqual(files[ROOM], 200)
        self.assertLess(len(taken), 20)

    def test_a_slow_answer_is_marked_in_the_request_log(self):
        log = io.StringIO()
        with patch.object(self.service, "SLOW_REQUEST_S", 0.0), patch("sys.stderr", log):
            self.admin("POST", LIST, {})
            self.admin("POST", "/api/v1/ui/poll", {"job_id": "x", "timeout": 0})
        lines = log.getvalue().splitlines()
        self.assertTrue(any("reindex/list" in l and " slow=" in l for l in lines), lines)
        self.assertFalse(any("/ui/poll" in l and " slow=" in l for l in lines), lines)

    def test_new_changed_removed_and_excluded_files_go_through_the_sync_path(self):
        kept = self.put("a.txt", b"changed text")
        excluded = self.put("_kizart/leiro.txt", b"description")
        stale = ROOM + "/deleted.txt"
        self.mirror.upsert(kept, file=True, mtime=1, size=1)
        self.mirror.upsert(stale, file=True, mtime=1, size=1)
        status, body = self.admin("POST", START, {"drive": ROOM})
        self.assertEqual((status, body["ok"]), (202, True), body)
        run = self.wait_run()
        self.assertEqual((run["status"], run["total"], run["indexed"], run["removed"],
                          run["failed"]), (reindex.DONE, 3, 2, 1, 0), run)
        self.assertEqual(sorted(self.rag.paths("/index/upsert/file/check")), sorted([kept, excluded]))
        self.assertEqual(self.rag.paths("/index/drop/tree"), [stale])
        self.assertIsNone(self.mirror.get(stale))
        self.assertIsNotNone(self.mirror.get(excluded))
        status, events = self.admin("GET", "/api/v1/ui/admin/events")
        actions = [(e["action"], e["path"]) for e in events["events"]]
        self.assertIn(("reindex_start", ROOM), actions)
        self.assertIn(("reindex_done", ROOM), actions)
        done = next(e for e in events["events"] if e["action"] == "reindex_done")
        self.assertEqual(done["indexed"], 2)
        self.assertIn("total_seconds", done["summary"])
        self.assertIn("rag_seconds", done["summary"])

    def test_failed_run_event_contains_the_summary(self):
        self.put("a.txt")
        self.service.REINDEX.begin(ROOM, "anna")
        with patch.object(self.service, "_reindex_plan",
                          return_value=[(reindex.INDEX, ROOM + "/a.txt")]),                 patch.object(self.service, "_store_reindex_file",
                             side_effect=reindex.Abort("storage_locked")):
            self.service._reindex_worker(ROOM, None, "anna")
        _, events = self.admin("GET", "/api/v1/ui/admin/events")
        failed = next(e for e in events["events"] if e["action"] == "reindex_failed")
        self.assertEqual(failed["error"], "storage_locked")
        self.assertIn("total_seconds", failed["summary"])

    def test_a_file_that_arrived_since_the_plan_is_not_dropped(self):
        stale = ROOM + "/late.txt"
        self.mirror.upsert(stale, file=True, mtime=1, size=1)
        self.put("late.txt")
        self.service._reindex_drop(stale)
        self.assertEqual(self.rag.paths("/index/drop/tree"), [])

    def test_one_run_per_drive(self):
        self.put("a.txt")
        release, entered = threading.Event(), threading.Event()

        def slow(path):
            entered.set()
            release.wait(10)
            return {"status": "indexed"}

        with patch.object(self.service, "_store_index", slow):
            status, _ = self.admin("POST", START, {"drive": ROOM})
            self.assertEqual(status, 202)
            self.assertTrue(entered.wait(10))
            status, body = self.admin("POST", START, {"drive": ROOM})
            self.assertEqual((status, body["error"]), (409, "already_running"))
            self.assertEqual(body["run"]["status"], reindex.RUNNING)
            release.set()
            self.wait_run()
        status, _ = self.admin("POST", START, {"drive": ROOM})
        self.assertEqual(status, 202)
        self.wait_run()

    def test_a_locked_storage_refuses_the_start(self):
        self.put("a.txt")
        with patch.object(self.service, "_PRESENCE_LOST", [True]):
            status, _ = self.admin("POST", START, {"drive": ROOM})
        self.assertEqual(status, 503)
        self.assertIsNone(self.service.REINDEX.get(ROOM))


class FakeChannel:
    def __init__(self, files=None, error=None, down=False):
        self.files, self.error, self.down, self.asked = files or {}, error, down, []

    def connected(self):
        return not self.down

    def get_file(self, user, path, timeout=30.0):
        self.asked.append((user, path))
        if self.down:
            raise wsfs.ChannelError("no ws-fs channel connected")
        if path in self.files:
            return {}, self.files[path]
        return {"error": self.error or "not-found"}, b""


class BoxDriveTest(StandaloneHttpCase):
    """A ViVeSecBox drive: its files come over ws-fs as the administrator's box user."""

    BOX = "/storage/drives/reseller"

    def setUp(self):
        super().setUp()
        patcher = patch.object(self.service, "REINDEX", reindex.Runs())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mirror.upsert(self.BOX, file=False, mtime=None, size=None)
        for name in ("a.pdf", "_kizart/leiro.pdf", "gone.pdf"):
            self.mirror.upsert(self.BOX + "/" + name, file=True, mtime=7, size=3)
        self.mirror.upsert(self.BOX + "/_kizart", file=False, mtime=None, size=None)

    def use(self, channel):
        patcher = patch.object(self.service, "WSFS", channel)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(self.service, "_store_holds", lambda path: False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_plan_lists_the_announced_files_only(self):
        self.use(FakeChannel())
        self.assertEqual(self.service._reindex_plan(self.BOX),
                         [(reindex.INDEX, self.BOX + "/_kizart/leiro.pdf"),
                          (reindex.INDEX, self.BOX + "/a.pdf"),
                          (reindex.INDEX, self.BOX + "/gone.pdf")])

    def test_a_file_is_fetched_as_the_box_user_and_indexed_with_the_announced_metadata(self):
        channel = FakeChannel({self.BOX + "/a.pdf": b"%PDF-1.4 x"})
        self.use(channel)
        result = self.service._box_index(self.BOX + "/a.pdf", "vvs-9")
        self.assertEqual(result["status"], "indexed")
        self.assertEqual(channel.asked, [("vvs-9", self.BOX + "/a.pdf")])
        check = [b for p, b in self.rag.calls if p == "/index/upsert/file/check"][0]
        self.assertEqual((check["path"], check["size"], check["mtime"]), (self.BOX + "/a.pdf", 3, 7))
        self.assertIn("/index/upsert/file/content/", self.rag.calls[-1][0])
        self.assertGreater(result["reindex_metrics"]["fetch_seconds"], 0.0)
        self.assertGreaterEqual(result["reindex_metrics"]["rag_seconds"], 0.0)
        self.assertEqual(result["reindex_metrics"]["chunks"], 2)

    def test_a_file_the_box_no_longer_has_is_dropped(self):
        self.use(FakeChannel())
        result = self.service._box_index(self.BOX + "/gone.pdf", "vvs-9")
        self.assertEqual(result["status"], "gone")
        self.assertIn("fetch_seconds", result["reindex_metrics"])
        self.assertEqual(self.rag.paths("/index/drop/tree"), [self.BOX + "/gone.pdf"])
        self.assertIsNone(self.mirror.get(self.BOX + "/gone.pdf"))

    def test_a_refusal_of_the_box_keeps_the_file_and_fails_it(self):
        self.use(FakeChannel(error="permission"))
        with self.assertRaises(RuntimeError):
            self.service._box_index(self.BOX + "/a.pdf", "vvs-9")
        self.assertEqual(self.rag.calls, [])
        self.assertIsNotNone(self.mirror.get(self.BOX + "/a.pdf"))

    def test_a_missing_channel_aborts_the_run(self):
        self.use(FakeChannel(down=True))
        with self.assertRaises(reindex.Abort) as caught:
            self.service._box_index(self.BOX + "/a.pdf", "vvs-9")
        self.assertEqual(caught.exception.code, "no_channel")

    def test_start_needs_the_channel(self):
        self.use(FakeChannel(down=True))
        status, body = self.call("POST", START, {"drive": self.BOX}, drive=self.BOX + "/", drives=(self.BOX + "/",))
        self.assertEqual((status, body["error"]), (503, "no_channel"))
        self.assertIsNone(self.service.REINDEX.get(self.BOX))

    def test_a_run_reads_the_drive_over_the_channel_as_the_caller(self):
        channel = FakeChannel({self.BOX + "/a.pdf": b"%PDF-1.4 x",
                               self.BOX + "/_kizart/leiro.pdf": b"%PDF-1.4 y"})
        self.use(channel)
        status, body = self.call("POST", START, {"drive": self.BOX}, drive=self.BOX + "/", drives=(self.BOX + "/",))
        self.assertEqual(status, 202, body)
        deadline = time.time() + 10
        while self.service.REINDEX.get(self.BOX)["status"] in reindex.ACTIVE:
            self.assertLess(time.time(), deadline)
            time.sleep(0.02)
        run = self.service.REINDEX.get(self.BOX)
        self.assertEqual((run["status"], run["indexed"], run["removed"], run["failed"]),
                         (reindex.DONE, 2, 1, 0), run)
        self.assertEqual({user for user, _ in channel.asked}, {"anna"})


if __name__ == "__main__":
    unittest.main()
