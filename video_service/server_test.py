import http.client
import errno
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import server
import launch
import settings
import storage


A, B, C = "a" * 32, "b" * 32, "c" * 32
KEY = "k" * 32


class AnalysisStub:
    @staticmethod
    def index_version(fps):
        return "stub-fps-%g" % fps

    class TextEncoder:
        def __init__(self, threads):
            self.threads = threads

        def text(self, query):
            return [1.0, 0.0]


def config(folder):
    value = settings.settings({"VIDEO_KEY": KEY, "VIDEO_DATA_DIR": folder})
    value["timeout"] = 0.15
    return value


def queued(store, video_id, transcript="off"):
    token = store.reserve(video_id, None)
    try:
        with open(os.path.join(token["dir"], "input"), "wb") as stream:
            stream.write(b"video")
        store.finish_upload(video_id, token, transcript, "auto")
    finally:
        store.end_upload(video_id, token)


def ready(store, video_id, text="fehér furgon", version=None):
    queued(store, video_id, "on")
    directory = store._dir(video_id)
    output = os.path.join(directory, "result")
    os.mkdir(output)
    os.mkdir(os.path.join(output, "thumbs"))
    with open(os.path.join(output, "thumbs", "0.jpg"), "wb") as stream:
        stream.write(b"jpeg")
    result = {"video": {"seconds": 2.0, "width": 320, "height": 240, "codec": "h264"},
              "transcript": "ready", "language": "hu", "labels": [], "thumbs": 1,
              "segments": [{"start": 0.0, "end": 1.0, "text": text}],
              "index_version": version or store.version}
    with open(os.path.join(output, "result.json"), "w", encoding="utf-8") as stream:
        json.dump(result, stream)
    with open(os.path.join(output, "vectors.npz"), "wb") as stream:
        stream.write(b"mock")
    record = store.records[video_id]
    record.update(state="ready", progress=100, **{k: result[k] for k in
                  ("video", "transcript", "language", "labels", "thumbs", "index_version")})
    store._save(record)
    os.unlink(os.path.join(directory, "input"))


def wait_state(store, video_id, states):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = store.get(video_id)["state"]
        if state in states:
            return state
        time.sleep(0.01)
    raise AssertionError("worker did not reach expected state")


class HTTPTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = server.Application(config(self.tmp.name), AnalysisStub, start_worker=False)
        self.httpd = server.Server(("127.0.0.1", 0), self.app)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        self.app.store.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, key=KEY, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        fields = dict(headers or {})
        if key is not None:
            fields["X-Video-Key"] = key
        connection.request(method, path, body=body, headers=fields)
        response = connection.getresponse()
        body = response.read()
        status = response.status
        connection.close()
        return status, json.loads(body) if body.startswith(b"{") else body

    def test_auth_health_and_invalid_ids(self):
        self.assertEqual(self.request("GET", "/health", key=None)[0], 200)
        self.assertEqual(self.request("GET", "/videos", key=None)[0], 401)
        self.assertEqual(self.request("GET", "/videos", key="wrong")[0], 401)
        self.assertEqual(self.request("GET", "/videos")[1], {"videos": []})
        with patch.object(self.app.store, "get", side_effect=AssertionError("disk touched")):
            for video_id in ("a" * 31, "A" * 32, "..", "g" * 32):
                self.assertEqual(self.request("GET", "/videos/" + video_id)[0], 404)

    def test_search_requires_an_explicit_well_formed_list(self):
        for request in ({"query": "hello"}, {"video_ids": "all", "query": "hello"},
                        {"video_ids": [A, "wrong"], "query": "hello"}):
            self.assertEqual(self.request("POST", "/search", json.dumps(request))[0], 400)
        status, result = self.request("POST", "/search", json.dumps({"video_ids": [], "query": "x"}))
        self.assertEqual(status, 200)
        self.assertEqual(result["searched"], 0)
        self.assertEqual(result["image"], [])

    def test_speech_search_is_scoped_and_skips_stale(self):
        ready(self.app.store, A)
        ready(self.app.store, B)
        ready(self.app.store, C, version="old")
        query = {"video_ids": [A, C], "query": "feher fur", "sources": ["speech"]}
        status, result = self.request("POST", "/search", json.dumps(query))
        self.assertEqual(status, 200)
        self.assertEqual([hit["video_id"] for hit in result["speech"]], [A])
        self.assertEqual(result["skipped"], [{"id": C, "why": "stale"}])
        self.assertEqual(self.request("GET", "/videos/" + C + "/thumbs/0")[1], b"jpeg")
        self.assertEqual(self.request("GET", "/videos/" + C + "/transcript")[0], 200)

    def test_upload_duplicate_queue_limit_and_delete(self):
        self.app.config["max_queue"] = 1
        self.assertEqual(self.request("PUT", "/videos/" + A, b"abc")[0], 202)
        self.assertEqual(self.request("PUT", "/videos/" + A, b"abc")[0], 409)
        self.assertEqual(self.request("PUT", "/videos/" + B, b"abc")[0], 503)
        self.assertEqual(self.request("DELETE", "/videos/" + A)[1], {"deleted": True})
        self.assertEqual(self.request("DELETE", "/videos/" + A)[1], {"deleted": False})
        self.assertEqual(self.request("PUT", "/videos/" + A, b"abc")[0], 202)

    def test_refusals_reach_a_client_sending_a_large_body(self):
        body = b"x" * (4 * 1024 * 1024)
        cases = ((401, None, None), (409, KEY, storage.StoreError(409, "exists")),
                 (413, KEY, None), (503, KEY, storage.StoreError(503, "queue_full")),
                 (507, KEY, storage.StoreError(507, "no_space")))
        for expected, key, error in cases:
            with self.subTest(status=expected):
                self.app.config["max_bytes"] = len(body) - 1 if expected == 413 else len(body)
                with patch.object(self.app.store, "reserve", side_effect=error):
                    status, result = self.request("PUT", "/videos/" + A, body, key=key)
                self.assertEqual(status, expected)
                self.assertIn("error", result)

    def test_write_failure_during_large_upload_reaches_client(self):
        class FullDisk(io.BytesIO):
            def write(self, data):
                raise OSError(errno.ENOSPC, "private file")

        body = b"x" * (4 * 1024 * 1024)
        with patch.object(server, "open", return_value=FullDisk(), create=True), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            status, result = self.request("PUT", "/videos/" + A, body)
        self.assertEqual((status, result), (507, {"error": "no_space"}))
        self.assertNotIn("private", stderr.getvalue())
        self.assertEqual(self.app.store.list(), [])

    def test_overload_reply_survives_when_rejection_workers_are_full(self):
        for _ in range(server._CONNECTIONS):
            self.httpd.slots.acquire()
        for _ in range(8):
            self.httpd.rejection_slots.acquire()
        try:
            status, result = self.request("PUT", "/videos/" + A, b"x" * (4 * 1024 * 1024))
            self.assertEqual((status, result), (503, {"error": "overload"}))
        finally:
            for _ in range(8):
                self.httpd.rejection_slots.release()
            for _ in range(server._CONNECTIONS):
                self.httpd.slots.release()

    def test_text_model_is_loaded_before_health_and_searches_wait(self):
        self.assertIsInstance(self.app.encoder, AnalysisStub.TextEncoder)
        self.assertTrue(self.request("GET", "/health")[1]["ok"])
        self.app.search_slots.acquire()
        self.app.search_slots.acquire()
        result = []
        request = {"video_ids": [], "query": "test"}
        thread = threading.Thread(target=lambda: result.append(self.app.search(request)))
        thread.start()
        time.sleep(0.1)
        self.assertTrue(thread.is_alive())
        self.app.search_slots.release()
        thread.join(3)
        self.app.search_slots.release()
        self.assertFalse(thread.is_alive())
        self.assertEqual(result[0]["searched"], 0)
        self.app.search_slots.acquire()
        self.app.search_slots.acquire()
        try:
            with patch.object(server, "_SEARCH_WAIT", 0.01):
                with self.assertRaises(storage.StoreError) as caught:
                    self.app.search(request)
            self.assertEqual(caught.exception.code, "busy")
        finally:
            self.app.search_slots.release()
            self.app.search_slots.release()

    def test_internal_failure_logs_only_safe_diagnostic(self):
        with patch.object(self.app.store, "get", side_effect=ValueError("private filename and query")), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            status, body = self.request("GET", "/videos/" + A)
        self.assertEqual((status, body), (503, {"error": "internal"}))
        line = stderr.getvalue()
        self.assertIn("id=" + A, line)
        self.assertIn("reason=internal", line)
        self.assertIn("type=ValueError", line)
        self.assertIn("location=", line)
        self.assertNotIn("private", line)
        self.assertNotIn("filename", line)
        self.assertNotIn("query", line)

    def test_early_body_is_removed(self):
        connection = socket.create_connection(("127.0.0.1", self.httpd.server_port), timeout=5)
        try:
            request = ("PUT /videos/%s HTTP/1.0\r\nX-Video-Key: %s\r\n"
                       "Content-Length: 9\r\n\r\nabc" % (A, KEY)).encode("ascii")
            connection.sendall(request)
            connection.shutdown(socket.SHUT_WR)
            result = bytearray()
            while True:
                data = connection.recv(4096)
                if not data:
                    break
                result.extend(data)
            self.assertIn(b"400", result)
            self.assertIn(b'"incomplete"', result)
            self.assertEqual(self.app.store.list(), [])
            self.assertEqual(os.listdir(self.app.store.incoming), [])
        finally:
            connection.close()

    def test_delete_cancels_pending_upload_before_reupload(self):
        connection = socket.create_connection(("127.0.0.1", self.httpd.server_port), timeout=5)
        try:
            request = ("PUT /videos/%s HTTP/1.0\r\nX-Video-Key: %s\r\n"
                       "Content-Length: 100\r\n\r\nold" % (A, KEY)).encode("ascii")
            connection.sendall(request)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                with self.app.store.cv:
                    if A in self.app.store.pending:
                        break
                time.sleep(0.01)
            else:
                self.fail("upload was not reserved")
            self.assertEqual(self.request("DELETE", "/videos/" + A)[1], {"deleted": True})
            self.assertEqual(self.request("PUT", "/videos/" + A, b"new")[0], 202)
            with open(os.path.join(self.app.store._dir(A), "input"), "rb") as stream:
                self.assertEqual(stream.read(), b"new")
        finally:
            connection.close()


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_launcher_execs_exact_analysis_interface_only_after_gate(self):
        argv = ["launch.py", "input", "output", '{"fps":1}']
        with patch.object(sys, "argv", argv), \
             patch.object(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b"1"))), \
             patch.object(os, "execv") as execute:
            launch.main()
            executable, arguments = execute.call_args.args
            self.assertEqual(executable, sys.executable)
            self.assertTrue(arguments[1].endswith("analysis.py"))
            self.assertEqual(arguments[2:], argv[1:])
        with patch.object(sys, "argv", argv), \
             patch.object(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b""))), \
             patch.object(os, "execv") as execute:
            self.assertEqual(launch.main(), 2)
            execute.assert_not_called()

    def test_group_reaped_before_release(self):
        process = types.SimpleNamespace(pid=123456, wait=Mock())
        with patch.object(storage, "_can_isolate", return_value=True), \
             patch.object(storage.os, "killpg", return_value=None, create=True) as kill, \
             patch.object(storage.signal, "SIGKILL", 9, create=True), \
             patch.object(storage, "_wait_for_exit"), \
             patch.object(storage, "_group_members", return_value=[process.pid]):
            # Bypass construction: _reap_group needs no instance state.
            storage.Store._reap_group(object.__new__(storage.Store), process)
        process.wait.assert_called_once_with()
        self.assertEqual(kill.call_count, 1)

    def test_child_diagnostics_ignore_raw_stderr(self):
        private = b"private filename and query\n"
        report = {"reason": "no_space", "diagnostic": {
            "type": "OSError", "location": "analysis.main:12"}}
        stream = io.BytesIO(private + b"VIDEO_FAILURE " + json.dumps(report).encode() + b"\n")
        result = []
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            storage._read_diagnostics(stream, result)
            storage.log_failure(A, result[0]["reason"], diagnostic=result[0]["diagnostic"])
        self.assertEqual(result, [report])
        self.assertIn("reason=no_space type=OSError location=analysis.main:12", stderr.getvalue())
        self.assertNotIn("private", stderr.getvalue())

    def test_restart_waiting_and_twice_interrupted(self):
        store = storage.Store(self.cfg, "v1", start_worker=False)
        queued(store, A)
        queued(store, B)
        with store.cv:
            record = store.records[A]
            record["state"] = "analyzing"
            store._save(record)
        store.close()
        store = storage.Store(self.cfg, "v1", start_worker=False)
        self.assertEqual(store.get(A)["state"], "queued")
        self.assertEqual(store.records[A]["interruptions"], 1)
        self.assertEqual(store.get(B)["state"], "queued")
        with store.cv:
            store.records[A]["state"] = "analyzing"
            store._save(store.records[A])
        store.close()
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            store = storage.Store(self.cfg, "v1", start_worker=False)
        self.assertIn("reason=crashed type=ProcessInterrupted location=storage._recover",
                      stderr.getvalue())
        self.assertEqual(store.get(A)["reason"], "crashed")
        self.assertFalse(os.path.exists(os.path.join(store._dir(A), "input")))
        self.assertEqual(store.get(B)["state"], "queued")
        store.close()

    def test_live_progress_is_monotonic_and_visible_in_list(self):
        store = storage.Store(self.cfg, "v1", start_worker=False)
        try:
            queued(store, A)
            work = os.path.join(store._dir(A), "work-test")
            os.mkdir(work)
            store.active_id, store.active_work = A, work
            store.records[A]["state"] = "analyzing"
            for value, expected in ((10, 10), (35, 35), (5, 35), (100, 35)):
                storage._atomic_json(os.path.join(work, "progress.json"), {"progress": value})
                self.assertEqual(store.get(A)["progress"], expected)
                self.assertEqual(store.list()[0]["progress"], expected)
        finally:
            store.close()

    def test_planned_shutdown_requeues_without_counting_a_crash(self):
        class FakeProcess:
            pid = 123456
            def __init__(self):
                self.event = threading.Event()
                self.stdin = io.BytesIO()
                self.stderr = io.BytesIO()
            def wait(self, timeout=None):
                if not self.event.wait(timeout):
                    raise subprocess.TimeoutExpired("analysis", timeout)
                return -9

        with patch.object(storage, "_can_isolate", return_value=True), \
             patch.object(storage, "_enable_subreaper"), \
             patch.object(storage, "_boot_id", return_value="boot"), \
             patch.object(storage, "_process_start", return_value="start"), \
             patch.object(storage, "_wait_for_exit", side_effect=lambda p, t: p.wait(t)), \
             patch.object(storage.Store, "_signal_group", side_effect=lambda p: p.event.set()), \
             patch.object(storage.Store, "_reap_group", side_effect=lambda p: p.wait()):
            for attempt in range(2):
                self.cfg["timeout"] = 30
                store = storage.Store(self.cfg, "v1", popen=lambda *a, **k: FakeProcess())
                if attempt == 0:
                    queued(store, A)
                self.assertEqual(wait_state(store, A, {"analyzing"}), "analyzing")
                started = time.monotonic()
                store.close()
                self.assertLess(time.monotonic() - started, 5)
                store = storage.Store(self.cfg, "v1", start_worker=False)
                self.assertEqual(store.get(A)["state"], "queued")
                self.assertEqual(store.records[A]["interruptions"], 0)
                self.assertTrue(os.path.isfile(os.path.join(store._dir(A), "input")))
                store.close()

    def test_shutdown_timeout_does_not_wait_forever_for_a_reader(self):
        store = storage.Store(self.cfg, "v1", start_worker=False)
        ready(store, A)
        _, leases = store.acquire([A])
        try:
            with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.assertFalse(store.close(timeout=0.05))
            self.assertIn("reason=shutdown_timeout", stderr.getvalue())
            self.assertFalse(store.lockfile.closed)
        finally:
            store.release(leases)
            self.assertTrue(store.close())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux process group identity")
    def test_restart_refuses_unverifiable_orphan_group(self):
        store = storage.Store(self.cfg, "v1", start_worker=False)
        queued(store, A)
        record = store.records[A]
        record.update(state="analyzing", child_pid=123456,
                      child_boot="boot", child_start="start")
        store._save(record)
        store.close()
        with patch.object(storage, "_boot_id", return_value="boot"), \
             patch.object(storage, "_process_start", return_value=None), \
             patch.object(storage.os, "killpg") as kill:
            store = storage.Store(self.cfg, "v1", start_worker=False)
            self.assertEqual(store.health()["error"], "storage")
            self.assertTrue(os.path.isfile(os.path.join(store._dir(A), "input")))
            self.assertEqual(kill.call_count, 1)
            with self.assertRaises(storage.StoreError):
                store.delete(A)
            store.close()

    def test_duplicate_reservations_and_queue_capacity(self):
        self.cfg["max_queue"] = 1
        store = storage.Store(self.cfg, "v1", start_worker=False)
        token = store.reserve(A, None)
        try:
            with self.assertRaises(storage.StoreError) as error:
                store.reserve(A, None)
            self.assertEqual(error.exception.code, "exists")
            with self.assertRaises(storage.StoreError) as error:
                store.reserve(B, None)
            self.assertEqual(error.exception.code, "queue_full")
        finally:
            store.end_upload(A, token)
            store.close()

    def test_delete_waits_for_read_lease_and_blocks_reupload(self):
        store = storage.Store(self.cfg, "v1", start_worker=False)
        ready(store, A)
        _, leases = store.acquire([A])
        done = threading.Event()
        thread = threading.Thread(target=lambda: (store.delete(A), done.set()))
        thread.start()
        deadline = time.monotonic() + 5
        while A not in store.deleting and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn(A, store.deleting)
        self.assertFalse(done.is_set())
        with self.assertRaises(storage.StoreError):
            store.reserve(A, None)
        store.release(leases)
        thread.join(5)
        self.assertTrue(done.is_set())
        self.assertFalse(os.path.exists(store._dir(A)))
        queued(store, A)
        store.close()

    def test_crash_timeout_success_and_delete_during_analysis(self):
        class FakeProcess:
            def __init__(self, mode):
                self.mode = mode
                self.pid = 123456
                self.event = threading.Event()
                self.stdin = io.BytesIO()
                diagnostic = {"reason": "no_space", "diagnostic": {
                    "type": "OSError", "location": "analysis.main:12"}}
                self.stderr = io.BytesIO(b"VIDEO_FAILURE " + json.dumps(diagnostic).encode() + b"\n"
                                         if mode == "no_space" else b"")

            def wait(self, timeout=None):
                if self.mode == "hang" and not self.event.wait(timeout):
                    raise subprocess.TimeoutExpired("analysis", timeout)
                return 1 if self.mode in ("crash", "no_space") else 0

        for mode in ("success", "crash", "no_space", "timeout", "delete"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                cfg = config(folder)
                if mode == "delete":
                    cfg["timeout"] = 30
                calls = []
                created = threading.Event()

                def popen(args, **kwargs):
                    calls.append((args, kwargs))
                    work = args[3]
                    if mode == "success":
                        with open(os.path.join(work, "result.json"), "w", encoding="utf-8") as f:
                            json.dump({"video": {"seconds": 1, "width": 10, "height": 10,
                                                 "codec": "h264"}, "transcript": "off",
                                       "language": None, "labels": [], "thumbs": 0,
                                       "segments": [], "index_version": "v1"}, f)
                        with open(os.path.join(work, "vectors.npz"), "wb") as f:
                            f.write(b"mock")
                    created.set()
                    return FakeProcess("hang" if mode in ("timeout", "delete") else mode)

                with patch.object(storage, "_can_isolate", return_value=True), \
                     patch.object(storage, "_enable_subreaper"), \
                     patch.object(storage, "_boot_id", return_value="boot"), \
                     patch.object(storage, "_process_start", return_value="start"), \
                     patch.object(storage, "_wait_for_exit", side_effect=lambda p, t: p.wait(t)), \
                     patch.object(storage.Store, "_signal_group", side_effect=lambda p: p.event.set()), \
                     patch.object(storage.Store, "_reap_group", side_effect=lambda p: (p.event.set(), p.wait())[1]):
                    store = storage.Store(cfg, "v1", popen=popen)
                    try:
                        queued(store, A)
                        self.assertTrue(created.wait(5))
                        if mode == "delete":
                            self.assertTrue(store.delete(A))
                            self.assertFalse(os.path.exists(store._dir(A)))
                        else:
                            state = wait_state(store, A, {"ready", "failed"})
                            self.assertEqual(state, "ready" if mode == "success" else "failed")
                            if mode != "success":
                                self.assertEqual(store.get(A)["reason"],
                                                 "timeout" if mode == "timeout" else
                                                 "no_space" if mode == "no_space" else "crashed")
                            self.assertFalse(os.path.exists(os.path.join(store._dir(A), "input")))
                        args, kwargs = calls[0]
                        self.assertTrue(args[1].endswith("launch.py"))
                        child_config = json.loads(args[4])
                        self.assertEqual(set(child_config), {"threads", "fps", "timeout",
                                         "max_pixels", "max_seconds", "transcript", "language"})
                        self.assertNotIn(KEY, args[4])
                        self.assertTrue(kwargs["start_new_session"])
                        self.assertNotIn("VIDEO_KEY", kwargs["env"])
                    finally:
                        store.close()

    def test_selftest_uses_ffmpeg_then_real_search_interface(self):
        seen = {}
        class FakeStore:
            def __init__(self, cfg):
                self.cfg = cfg
            def health(self):
                return {"ok": True}
            def reserve(self, video_id, connection):
                path = os.path.join(self.cfg["data_dir"], "staging")
                os.mkdir(path)
                return {"dir": path}
            def finish_upload(self, video_id, token, transcript, language):
                self.finished = (transcript, language)
            def end_upload(self, video_id, token):
                pass
            def get(self, video_id):
                return {"state": "ready"}
            def close(self):
                pass
        class FakeApp:
            def __init__(self, cfg):
                self.store = FakeStore(cfg)
            def search(self, request):
                seen["search"] = request
                return {"searched": 1, "image": [{"video_id": request["video_ids"][0]}]}
        def fake_run(args, **kwargs):
            seen["ffmpeg"] = (args, kwargs)
            with open(args[-1], "wb") as stream:
                stream.write(b"synthetic")
        with patch.object(server, "Application", FakeApp), \
             patch.object(server.settings, "settings", return_value=self.cfg), \
             patch.object(server.subprocess, "run", side_effect=fake_run):
            self.assertEqual(server.selftest(), 0)
        self.assertEqual(seen["search"]["sources"], ["image"])
        self.assertIn("-protocol_whitelist", seen["ffmpeg"][0])
        self.assertIn("-format_whitelist", seen["ffmpeg"][0])
        self.assertEqual(seen["ffmpeg"][1]["timeout"], 30)


if __name__ == "__main__":
    unittest.main()
