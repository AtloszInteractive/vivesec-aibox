import io
import os
import tempfile
import unittest
from email.message import Message

import video_routes
import video_store


class Scope:
    active_drive = "/room"

    def contains_path(self, path):
        return path.startswith("/room/")


class Store:
    def __init__(self, path):
        self.path = path
        self.stats = 0

    def canonical(self, path):
        return path

    def file_version(self, path):
        self.stats += 1
        s = os.stat(self.path)
        return s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino

    def open_file(self, path):
        f = open(self.path, "rb")
        return f, os.fstat(f.fileno()).st_size


class Handler:
    def __init__(self, payload=None):
        self.payload = payload or {}
        self.headers = Message()
        self.wfile = io.BytesIO()
        self.reply = None
        self.locked = False
        self.visible = lambda p: True

    def _store_context(self):
        return {"user": "u", "scope": Scope(), "access": None,
                "writer": True, "visible": self.visible}

    def _locked_guard(self):
        if self.locked:
            self._send(503, {"ok": False, "error": "storage locked"})
        return self.locked

    def _read_json(self):
        return self.payload

    def _purpose_for(self, payload):
        return {}

    def _send(self, status, body):
        self.reply = (status, body)

    def _send_bytes(self, status, content_type, data, extra_headers=None):
        self.reply = (status, data)

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        pass

    def end_headers(self):
        pass


class Client:
    def __init__(self):
        self.called = 0
        self.after_search = lambda: None

    def search(self, ids, query, sources, top):
        self.called += 1
        self.after_search()
        return {"image": [{"video_id": i, "at": 1} for i in ids + ["f" * 32]],
                "speech": [], "searched": len(ids), "skipped": []}

    def thumb(self, video_id, number):
        self.called += 1
        return b"jpeg"

    def transcript(self, video_id):
        self.called += 1
        return {"segments": []}


