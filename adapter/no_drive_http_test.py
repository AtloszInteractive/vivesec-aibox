"""A ViVeSecBox may open the app outside any drive and name only the bare
prefix (`VVS-Drive: /storage/drives/`). That is no drive at all: the handshake
still loads the app, every drive-bound call answers 403 no_drive, and nothing
is widened to the drives under the prefix."""
import base64
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch


def vvs(path):
    return base64.urlsafe_b64encode(path.encode("utf-8")).decode("ascii")


class NoDriveHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {
            "ADAPTER_PKI_DIR": cls.temp.name + "/pki",
            "ADAPTER_FILES_DIR": cls.temp.name + "/files",
            "ADAPTER_FEEDBACK_DIR": cls.temp.name + "/feedback",
            "ADAPTER_JOBS_DIR": cls.temp.name + "/jobs",
            "ADAPTER_SESSION_DIR": cls.temp.name + "/sessions",
            "ADAPTER_STORAGE_MODE": "off",
            "ADAPTER_META_PATH": "",
        }):
            import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.prefix = self.service.corpus.norm(self.service.corpus.DRIVE_PREFIX)
        rag = patch.object(self.service, "_rag_call",
                           side_effect=AssertionError("must not reach the RAG"))
        rag.start()
        self.addCleanup(rag.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, drive, body=None):
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.server.server_port, path),
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method="GET" if body is None else "POST",
            headers={"Content-Type": "application/json", "VVS-User": "u-root",
                     "VVS-Drive": vvs(drive)})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_the_handshake_loads_without_a_drive(self):
        for drive in (self.prefix + "/", self.prefix):
            status, body = self.call("/api/v1/ui/init", drive)
            self.assertEqual(status, 200)
            self.assertIs(body["drive_selected"], False)
            self.assertEqual(body["drive"], "")
            self.assertEqual(body["user"], "u-root")
        status, body = self.call("/api/v1/ui/init", self.prefix + "/finance/")
        self.assertEqual(status, 200)
        self.assertIs(body["drive_selected"], True)
        self.assertEqual(body["drive"], self.prefix + "/finance/")

    def test_drive_bound_calls_are_refused_not_widened(self):
        drive = self.prefix + "/"
        for path, body in (("/api/v1/ui/scope", None), ("/api/v1/ui/files", None),
                           ("/api/v1/ui/insight", None),
                           ("/api/v1/ui/files/children", {"path": self.prefix + "/finance"}),
                           ("/api/v1/ui/query", {"query": "budget"}),
                           ("/api/v1/ui/ask", {"query": "budget"}),
                           ("/api/v1/ui/conversations/list", {})):
            with self.subTest(path=path):
                status, payload = self.call(path, drive, body)
                self.assertEqual(status, 403)
                self.assertEqual(payload["error"], "no_drive")

    def test_a_drive_outside_the_prefix_is_a_clean_error(self):
        status, payload = self.call("/api/v1/ui/scope", "/etc/")
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])

    def test_the_session_end_is_acknowledged(self):
        status, payload = self.call("/api/v1/ui/end", self.prefix + "/")
        self.assertEqual((status, payload), (200, {"ok": True}))


if __name__ == "__main__":
    unittest.main()
