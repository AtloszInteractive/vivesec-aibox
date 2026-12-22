"""The start-up comparison of the box's files with the graph: what it sends, what
it drops and, above all, when it must not drop anything."""
import hashlib
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import corpus
import graph
import graph_catchup
from drivestore import DriveStore, StoreError
from meta import MetaMirror

ROOM = "/storage/drives/ops"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class FakeGraph:
    """Documents by path; reads every file it is sent unless `unreadable`."""
    enabled = True

    def __init__(self):
        self.docs, self.received, self.unreadable, self.errors = {}, [], set(), []

    def post(self, path, body, timeout=None):
        if path == "/ingest/status":
            return {"queued": 0}
        if path == "/graph/document/list":
            if self.errors:
                raise graph.GraphError(self.errors.pop(0), {"error": "no"})
            return {"documents": [[corpus.corpus_id_of_path(p), p, d]
                                  for p, d in self.docs.items()]}
        if path == "/ingest/document":
            import base64
            raw = base64.b64decode(body["content_b64"])
            self.received.append((body["source_path"], raw))
            if body["source_path"] not in self.unreadable:
                self.docs[body["source_path"]] = sha(raw)
        elif path == "/graph/document/drop_tree":
            self.docs.pop(body["path"], None)
        return {"ok": True}


class CatchUpTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = temp.name
        self.store = DriveStore(os.path.join(temp.name, "files"), prefix="/storage/drives")
        self.store.make_dirs(ROOM)
        self.mirror = MetaMirror()
        self.graph = FakeGraph()
        self.lock = False
        for name in ("same", "changed", "missing"):
            self.put(name, name.encode())
        self.graph.docs = {ROOM + "/same.txt": sha(b"same"), ROOM + "/changed.txt": sha(b"old"),
                           ROOM + "/deleted.txt": sha(b"deleted"),
                           "/storage/drives/other/synced.txt": sha(b"x")}

    def disk(self, name):
        return os.path.join(self.temp, "files", "rooms", "ops", name + ".txt")

    def put(self, name, raw, mirror=True):
        with open(self.disk(name), "wb") as handle:
            handle.write(raw)
        if mirror:
            self.mirror.upsert("%s/%s.txt" % (ROOM, name), True, 1, len(raw))

    def catchup(self):
        # A new adapter: nothing of the forwarder's queue survived.
        self.forward = graph.Forwarder(self.graph, lambda p: {}, 1 << 20, 1 << 10,
                                       retry_seconds=0.01)
        return graph_catchup.CatchUp(
            self.graph, self.forward, self.store, self.mirror,
            lambda p: p.startswith(ROOM + "/"), corpus.corpus_id_of_path,
            lambda c, p: corpus.doc_id_of("t", c, p), locked=lambda: self.lock,
            state_path=os.path.join(self.temp, "state.json"), idle_wait=0.01, retry_seconds=0.01)

    def run_once(self, catchup=None):
        out = (catchup or self.catchup()).run()
        end = time.time() + 5
        while self.forward.stats()["pending"] and time.time() < end:
            time.sleep(0.01)
        return out

    def test_missing_changed_and_deleted_files_are_made_up_for(self):
        self.assertEqual({"checked": 3, "missing": 1, "changed": 1, "deleted": 1, "given_up": 0},
                         self.run_once())
        self.assertEqual({ROOM + "/same.txt": sha(b"same"), ROOM + "/changed.txt": sha(b"changed"),
                          ROOM + "/missing.txt": sha(b"missing"),
                          "/storage/drives/other/synced.txt": sha(b"x")}, self.graph.docs)
        self.graph.received.clear()
        self.assertEqual({"checked": 3, "missing": 0, "changed": 0, "deleted": 0, "given_up": 0},
                         self.run_once())
        self.assertEqual([], self.graph.received)

    def assert_nothing_dropped(self):
        self.assertEqual(0, self.run_once()["deleted"])
        self.assertIn(ROOM + "/deleted.txt", self.graph.docs)

    def test_a_disk_that_looks_empty_drops_nothing(self):
        shutil.rmtree(os.path.join(self.temp, "files", "rooms", "ops"))
        self.assert_nothing_dropped()
        self.assertIn(ROOM + "/same.txt", self.graph.docs)

    def test_an_empty_mirror_drops_nothing(self):
        self.mirror.clear()
        self.assert_nothing_dropped()

    def test_a_file_only_one_side_misses_is_kept(self):
        self.mirror.upsert(ROOM + "/deleted.txt", True, 1, 7)
        self.assert_nothing_dropped()
        self.mirror.drop_tree(ROOM + "/deleted.txt")
        self.put("deleted", b"deleted", mirror=False)
        self.assert_nothing_dropped()

    def test_an_unreadable_disk_drops_nothing(self):
        with mock.patch.object(self.store, "kind", side_effect=StoreError("x", "io", 503)):
            self.assert_nothing_dropped()

    def test_a_locked_storage_is_waited_for_and_stops_a_running_pass(self):
        catchup = self.catchup()
        self.lock = True
        with mock.patch.object(catchup.cancel, "wait",
                               side_effect=lambda t: setattr(self, "lock", False)) as wait:
            self.assertEqual(1, self.run_once(catchup)["deleted"])
        self.assertTrue(wait.called)
        self.graph.docs[ROOM + "/deleted.txt"] = sha(b"deleted")
        catchup, rooms = self.catchup(), self.store.rooms

        def locks_now():
            self.lock = True
            return rooms()
        with mock.patch.object(self.store, "rooms", locks_now):
            self.assertEqual(0, self.run_once(catchup)["deleted"])
        self.assertIn(ROOM + "/deleted.txt", self.graph.docs)

    def test_a_file_the_graph_cannot_read_is_given_up_until_it_changes(self):
        self.graph.unreadable.add(ROOM + "/missing.txt")
        outs = [self.run_once() for _ in range(graph_catchup.ATTEMPTS + 2)]
        self.assertEqual([1, 1, 1, 0, 0], [o["missing"] for o in outs])
        self.assertEqual([0, 0, 0, 1, 1], [o["given_up"] for o in outs])
        with open(os.path.join(self.temp, "state.json"), encoding="utf-8") as handle:
            self.assertNotIn("missing", handle.read())  # no file names in it
        self.put("missing", b"a new version")
        self.assertEqual(1, self.run_once()["missing"])

    def test_a_file_replaced_or_deleted_while_it_is_sent(self):
        read, todo = self.store.read_bytes, []

        def reads_then(path):
            raw = read(path)
            if path.endswith("/missing.txt") and todo and todo[0]():
                todo.pop(0)
            return raw
        # The first read is the comparison, the second the one that is sent.
        todo[:] = [lambda: True, lambda: self.put("missing", b"replaced meanwhile") or True]
        with mock.patch.object(self.store, "read_bytes", reads_then):
            self.run_once()
        self.assertEqual(sha(b"replaced meanwhile"), self.graph.docs[ROOM + "/missing.txt"])
        del self.graph.docs[ROOM + "/missing.txt"]
        todo[:] = [lambda: True, lambda: os.remove(self.disk("missing")) or True]
        with mock.patch.object(self.store, "read_bytes", reads_then):
            self.run_once()
        self.assertNotIn(ROOM + "/missing.txt", self.graph.docs)

    def test_a_graph_away_is_waited_for_an_older_one_is_left_alone(self):
        self.graph.errors = [503, 503]
        self.assertEqual(1, self.run_once()["missing"])
        self.graph.errors = [404]
        self.assertIsNone(self.run_once())


if __name__ == "__main__":
    unittest.main()
