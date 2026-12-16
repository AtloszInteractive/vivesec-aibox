import base64
import contextlib
import io
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import deck_render_client as client

PNG = b"\x89PNG\r\n\x1a\nslide"


class FakeRenderer:
    def __init__(self, status=200, reply=None):
        self.status = status
        self.reply = reply if reply is not None else {"pages": [base64.b64encode(PNG + b"1").decode(),
                                                                base64.b64encode(PNG + b"2").decode()]}
        self.seen = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                owner.seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                body = json.dumps(owner.reply).encode()
                self.send_response(owner.status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class DeckRenderClientTest(unittest.TestCase):
    def fake(self, **kwargs):
        renderer = FakeRenderer(**kwargs)
        self.addCleanup(renderer.close)
        return renderer

    def test_pictures_come_back_in_order(self):
        fake = self.fake()
        pages = client.DeckRenderer(fake.url, 5).render(b"PK-deck", width=640)
        self.assertEqual(pages, [PNG + b"1", PNG + b"2"])
        path, headers, body = fake.seen[0]
        self.assertEqual((path, headers["X-Render-Width"], body), ("/render", "640", b"PK-deck"))

    def test_off_refused_and_failures_give_none(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(client.DeckRenderer.from_env({}).enabled)
            remote = client.DeckRenderer.from_env({"ADAPTER_DECK_RENDER_URL": "http://10.0.0.5:8086"})
            self.assertFalse(remote.enabled)
            self.assertIsNone(remote.render(b"deck"))
            for bad in ("https://127.0.0.1:8086", "http://127.0.0.1:8086/x", "ftp://127.0.0.1"):
                self.assertFalse(client.DeckRenderer(bad).enabled, bad)
            self.assertEqual(client.DeckRenderer.from_env({"ADAPTER_DECK_RENDER_TIMEOUT": "x"}).timeout,
                             client.DEFAULT_TIMEOUT)
            self.assertIsNone(self.fake_client(status=503, reply={"error": "busy"}).render(b"deck"))
            self.assertIsNone(self.fake_client(reply={"pages": ["!!"]}).render(b"deck"))
            self.assertIsNone(self.fake_client(reply={"pages": [base64.b64encode(b"GIF89a").decode()]}).render(b"d"))
            self.assertIsNone(self.fake_client(reply={"pages": []}).render(b"deck"))
            closed = client.DeckRenderer("http://127.0.0.1:1", 2)
            self.assertIsNone(closed.render(b"deck"))
            self.assertFalse(closed.healthy())
        self.assertIn("refused", err.getvalue())
        self.assertIn("503 busy", err.getvalue())

    def fake_client(self, **kwargs):
        return client.DeckRenderer(self.fake(**kwargs).url, 5)

    def test_an_abort_event_cuts_a_render_that_never_answers(self):
        # AK16 follow-up: a stuck LibreOffice kept the task's deck phase for the full time-out
        quiet = threading.Event()
        self.addCleanup(quiet.set)

        class Silent(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                quiet.wait(10)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Silent)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        renderer = client.DeckRenderer("http://127.0.0.1:%d" % httpd.server_address[1], 30)
        abort = threading.Event()
        threading.Timer(0.3, abort.set).start()
        started = time.monotonic()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(renderer.render(b"deck", abort=abort))
        self.assertLess(time.monotonic() - started, 5)

    def test_the_seconds_given_lower_the_time_out_and_a_set_event_asks_nothing(self):
        quiet = threading.Event()
        self.addCleanup(quiet.set)

        class Silent(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                quiet.wait(10)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Silent)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        renderer = client.DeckRenderer("http://127.0.0.1:%d" % httpd.server_address[1], 30)
        started = time.monotonic()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(renderer.render(b"deck", seconds=1))
        self.assertLess(time.monotonic() - started, 6)
        done = threading.Event()
        done.set()
        self.assertIsNone(renderer.render(b"deck", abort=done))


if __name__ == "__main__":
    unittest.main()
