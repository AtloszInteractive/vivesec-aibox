"""F2: the schedule store (schedstore.py): the (user, drive) key, atomic writes."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import schedstore

DRIVE = "/storage/drives/finance"


class ScheduleStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = schedstore.ScheduleStore(self.dir.name)

    def test_only_the_owner_key_sees_a_schedule(self):
        record = self.store.create("anna", DRIVE + "/", {"title": "Heti", "created": 1})
        sid = record["schedule_id"]
        self.assertEqual(record["drive"], DRIVE)
        self.assertEqual(self.store.get("anna", DRIVE, sid)["title"], "Heti")
        self.assertIsNone(self.store.get("bela", DRIVE, sid))
        self.assertIsNone(self.store.get("anna", "/storage/drives/other", sid))
        self.assertIsNone(self.store.update("bela", DRIVE, sid, state="paused"))
        self.assertFalse(self.store.delete("bela", DRIVE, sid))
        self.assertEqual([r["schedule_id"] for r in self.store.list("anna", DRIVE)], [sid])
        self.assertEqual(self.store.list("bela", DRIVE), [])
        self.assertIsNone(self.store.get("anna", DRIVE, "../" + sid))
        self.assertEqual(self.store.update("anna", DRIVE, sid, state="paused")["state"], "paused")
        self.assertEqual(self.store.count_for("anna"), 1)
        self.assertTrue(self.store.delete("anna", DRIVE, sid))
        self.assertEqual(self.store.all(), [])

    def test_a_failed_write_keeps_the_old_record(self):
        sid = self.store.create("anna", DRIVE, {"title": "Heti", "created": 1})["schedule_id"]
        with patch.object(schedstore.json, "dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.update("anna", DRIVE, sid, title="Uj")
        self.assertEqual(self.store.get("anna", DRIVE, sid)["title"], "Heti")
        leftovers = [name for _, _, files in os.walk(self.dir.name) for name in files
                     if name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_a_broken_file_is_skipped_and_a_reopened_store_reads_the_rest(self):
        kept = self.store.create("anna", DRIVE, {"title": "A", "created": 2})
        broken = self.store.create("anna", DRIVE, {"title": "B", "created": 1})
        path = self.store._path("anna", DRIVE, broken["schedule_id"])
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        again = schedstore.ScheduleStore(self.dir.name)
        self.assertEqual([r["schedule_id"] for r in again.all()], [kept["schedule_id"]])
        with open(self.store._path("anna", DRIVE, kept["schedule_id"]), encoding="utf-8") as h:
            self.assertEqual(json.load(h)["title"], "A")

    def test_the_directory_defaults_beside_the_job_store(self):
        env = {"ADAPTER_JOBS_DIR": os.path.join(self.dir.name, "jobs") + "/"}
        self.assertEqual(schedstore.ScheduleStore.from_env(env).root,
                         os.path.join(self.dir.name, "schedules"))
        self.assertFalse(schedstore.ScheduleStore.from_env({}).enabled())
        self.assertFalse(schedstore.ScheduleStore.from_env(
            dict(env, ADAPTER_SCHEDULES_DIR="off")).enabled())


if __name__ == "__main__":
    unittest.main()