class Library:
    enabled = True

    def __init__(self, records):
        self.data = records
        self.client = Client()

    def records(self):
        return [dict(r) for r in self.data]


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "v")
        with open(self.path, "wb") as f:
            f.write(b"abcdefgh")
        self.store = Store(self.path)
        s = os.stat(self.path)
        self.record = {"id": "a" * 32, "path": "/room/v.mp4",
                       "size": s.st_size, "mtime": s.st_mtime_ns, "identity": [s.st_dev, s.st_ino],
                       "status": {"state": "ready"}}
        self.lib = Library([self.record])
        self.logs = []

    def dispatch(self, h, action, method="POST"):
        return video_routes.dispatch(h, method, "/api/v1/ui/video/" + action, self.lib,
                                     self.store, lambda p: True, None,
                                     lambda *a, **k: self.logs.append(a) or True)

    def test_bad_id_never_stats_and_acl_is_rechecked(self):
        h = Handler({"id": "A" * 32})
        self.dispatch(h, "get")
        self.assertEqual((404, "not-found"), (h.reply[0], h.reply[1]["error"]))
        self.assertEqual(0, self.store.stats)
        h = Handler({"id": self.record["id"]})
        h.visible = lambda p: False
        self.dispatch(h, "get")
        self.assertEqual(404, h.reply[0])

    def test_disk_change_and_unsolicited_hits_are_filtered(self):
        h = Handler({"query": "van"})
        self.dispatch(h, "search")
        self.assertEqual([self.record["id"]], [x["id"] for x in h.reply[1]["image"]])
        self.assertEqual(1, len(self.logs))
        def mutate():
            with open(self.path, "ab") as f:
                f.write(b"x")
        self.lib.client.after_search = mutate
        h = Handler({"query": "van"})
        self.dispatch(h, "search")
        self.assertEqual([], h.reply[1]["image"])

    def test_null_ids_do_not_expand_scope(self):
        h = Handler({"query": "van", "ids": None})
        self.dispatch(h, "search")
        self.assertEqual((400, "invalid_request"), (h.reply[0], h.reply[1]["error"]))
        self.assertEqual(0, self.lib.client.called)

    def test_refused_search_is_logged_with_purpose_and_never_sent(self):
        handler = Handler({"query": "roma férfi"})
        handler._purpose_for = lambda _: {"case_ref": "case", "legal_basis": "basis"}
        self.dispatch(handler, "search")
        self.assertEqual((422, {"ok": False, "error": "query_not_allowed"}), handler.reply)
        self.assertEqual(0, self.lib.client.called)
        args, = self.logs
        self.assertEqual(("video:search", {"case_ref": "case", "legal_basis": "basis"},
                          "roma férfi", {"ok": False, "error": "query_not_allowed"}), args[3:])

    def test_video_objects_expose_stale_and_retry_clears_it(self):
        self.lib = video_store.VideoLibrary(os.path.join(self.tmp.name, "registry"), self.lib.client)
        record = self.lib.register(self.record["path"], self.store)
        video_id = record["id"]
        handler = Handler({"id": video_id})
        self.dispatch(handler, "get")
        self.assertIs(handler.reply[1]["video"]["stale"], False)
        self.lib._change(self.lib._current(video_id), status={"state": "ready", "stale": True})
        for action in ("list", "get", "meta", "retry"):
            with self.subTest(action=action):
                handler = Handler({"id": video_id, "camera": "gate", "recorded_at": None})
                self.dispatch(handler, action)
                status, body = handler.reply
                self.assertEqual(200, status)
                video = body["videos"][0] if action == "list" else body["video"]
                self.assertIs(video["stale"], action != "retry")

    def test_lock_and_local_rejection(self):
        h = Handler({"query": "van"})
        h.locked = True
        self.dispatch(h, "search")
        self.assertEqual(503, h.reply[0])
        self.record["status"] = {"state": "failed", "reason": "too_long"}
        for action in ("transcript", "summary"):
            h = Handler({"id": self.record["id"], "start": True})
            self.dispatch(h, action)
            self.assertEqual(409, h.reply[0])
        h = Handler()
        self.dispatch(h, self.record["id"] + "/thumb/1", "GET")
        self.assertEqual(404, h.reply[0])
        h = Handler({"query": "van"})
        self.dispatch(h, "search")
        self.assertEqual([], h.reply[1]["image"])
        self.assertEqual(0, self.lib.client.called)

    def test_cap_and_stream(self):
        h = Handler()
        h.headers["Range"] = "bytes=1-3"
        self.dispatch(h, self.record["id"] + "/stream", "GET")
        self.assertEqual((206, b"bcd"), (h.status, h.wfile.getvalue()))
        self.lib.data = [dict(self.record, id="%032x" % i) for i in range(5001)]
        h = Handler({"query": "van"})
        self.dispatch(h, "search")
        self.assertEqual((409, "too_many_videos"), (h.reply[0], h.reply[1]["error"]))
        self.assertEqual(0, self.lib.client.called)

    def test_stream_refuses_replaced_descriptor_even_with_same_metadata(self):
        other = os.path.join(self.tmp.name, "replacement")
        with open(other, "wb") as f:
            f.write(b"12345678")
        s = os.stat(self.path)
        os.utime(other, ns=(s.st_atime_ns, s.st_mtime_ns))
        def swapping(path):
            f = open(other, "rb")
            return f, os.fstat(f.fileno()).st_size

        self.store.open_file = swapping
        h = Handler()
        self.dispatch(h, self.record["id"] + "/stream", "GET")
        self.assertEqual(404, h.reply[0])
        self.assertEqual(b"", h.wfile.getvalue())

    def test_exception_text_is_not_returned(self):
        self.lib.records = lambda: (_ for _ in ()).throw(OSError("secret"))
        h = Handler()
        self.dispatch(h, "list")
        self.assertEqual((503, {"ok": False, "error": "video_unavailable"}), h.reply)


if __name__ == "__main__":
    unittest.main()
