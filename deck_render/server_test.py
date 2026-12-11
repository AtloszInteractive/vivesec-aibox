import base64
import http.client
import io
import json
import os
import threading
import time
import unittest
import zipfile
from http.server import ThreadingHTTPServer

import server

PNG = b"\x89PNG\r\n\x1a\nfake"


def fake_run(pages=2, soffice_code=0, calls=None, delay=0.0):
    """A runner that writes deck.pdf for soffice and `pages` PNGs for pdftoppm."""
    def run(args, timeout):
        if calls is not None:
            calls.append((args, timeout))
        if delay:
            time.sleep(delay)
        if "--convert-to" in args:
            if not soffice_code:
                outdir = args[args.index("--outdir") + 1]
                with open(os.path.join(outdir, "deck.pdf"), "wb") as handle:
                    handle.write(b"%PDF-1.4")
            return soffice_code, "boom" if soffice_code else ""
        prefix = args[-1]
        for n in range(1, pages + 1):
            with open("%s-%d.png" % (prefix, n), "wb") as handle:
                handle.write(PNG + str(n).encode())
        return 0, ""
    return run


def config(**overrides):
    values = server.settings({})
    values.update(overrides)
    return values


def deck_with_external_link():
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(server.probe_deck())) as source, zipfile.ZipFile(buf, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "ppt/slides/_rels/slide1.xml.rels":
                data = data.replace(b"</Relationships>",
                                    b'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/'
                                    b'officeDocument/2006/relationships/image" Target="http://example.com/x.png"'
                                    b' TargetMode="External"/></Relationships>')
            target.writestr(name, data)
    return buf.getvalue()


class SettingsTest(unittest.TestCase):
    def test_defaults_and_bad_values_fall_back(self):
        values = server.settings({"RENDER_PORT": "x", "RENDER_WIDTH": "99999", "RENDER_MAX_PAGES": "3"})
        self.assertEqual(values["host"], "127.0.0.1")
        self.assertEqual(values["port"], 8086)
        self.assertEqual(values["width"], 1280)
        self.assertEqual(values["max_pages"], 3)


class RenderTest(unittest.TestCase):
    def test_pages_come_back_in_slide_order(self):
        pages, truncated = server.render(server.probe_deck(), config(), run=fake_run(pages=11))
        self.assertEqual(len(pages), 11)
        self.assertFalse(truncated)
        self.assertEqual([page[-2:] for page in pages[:3]], [b"e1", b"e2", b"e3"])
        self.assertTrue(pages[10].endswith(b"11"))

    def test_more_slides_than_the_limit_are_cut_and_flagged(self):
        calls = []
        pages, truncated = server.render(server.probe_deck(), config(max_pages=3),
                                         run=fake_run(pages=4, calls=calls))
        self.assertEqual(len(pages), 3)
        self.assertTrue(truncated)
        args = calls[1][0]
        self.assertEqual(args[args.index("-l") + 1], "4")

    def test_width_is_clamped_and_the_profile_is_private(self):
        calls = []
        server.render(server.probe_deck(), config(), width=50000, run=fake_run(calls=calls))
        soffice, pdftoppm = calls[0][0], calls[1][0]
        self.assertEqual(pdftoppm[pdftoppm.index("-scale-to-x") + 1], str(server.MAX_WIDTH))
        profile = [arg for arg in soffice if arg.startswith("-env:UserInstallation=file:///")]
        self.assertEqual(len(profile), 1)
        self.assertIn("--headless", soffice)

    def test_refusals(self):
        cases = [(b"not a zip", 400, "not_a_presentation"),
                 (_zip({"word/document.xml": b"<w/>"}), 400, "not_a_presentation"),
                 (deck_with_external_link(), 400, "external_link")]
        for data, status, reason in cases:
            calls = []
            with self.assertRaises(server.RenderError) as caught:
                server.render(data, config(), run=fake_run(calls=calls))
            self.assertEqual((caught.exception.status, caught.exception.reason), (status, reason))
            self.assertEqual(calls, [], "LibreOffice must not see a refused deck")
        with self.assertRaises(server.RenderError) as caught:
            server.render(server.probe_deck(), config(max_bytes=10), run=fake_run())
        self.assertEqual(caught.exception.status, 413)

    def test_a_failed_conversion_is_500(self):
        with self.assertRaises(server.RenderError) as caught:
            server.render(server.probe_deck(), config(), run=fake_run(soffice_code=1))
        self.assertEqual(caught.exception.status, 500)
        with self.assertRaises(server.RenderError) as caught:
            server.render(server.probe_deck(), config(), run=fake_run(pages=0))
        self.assertEqual(caught.exception.status, 500)

    def test_the_real_runner_kills_a_command_that_runs_too_long(self):
        import sys
        started = time.monotonic()
        with self.assertRaises(server.RenderError) as caught:
            server.run_command([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
        self.assertEqual(caught.exception.status, 504)
        self.assertLess(time.monotonic() - started, 10)


def _zip(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as package:
        for name, data in parts.items():
            package.writestr(name, data)
    return buf.getvalue()


class HttpTest(unittest.TestCase):
    def start(self, renderer):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(renderer))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def request(self, port, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, json.loads(response.read() or b"{}")
        finally:
            conn.close()

    def test_render_health_and_errors(self):
        calls = []
        port = self.start(server.Renderer(config(), run=fake_run(pages=2, calls=calls)))
        status, body = self.request(port, "GET", "/health")
        self.assertEqual((status, body), (200, {"ok": True, "busy": False}))
        status, body = self.request(port, "POST", "/render", server.probe_deck(), {"X-Render-Width": "640"})
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 2)
        self.assertEqual(base64.b64decode(body["pages"][0]), PNG + b"1")
        self.assertEqual(calls[1][0][calls[1][0].index("-scale-to-x") + 1], "640")
        status, body = self.request(port, "POST", "/render", deck_with_external_link())
        self.assertEqual((status, body), (400, {"error": "external_link"}))
        status, _ = self.request(port, "POST", "/other", b"x")
        self.assertEqual(status, 404)

    def test_a_second_deck_waits_then_gives_up_busy(self):
        renderer = server.Renderer(config(wait=0.2), run=fake_run(delay=1.0))
        port = self.start(renderer)
        first = threading.Thread(target=self.request, args=(port, "POST", "/render", server.probe_deck()))
        first.start()
        for _ in range(100):
            if renderer.busy():
                break
            time.sleep(0.01)
        status, body = self.request(port, "POST", "/render", server.probe_deck())
        first.join()
        self.assertEqual((status, body), (503, {"error": "busy"}))


if __name__ == "__main__":
    unittest.main()
