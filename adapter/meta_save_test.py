"""MetaMirror persistence: snapshot under the lock, write outside it, debounced."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from meta import MetaMirror  # noqa: E402


class MetaSaveTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "meta.json")

    def tearDown(self):
        try:
            self._tmp.cleanup()
        except OSError:
            pass

    def _read(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_zero_delay_saves_immediately(self):
        m = MetaMirror(self.path)
        m.upsert("a/x.txt", True, 1, 2)
        self.assertIn("a/x.txt", self._read()["docs"])

    def test_debounced_writes_coalesce_and_flush_forces(self):
        m = MetaMirror(self.path, save_delay=30)
        for i in range(50):
            m.upsert("a/f%d.txt" % i, True, i, i)
        self.assertFalse(os.path.exists(self.path))
        m.flush()
        self.assertEqual(len(self._read()["docs"]), 50)
        mtime = os.path.getmtime(self.path)
        m.flush()  # clean: no rewrite
        self.assertEqual(os.path.getmtime(self.path), mtime)
        m._timer.cancel()

    def test_timer_saves_within_delay(self):
        m = MetaMirror(self.path, save_delay=0.1)
        m.upsert("a/x.txt", True, 1, 2)
        for _ in range(50):
            if os.path.exists(self.path):
                break
            time.sleep(0.05)
        self.assertIn("a/x.txt", self._read()["docs"])

    def test_reload_roundtrip_with_acl(self):
        m = MetaMirror(self.path)
        m.upsert("a/x.txt", True, 1, 2)
        m.set_acl("a/x.txt", {"u": ["r"]})
        again = MetaMirror(self.path)
        self.assertEqual(again.get("a/x.txt")["size"], 2)
        self.assertEqual(again.acl_of("a/x.txt"), {"u": ["r"]})

    def test_readers_not_blocked_by_slow_write(self):
        m = MetaMirror(self.path)
        m.upsert("a/x.txt", True, 1, 2)
        import meta
        real_dump = json.dump
        started, release = threading.Event(), threading.Event()

        def slow_dump(*args, **kwargs):
            started.set()
            release.wait(5)
            return real_dump(*args, **kwargs)

        meta.json.dump = slow_dump
        try:
            writer = threading.Thread(target=m.upsert, args=("a/y.txt", True, 1, 2))
            writer.start()
            self.assertTrue(started.wait(5))
            t0 = time.monotonic()
            self.assertIsNotNone(m.get("a/x.txt"))
            m.count_files_under(["a"])
            self.assertLess(time.monotonic() - t0, 1.0)
        finally:
            release.set()
            writer.join()
            meta.json.dump = real_dump

    def test_failed_write_stays_dirty_and_retries(self):
        m = MetaMirror(self.path, save_delay=30)
        m.upsert("a/x.txt", True, 1, 2)
        m._timer.cancel()
        m.persist_path = os.path.join(self._tmp.name, "no", "dir", "meta.json")
        with self.assertRaises(OSError):
            m.flush()
        m.persist_path = self.path
        m.flush()
        self.assertIn("a/x.txt", self._read()["docs"])


if __name__ == "__main__":
    unittest.main()
