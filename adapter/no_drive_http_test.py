"""When the app is not opened from a ViVeSecBox room that has a drive, the box
names only the bare prefix (`VVS-Drive: /storage/drives/`). That is no drive at
all: nothing is
widened to the drives under the prefix. When the caller is granted drives
(VVS-Other-Drives, the entitlements file, or the drives the box hands a file
over from in the user's name), the first of them becomes the active
drive and a generated file stays on the box; with none granted the handshake
still loads the app and every drive-bound call answers 403 no_drive."""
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

    def call(self, path, drive, body=None, other=None):
        headers = {"Content-Type": "application/json", "VVS-User": "u-root",
                   "VVS-Drive": vvs(drive)}
        if other is not None:
            headers["VVS-Other-Drives"] = vvs("\0".join(other))
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.server.server_port, path),
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method="GET" if body is None else "POST",
            headers=headers)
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

    def test_granted_drives_stand_in_for_the_missing_drive(self):
        finance, legal = self.prefix + "/finance", self.prefix + "/legal"
        status, body = self.call("/api/v1/ui/init", self.prefix + "/",
                                 other=[finance, legal])
        self.assertEqual(status, 200)
        self.assertIs(body["drive_selected"], True)
        self.assertEqual(body["drive"], finance)
        status, body = self.call("/api/v1/ui/scope", self.prefix + "/",
                                 other=[finance, legal])
        self.assertEqual(status, 200)
        self.assertEqual(body["active_drive"], finance)
        self.assertEqual([d["path"] for d in body["drives"]], [finance, legal])

    def test_the_entitlements_file_grants_drives_too(self):
        path = os.path.join(self.temp.name, "entitlements.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"u-root": [self.prefix + "/hr/"]}, handle)
        with patch.object(self.service, "ENTITLEMENTS",
                          self.service.scope.Entitlements(path)):
            status, body = self.call("/api/v1/ui/scope", self.prefix + "/")
        self.assertEqual(status, 200)
        self.assertEqual(body["active_drive"], self.prefix + "/hr")
        self.assertEqual(body["source"], "entitlements")

    def test_a_granted_local_room_is_never_taken_from_the_header(self):
        status, payload = self.call("/api/v1/ui/scope", self.prefix + "/",
                                    other=["/storage/local/Teszt szoba"])
        self.assertEqual((status, payload["error"]), (403, "no_drive"))

    def box_with_files(self, reachable):
        """A synced finance and legal drive; the box hands over a file only
        from the drives in `reachable` (it answers `request` otherwise)."""
        mirror = self.service.MetaMirror()
        for root in ("/finance", "/legal"):
            mirror.upsert(self.prefix + root, file=False, mtime=None, size=None)
            mirror.upsert(self.prefix + root + "/a.txt", file=True, mtime=1, size=5)
        calls = []

        def get_file(user, path, timeout=30.0):
            calls.append((user, path))
            if path.rsplit("/", 1)[0] in reachable:
                return {"type": "get-file"}, b"hello"
            return {"type": "get-file", "error": "request"}, b""

        for target, value in (
                ("MIRROR", mirror),
                ("DRIVE_PROBE", self.service.drive_probe.DriveProbe(
                    self.service._box_probe_fetch, self.service._box_probe_candidates))):
            patcher = patch.object(self.service, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(self.service.WSFS, "get_file", side_effect=get_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_the_box_confirms_the_drives_of_the_user(self):
        finance = self.prefix + "/finance"
        calls = self.box_with_files({finance})
        status, body = self.call("/api/v1/ui/scope", self.prefix + "/")
        self.assertEqual(status, 200)
        self.assertEqual(body["active_drive"], finance)
        self.assertEqual([d["path"] for d in body["drives"]], [finance])
        self.assertEqual(body["source"], "box-probe")
        self.assertEqual(sorted(p for _u, p in calls),
                         [finance + "/a.txt", self.prefix + "/legal/a.txt"])
        self.assertEqual({u for u, _p in calls}, {"u-root"})
        self.call("/api/v1/ui/scope", self.prefix + "/")
        self.assertEqual(len(calls), 2)

    def test_the_box_probe_needs_a_bare_drive_and_can_be_switched_off(self):
        finance = self.prefix + "/finance"
        calls = self.box_with_files({finance})
        status, body = self.call("/api/v1/ui/scope", self.prefix + "/legal/")
        self.assertEqual(status, 200)
        self.assertEqual([d["path"] for d in body["drives"]], [self.prefix + "/legal"])
        self.assertEqual(calls, [])
        with patch.object(self.service, "SCOPE_BOX_PROBE", False):
            status, payload = self.call("/api/v1/ui/scope", self.prefix + "/")
        self.assertEqual((status, payload["error"]), (403, "no_drive"))
        self.assertEqual(calls, [])

    def test_nothing_reachable_is_still_no_drive(self):
        self.box_with_files(set())
        status, payload = self.call("/api/v1/ui/ask", self.prefix + "/", {"query": "x"})
        self.assertEqual((status, payload["error"]), (403, "no_drive"))

    def test_a_generated_file_stays_on_the_box(self):
        put = patch.object(self.service.WSFS, "put_file",
                           side_effect=AssertionError("must not reach a drive"))
        put.start()
        self.addCleanup(put.stop)
        status, body = self.call("/api/v1/ui/save", self.prefix + "/",
                                 {"name": "memo", "text": "hello"},
                                 other=[self.prefix + "/finance"])
        self.assertEqual(status, 200)
        self.assertEqual((body["transferred"], body["stored"], body["reason"]),
                         (False, True, "no-drive"))
        status, listing = self.call("/api/v1/ui/files", self.prefix + "/",
                                    other=[self.prefix + "/finance"])
        self.assertEqual(status, 200)
        self.assertIn(body["name"], [f.get("name") for f in listing["files"]])


if __name__ == "__main__":
    unittest.main()
