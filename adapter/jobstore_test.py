import json
import os
import tempfile
import time
import unittest

import jobstore


def _add(store, job_id, origin, age_days=0.0, status="done", user="u", drive="d"):
    request = {} if origin is None else {"origin": origin}
    store.create(job_id, user, drive, request)
    store.update(user, drive, job_id, status=status, created=time.time() - age_days * 86400)


class SweepTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def store(self, **kwargs):
        return jobstore.JobStore(root=self._tmp.name, **kwargs)

    def ids(self, store, user="u", drive="d"):
        return {job["job_id"] for job in store.list(user, drive)}

    def test_chat_questions_do_not_push_tasks_out(self):
        store = self.store(max_per_user=3, task_max_per_user=10)
        for n in range(5):
            _add(store, "t%d" % n, "background", age_days=10 + n)
        for n in range(20):
            _add(store, "c%d" % n, "chat", age_days=n / 100.0)
        store.sweep()
        self.assertEqual({"t%d" % n for n in range(5)}, {i for i in self.ids(store) if i[0] == "t"})
        self.assertEqual(3, len([i for i in self.ids(store) if i[0] == "c"]))

    def test_tasks_outlive_the_chat_retention(self):
        store = self.store(retention_days=7, task_retention_days=30)
        _add(store, "task", "background", age_days=20)
        _add(store, "chat", "chat", age_days=20)
        _add(store, "old-task", "background", age_days=31)
        store.sweep()
        self.assertEqual({"task"}, self.ids(store))

    def test_task_cap_keeps_the_newest_deterministically(self):
        store = self.store(task_max_per_user=3)
        for n in range(6):
            _add(store, "t%d" % n, "background", age_days=n)
        store.sweep()
        self.assertEqual({"t0", "t1", "t2"}, self.ids(store))

    def test_cap_counts_across_drives_of_one_user_only(self):
        store = self.store(task_max_per_user=1)
        _add(store, "a", "background", age_days=1, drive="d1")
        _add(store, "b", "background", age_days=0, drive="d2")
        _add(store, "x", "background", age_days=5, user="other")
        store.sweep()
        self.assertEqual({"b"}, self.ids(store, drive="d2"))
        self.assertEqual(set(), self.ids(store, drive="d1"))
        self.assertEqual({"x"}, self.ids(store, user="other"))

    def test_active_jobs_are_never_removed_and_take_no_place(self):
        store = self.store(retention_days=1, max_per_user=1, task_max_per_user=1)
        _add(store, "run", "background", age_days=40, status="running")
        _add(store, "wait", "chat", age_days=40, status="queued")
        _add(store, "done-task", "background", age_days=0)
        _add(store, "done-chat", "chat", age_days=0)
        store.sweep()
        self.assertEqual({"run", "wait", "done-task", "done-chat"}, self.ids(store))

    def test_jobs_without_origin_count_as_chat(self):
        store = self.store(retention_days=7, task_retention_days=30)
        _add(store, "legacy", None, age_days=10)
        _add(store, "legacy-new", None, age_days=1)
        store.sweep()
        self.assertEqual({"legacy-new"}, self.ids(store))

    def test_zero_retention_keeps_until_the_cap(self):
        store = self.store(task_retention_days=0, task_max_per_user=2)
        for n in range(3):
            _add(store, "t%d" % n, "background", age_days=400 + n)
        store.sweep()
        self.assertEqual({"t0", "t1"}, self.ids(store))

    def test_from_env_reads_the_task_budget(self):
        store = jobstore.JobStore.from_env({
            "ADAPTER_JOBS_DIR": self._tmp.name, "ADAPTER_TASK_MAX_PER_USER": "7",
            "ADAPTER_TASK_RETENTION_DAYS": "90"})
        self.assertEqual((7, 90.0), (store.task_max_per_user, store.task_retention_seconds / 86400))
        default = jobstore.JobStore.from_env({"ADAPTER_JOBS_DIR": self._tmp.name})
        self.assertEqual((500, 30.0), (default.task_max_per_user,
                                       default.task_retention_seconds / 86400))
        self.assertTrue(os.path.isdir(self._tmp.name))


class ListCacheTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = jobstore.JobStore(root=self._tmp.name)

    def count_reads(self):
        calls = []
        real = self.store._read

        def counting(path):
            calls.append(path)
            return real(path)
        self.store._read = counting
        return calls

    def test_unchanged_files_are_not_parsed_again(self):
        _add(self.store, "a", "background")
        _add(self.store, "b", "background")
        calls = self.count_reads()
        self.assertEqual(2, len(self.store.list("u", "d")))
        self.assertEqual(2, len(self.store.list("u", "d")))
        self.assertEqual([], calls)

    def test_a_file_changed_behind_the_store_is_read_again(self):
        _add(self.store, "a", "background")
        self.store.list("u", "d")
        path = self.store._path("u", "d", "a")
        job = self.store._read(path)
        job["status"] = "error-written-elsewhere"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(job, handle)
        calls = self.count_reads()
        self.assertEqual("error-written-elsewhere", self.store.list("u", "d")[0]["status"])
        self.assertEqual([path], calls)

    def test_updates_through_the_store_show_in_the_list(self):
        _add(self.store, "a", "background", status="running")
        self.assertEqual("running", self.store.list("u", "d")[0]["status"])
        self.store.finish("u", "d", "a", 200, {"ok": True})
        self.assertEqual("done", self.store.list("u", "d")[0]["status"])

    def test_deleted_and_swept_jobs_disappear(self):
        _add(self.store, "a", "background")
        _add(self.store, "b", "background", age_days=99)
        self.assertEqual({"a", "b"}, {j["job_id"] for j in self.store.list("u", "d")})
        self.assertEqual("deleted", self.store.delete("u", "d", "a"))
        self.assertEqual({"b"}, {j["job_id"] for j in self.store.list("u", "d")})
        self.store.sweep()
        self.assertEqual([], self.store.list("u", "d"))
        self.assertEqual({}, self.store._cache)

    def test_a_file_removed_from_outside_drops_from_the_cache(self):
        _add(self.store, "a", "background")
        self.store.list("u", "d")
        os.remove(self.store._path("u", "d", "a"))
        self.assertEqual([], self.store.list("u", "d"))
        self.assertEqual({}, self.store._cache)


class DriveSpellingTest(unittest.TestCase):
    """R-K10: the box names a drive `/storage/drives/x/`, a drive the adapter
    picked from the granted list is `/storage/drives/x`. The task list must be
    the same whichever way the tile was opened, also for jobs stored earlier."""

    DRIVE = "/storage/drives/samplecompany"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = jobstore.JobStore(root=self._tmp.name)

    def legacy(self, job_id, user="u", drive=DRIVE + "/"):
        """A job as an earlier build stored it: under the raw spelling."""
        directory = os.path.join(self._tmp.name, jobstore.session_key(user, drive))
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, job_id + ".json"), "w", encoding="utf-8") as handle:
            json.dump({"job_id": job_id, "user": user, "drive": drive, "status": "done",
                       "created": time.time(), "request": {"origin": "background"}}, handle)
        return directory

    def test_both_spellings_reach_the_same_jobs(self):
        self.store.create("new", "u", self.DRIVE + "/", {"origin": "background"})
        for spelling in (self.DRIVE, self.DRIVE + "/"):
            self.assertEqual(["new"], [j["job_id"] for j in self.store.list("u", spelling)])
            self.assertIsNotNone(self.store.get("u", spelling, "new"))
        self.assertEqual(self.DRIVE, self.store.get("u", self.DRIVE + "/", "new")["drive"])

    def test_jobs_of_the_old_spelling_are_adopted_once(self):
        old = self.legacy("old")
        self.assertEqual(["old"], [j["job_id"] for j in self.store.list("u", self.DRIVE)])
        self.assertFalse(os.path.exists(old))
        job = self.store.get("u", self.DRIVE + "/", "old")
        self.assertEqual((job["drive"], job["status"]), (self.DRIVE, "done"))
        self.assertIsNotNone(self.store.update("u", self.DRIVE, "old", seen_ts=1.0))
        self.assertEqual(["old"], [j["job_id"] for j in self.store.list("u", self.DRIVE + "/")])

    def test_another_users_or_drives_job_is_not_adopted(self):
        old = self.legacy("theirs", user="u")
        with open(os.path.join(old, "theirs.json"), encoding="utf-8") as handle:
            job = json.load(handle)
        job["drive"] = "/storage/drives/other/"
        with open(os.path.join(old, "theirs.json"), "w", encoding="utf-8") as handle:
            json.dump(job, handle)
        self.assertEqual([], self.store.list("u", self.DRIVE))
        self.assertTrue(os.path.exists(os.path.join(old, "theirs.json")))
        self.legacy("x", user="someone-else")
        self.assertEqual([], self.store.list("u", self.DRIVE))
        self.assertEqual(["x"], [j["job_id"] for j in self.store.list("someone-else", self.DRIVE)])


if __name__ == "__main__":
    unittest.main()
