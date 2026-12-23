import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import video_client

ID = "a" * 32


class Service:
    def __init__(self):
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, value, binary=False):
                data = value if binary else json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                owner.requests.append((self.command, self.path, dict(self.headers)))
                if self.path == "/health":
                    self.reply(200, {"ok": True})
                elif self.path == "/videos":
                    self.reply(200, {"videos": [{"id": ID}]})
                elif self.path.endswith("/thumbs/0"):
                    self.reply(200, b"jpeg", True)
                elif self.path.endswith("/thumbs/1"):
                    self.reply(404, {"error": "not_found"})
                elif self.path.endswith("/transcript"):
                    self.reply(409, {"error": "not_ready"})
                else:
                    self.reply(404, {"error": "not_found"})

            def do_PUT(self):
                data = self.rfile.read(int(self.headers["Content-Length"]))
                owner.requests.append((self.command, self.path, dict(self.headers), data))
                status, result = owner.put_response
                self.reply(status, result)

            def do_POST(self):
                data = self.rfile.read(int(self.headers["Content-Length"]))
                owner.requests.append((self.command, self.path, dict(self.headers), json.loads(data)))
                self.reply(200, {"image": [], "speech": [], "searched": 0, "skipped": []})

            def do_DELETE(self):
                self.reply(503, {"error": "storage"})

        self.put_response = (202, {"state": "queued"})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()


class VideoClientTest(unittest.TestCase):
    def setUp(self):
        self.service = Service()
        self.addCleanup(self.service.close)
        self.client = video_client.VideoClient(self.service.url, "k" * 32)

    def test_loopback_only(self):
        for bad in ("http://example.com", "https://127.0.0.1", "http://127.0.0.1/a",
                    "http://user@localhost", "http://localhost/#fragment"):
            self.assertFalse(video_client.VideoClient(bad, "x" * 32).enabled, bad)
        self.assertTrue(self.client.enabled)

    def test_endpoints_and_refusals(self):
        self.assertTrue(self.client.health()["ok"])
        self.assertNotIn("X-Video-Key", self.service.requests[-1][2])
        self.assertEqual([{"id": ID}], self.client.list())
        self.assertIsNone(self.client.status(ID))
        self.assertEqual(b"jpeg", self.client.thumb(ID, 0))
        self.assertIsNone(self.client.thumb(ID, 1))
        with self.assertRaises(video_client.VideoError) as error:
            self.client.transcript(ID)
        self.assertEqual("not_ready", error.exception.code)
        with self.assertRaises(video_client.VideoUnavailable):
            self.client.delete(ID)

    def test_stream_and_search(self):
        self.client.put(ID, io.BytesIO(b"abc"), 3, transcript=True, language="hu")
        _, path, headers, body = self.service.requests[-1]
        self.assertEqual(("/videos/" + ID, b"abc"), (path, body))
        self.assertEqual(("on", "hu", "3", "k" * 32),
                         (headers["X-Video-Transcript"], headers["X-Video-Language"],
                          headers["Content-Length"], headers["X-Video-Key"]))
        self.client.search([], "x", ["image"], 10)
        self.assertEqual([], self.service.requests[-1][3]["video_ids"])

    def test_malformed_id_never_reaches_service(self):
        count = len(self.service.requests)
        with self.assertRaises(video_client.VideoError):
            self.client.status("../secret")
        self.assertEqual(count, len(self.service.requests))

    def test_capacity_refusal_keeps_service_error_code(self):
        for status, code in ((503, "queue_full"), (507, "no_space")):
            self.service.put_response = (status, {"error": code})
            with self.assertRaises(video_client.VideoUnavailable) as failure:
                self.client.put(ID, io.BytesIO(b""), 0)
            self.assertEqual(code, failure.exception.code)

    def test_early_refusal_is_read_during_streaming(self):
        answered = threading.Event()
        release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_PUT(self):
                data = b'{"error":"too_large"}'
                self.send_response(413)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()
                answered.set()
                release.wait(5)

        class Stream:
            def read(self, n):
                if not answered.wait(2):
                    raise RuntimeError("test timed out")
                return b"x" * n

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = video_client.VideoClient("http://127.0.0.1:%d" % server.server_address[1],
                                              "x" * 32)
            with self.assertRaises(video_client.VideoError) as error:
                client.put(ID, Stream(), 8 * 1024 * 1024)
            self.assertEqual("too_large", error.exception.code)
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
