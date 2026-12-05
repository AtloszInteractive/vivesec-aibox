"""The graph profile editor's calls (E33): /api/v1/ui/graph/profile/set with
dry_run and /profile/template, over HTTP with a mocked graph.

  Push-Location adapter; python -m unittest graph_profile_http_test; Pop-Location
"""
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

import graph


class Graph:
    enabled = True

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def post(self, path, body, timeout=None):
        self.calls.append((path, body))
        answer = self.answers[path]
        if isinstance(answer, graph.GraphError):
            raise answer
        return answer


class ProfileEditorHttpTest(unittest.TestCase):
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
        guard = patch.object(self.service, "GRAPH_ADMINS", frozenset({"hanna"}))
        guard.start()
        self.addCleanup(guard.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body, mock, user="hanna"):
        headers = {"Content-Type": "application/json", "VVS-User": user,
                   "VVS-Drive": base64.urlsafe_b64encode(b"/storage/drives/finance").decode()}
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/v1/ui/graph/%s" % (self.server.server_port, path),
            data=json.dumps(body).encode("utf-8"), headers=headers)
        with patch.object(self.service, "GRAPH", mock):
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

    def test_a_dry_run_reaches_the_graph_as_one(self):
        mock = Graph({"/profile/set": {"ok": True, "profile": {"id": "bv", "version": 8},
                                       "dry_run": True, "reprocess_required": True}})
        status, out = self.call("profile/set", {"profile": {"id": "bv"}, "dry_run": True}, mock)
        self.assertEqual((200, True), (status, out["reprocess_required"]))
        self.assertEqual(("/profile/set", {"profile": {"id": "bv"}, "dry_run": True}),
                         mock.calls[0])
        # Anything but true is a real save.
        self.call("profile/set", {"profile": {"id": "bv"}, "dry_run": "yes"}, mock)
        self.assertIs(False, mock.calls[1][1]["dry_run"])

    def test_the_field_at_fault_comes_back_to_the_editor(self):
        refused = graph.GraphError(400, {"ok": False, "error": "relation_types[3].label needs "
                                                               "at least an English text",
                                         "field": "relation_types[3].label"})
        status, out = self.call("profile/set", {"profile": {}, "dry_run": True},
                                Graph({"/profile/set": refused}))
        self.assertEqual((400, "relation_types[3].label"), (status, out["field"]))

    def test_only_a_graph_administrator_edits_or_reads_a_template(self):
        mock = Graph({"/profile/set": {"ok": True}, "/profile/template": {
            "ok": True, "profile": {"id": "manufacturing"}}})
        for path, body in (("profile/set", {"profile": {}, "dry_run": True}),
                           ("profile/template", {"id": "manufacturing"})):
            status, _ = self.call(path, body, mock, user="lars")
            self.assertEqual(403, status, path)
        self.assertEqual([], mock.calls)
        status, out = self.call("profile/template", {"id": "manufacturing"}, mock)
        self.assertEqual((200, "manufacturing"), (status, out["profile"]["id"]))
        self.assertEqual(("/profile/template", {"id": "manufacturing"}), mock.calls[0])


if __name__ == "__main__":
    unittest.main()
