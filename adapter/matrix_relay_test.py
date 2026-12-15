"""The Matrix AI relay of the Office AI tile (matrix_relay.py, P4)."""
import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import integration
import matrix_relay
from store_http_test import StandaloneHttpCase

KEY = b"r" * 64


class FakeGateway(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeGateway.seen.append({"method": self.command, "path": self.path,
                                 "headers": dict(self.headers.items()), "body": body})
        raw = json.dumps({"ok": True, "path": self.path}).encode("utf-8")
        self.send_response(201 if self.command == "POST" else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Gateway", "yes")
        self.end_headers()
        self.wfile.write(raw)

    do_GET = _answer
    do_POST = _answer


class TargetTest(unittest.TestCase):
    def test_only_paths_under_the_prefix_and_never_up(self):
        self.assertEqual(matrix_relay.target("/api/v1/ui/matrix/init?x=1"), "/api/v1/matrix/init?x=1")
        self.assertEqual(matrix_relay.target("/api/v1/ui/matrix/apps/office/files"),
                         "/api/v1/matrix/apps/office/files")
        for path in ("/api/v1/ui/matrix/", "/api/v1/ui/matrix", "/api/v1/ui/init",
                     "/api/v1/ui/matrix/../status", "/api/v1/ui/matrix/a/../../x",
                     "/api/v1/ui/matrix/.hidden", "/api/v1/ui/matrix/a b"):
            self.assertIsNone(matrix_relay.target(path), path)

    def test_settings_that_are_not_safe_turn_the_relay_off(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = temp.name
        good, short = os.path.join(folder, "good"), os.path.join(folder, "short")
        with open(good, "wb") as handle:
            handle.write(KEY + b"\n")
        with open(short, "wb") as handle:
            handle.write(b"x" * 8)
        relay = matrix_relay.Relay.from_env({"ADAPTER_MATRIX_RELAY_URL": "http://127.0.0.1:18476",
                                             "ADAPTER_MATRIX_RELAY_KEY_FILE": good})
        self.assertTrue(relay.enabled)
        self.assertEqual(relay.key, KEY)
        self.assertFalse(matrix_relay.Relay.from_env({}).enabled)
        with patch("sys.stderr"):
            for url, key in (("http://10.0.0.5:18476", good), ("https://127.0.0.1:18476", good),
                             ("http://127.0.0.1", good), ("http://127.0.0.1:18476", short),
                             ("http://127.0.0.1:18476", os.path.join(folder, "missing")),
                             ("", good)):
                relay = matrix_relay.Relay.from_env({"ADAPTER_MATRIX_RELAY_URL": url,
                                                     "ADAPTER_MATRIX_RELAY_KEY_FILE": key})
                self.assertFalse(relay.enabled, (url, key))


class RelayHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        FakeGateway.seen = []
        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), FakeGateway)
        thread = threading.Thread(target=self.gateway.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.gateway.server_close)
        self.addCleanup(self.gateway.shutdown)
        self.mtls = True
        test = self
        relay = matrix_relay.Relay(matrix_relay.urllib.parse.urlsplit(
            "http://127.0.0.1:%d" % self.gateway.server_port), KEY)
        for target, name, value in (
                (self.service, "INTEGRATION", integration.MODE_VIVESECBOX),
                (self.service, "TWO_CHANNEL", True),
                (self.service, "HTTP_SCOPE", self.service.HTTP_SCOPE_PAIRING),
                (self.service, "MATRIX_RELAY", relay),
                (self.service.Handler, "_is_mutual_tls", lambda handler: test.mtls)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_box_user_reaches_the_gateway_as_through_the_front(self):
        status, raw, response = self.request("GET", "/api/v1/ui/matrix/apps?lang=hu", headers={
            "VVS-User": "24MwKCc922222", "VVS-Session": "s1", "VVS-Permissions": "owner",
            "VVS-Drive": "L3N0b3JhZ2UvZHJpdmVzL3gv", "Accept-Language": "hu",
            "X-Matrix-Forward-Key": "forged", "X-Matrix-Client-Verify": "FAILED", "Cookie": "c=1"})
        self.assertEqual((status, json.loads(raw)["path"]), (200, "/api/v1/matrix/apps?lang=hu"))
        self.assertEqual(response.getheader("X-Gateway"), "yes")
        seen = FakeGateway.seen[-1]["headers"]
        self.assertEqual(seen["X-Matrix-Forward-Key"], KEY.decode())
        self.assertEqual(seen["X-Matrix-Client-Verify"], "SUCCESS")
        self.assertEqual(seen["X-Matrix-Peer"], "127.0.0.1")
        self.assertEqual((seen["VVS-User"], seen["VVS-Session"], seen["VVS-Permissions"]),
                         ("24MwKCc922222", "s1", "owner"))
        self.assertEqual(seen["Accept-Language"], "hu")
        for name in ("VVS-Drive", "Cookie"):
            self.assertNotIn(name, seen)

    def test_a_chunked_upload_arrives_whole(self):
        body = b"x" * 200000
        status, raw, _ = self.request("POST", "/api/v1/ui/matrix/store/upload", body=iter([body[:1000], body[1000:]]),
                                      headers={"VVS-User": "24MwKCc922222",
                                               "Content-Type": "application/octet-stream"},
                                      chunked=True)
        self.assertEqual(status, 201)
        seen = FakeGateway.seen[-1]
        self.assertEqual((seen["method"], seen["body"]), ("POST", body))
        self.assertEqual(seen["headers"]["Content-Length"], str(len(body)))

    def test_the_ask_for_errors_in_the_body_goes_on_to_the_gateway(self):
        for body in (b'{"vivesec_errors":"body","q":1}', b'{"vivesec_errors":"body"}'):
            status, _, _ = self.request("POST", "/api/v1/ui/matrix/query", body=body,
                                        headers={"VVS-User": "24MwKCc922222",
                                                 "Content-Type": "application/json"})
            self.assertEqual((status, FakeGateway.seen[-1]["body"]), (201, body))

    def test_nowhere_but_the_paired_box_over_mutual_tls(self):
        self.mtls = False
        self.assertEqual(self.request("GET", "/api/v1/ui/matrix/init")[0], 404)
        self.mtls = True
        with patch.object(self.service, "MATRIX_RELAY", matrix_relay.Relay()):
            self.assertEqual(self.request("GET", "/api/v1/ui/matrix/init")[0], 404)
        with patch.object(self.service, "INTEGRATION", integration.MODE_STANDALONE), \
                patch.object(self.service, "TWO_CHANNEL", False):
            self.assertIn(self.request("GET", "/api/v1/ui/matrix/init")[0], (401, 403, 404))
        self.assertEqual(FakeGateway.seen, [])

    def test_a_local_name_and_a_bad_path_never_leave_the_adapter(self):
        status = self.request("GET", "/api/v1/ui/matrix/init", headers={"VVS-User": "local:anna"})[0]
        self.assertIn(status, (401, 403))
        self.assertEqual(self.request("GET", "/api/v1/ui/matrix/../status")[0], 404)
        self.assertEqual(FakeGateway.seen, [])

    def test_a_gateway_that_is_down_is_a_502(self):
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        relay = matrix_relay.Relay(matrix_relay.urllib.parse.urlsplit("http://127.0.0.1:%d" % port), KEY)
        with patch.object(self.service, "MATRIX_RELAY", relay), patch("sys.stderr"):
            self.assertEqual(self.request("GET", "/api/v1/ui/matrix/init")[0], 502)


if __name__ == "__main__":
    unittest.main()
