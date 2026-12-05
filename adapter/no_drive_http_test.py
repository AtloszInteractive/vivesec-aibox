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


class _AdapterServer(unittest.TestCase):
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
                raw = response.read()
                if response.headers.get_content_type() != "application/json":
                    return response.status, raw
                return response.status, json.loads(raw)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)


class NoDriveHttpTest(_AdapterServer):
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


class DriveChoiceHttpTest(_AdapterServer):
    """R-K5: the user picks the active drive among the granted ones when the
    box named none; re-checked on every request, never widening."""

    def setUp(self):
        super().setUp()
        choices = patch.object(self.service, "DRIVE_CHOICES",
                               self.service.drive_choice.DriveChoices())
        choices.start()
        self.addCleanup(choices.stop)
        self.finance, self.legal = self.prefix + "/finance", self.prefix + "/legal"
        self.both = [self.finance, self.legal]

    def choose(self, drive, other=None, bare=True):
        return self.call("/api/v1/ui/scope/active", self.prefix + "/" if bare else drive,
                         {"drive": drive}, other=self.both if other is None else other)

    def scope(self, other=None):
        return self.call("/api/v1/ui/scope", self.prefix + "/",
                         other=self.both if other is None else other)

    def test_the_chosen_drive_becomes_active(self):
        status, body = self.scope()
        self.assertEqual((body["active_drive"], body["choosable"], body["chosen"]),
                         (self.finance, True, False))
        status, body = self.choose(self.legal + "/")
        self.assertEqual((status, body["active_drive"], body["chosen"]),
                         (200, self.legal, True))
        status, body = self.scope()
        self.assertEqual((body["active_drive"], body["chosen"]), (self.legal, True))
        self.assertEqual([d["path"] for d in body["drives"]], [self.legal, self.finance])
        status, body = self.call("/api/v1/ui/init", self.prefix + "/", other=self.both)
        self.assertEqual(body["drive"], self.legal)

    def test_a_drive_not_granted_is_refused_and_not_stored(self):
        status, body = self.choose(self.prefix + "/hr")
        self.assertEqual(status, 403)
        status, body = self.choose("/etc")
        self.assertEqual(status, 403)
        self.assertEqual(self.scope()[1]["active_drive"], self.finance)

    def test_a_withdrawn_grant_falls_back_to_the_first_granted_drive(self):
        self.assertEqual(self.choose(self.legal)[0], 200)
        status, body = self.scope(other=[self.finance, self.prefix + "/hr"])
        self.assertEqual(status, 200)
        self.assertEqual((body["active_drive"], body["chosen"]), (self.finance, False))
        self.assertEqual([d["path"] for d in body["drives"]],
                         [self.finance, self.prefix + "/hr"])
        # Granted again: the choice applies again, it was never widened.
        self.assertEqual(self.scope()[1]["active_drive"], self.legal)

    def test_a_drive_the_box_names_wins_and_cannot_be_moved(self):
        self.assertEqual(self.choose(self.legal)[0], 200)
        status, body = self.call("/api/v1/ui/scope", self.finance + "/", other=self.both)
        self.assertEqual((body["active_drive"], body["choosable"]), (self.finance, False))
        status, body = self.choose(self.legal, bare=False)
        self.assertEqual((status, body["error"]), (409, "drive_fixed"))

    def test_the_choice_is_per_user(self):
        self.assertEqual(self.choose(self.legal)[0], 200)
        other = patch.object(self.service.drive_choice, "key_of",
                             side_effect=lambda caller: "vvs:someone-else")
        with other:
            self.assertEqual(self.scope()[1]["active_drive"], self.finance)

    def test_an_empty_choice_forgets_it(self):
        self.assertEqual(self.choose(self.legal)[0], 200)
        status, body = self.choose("")
        self.assertEqual((status, body["active_drive"], body["chosen"]),
                         (200, self.finance, False))
        self.assertEqual(self.scope()[1]["active_drive"], self.finance)

    def test_nothing_granted_is_still_no_drive(self):
        status, body = self.choose(self.legal, other=[])
        self.assertEqual((status, body["error"]), (403, "no_drive"))

    def test_the_tile_as_observed_on_the_dev_spark(self):
        # 2026-12-03: the box sends the user's drives in VVS-Other-Drives; from
        # a drive it lists the bare root among them. samplecompany and
        # TesztMappa are synced but not the user's: never offered.
        install, anigo, onedrive = (self.prefix + "/AIBOX Install", self.prefix + "/AniGo",
                                    self.prefix + "/OneDrive")
        probe = patch.object(self.service.WSFS, "get_file",
                             side_effect=AssertionError("the probe must not run"))
        probe.start()
        self.addCleanup(probe.stop)
        listed = [install + "/", anigo + "/", onedrive + "/"]
        status, body = self.scope(other=listed)
        self.assertEqual((status, body["source"], body["choosable"]), (200, "header", True))
        self.assertEqual([d["path"] for d in body["drives"]], [install, anigo, onedrive])
        self.assertEqual([d["name"] for d in body["drives"]], ["AIBOX Install", "AniGo", "OneDrive"])
        for foreign in (self.prefix + "/samplecompany", self.prefix + "/TesztMappa"):
            self.assertEqual(self.choose(foreign, other=listed)[0], 403)
        self.assertEqual(self.choose(anigo, other=listed)[0], 200)
        self.assertEqual(self.scope(other=listed)[1]["active_drive"], anigo)
        from_drive = [self.prefix + "/", install + "/", onedrive + "/"]
        status, body = self.call("/api/v1/ui/scope", anigo + "/", other=from_drive)
        self.assertEqual((status, body["active_drive"], body["choosable"]), (200, anigo, False))
        self.assertEqual(sorted(d["path"] for d in body["drives"]),
                         sorted([install, anigo, onedrive]))
        self.assertEqual(self.choose(install, other=from_drive, bare=False)[1]["error"],
                         "drive_fixed")

    def test_a_file_goes_to_the_chosen_drive(self):
        sent = []

        def put_file(user, drive, name, content, **_kw):
            sent.append((user, drive, name))
            return {"path": drive + "/ViveSec/" + name}

        put = patch.object(self.service.WSFS, "put_file", side_effect=put_file)
        put.start()
        self.addCleanup(put.stop)
        self.assertEqual(self.choose(self.legal)[0], 200)
        status, body = self.call("/api/v1/ui/save", self.prefix + "/",
                                 {"name": "memo", "text": "hello"}, other=self.both)
        self.assertEqual(status, 200)
        self.assertIs(body["transferred"], True)
        self.assertEqual([(u, d) for u, d, _n in sent], [("u-root", self.legal)])

    def threads(self, drive=None, other=None, body=None):
        status, listing = self.call("/api/v1/ui/conversations/list",
                                    drive or self.prefix + "/", body or {},
                                    other=self.both if other is None else other)
        self.assertEqual(status, 200)
        return {c["id"]: c["drives"] for c in listing["conversations"]}, listing["hidden"]

    def test_a_thread_outlives_a_change_of_the_active_drive(self):
        # R-K10: the namespace is the entitled scope, active drive first; a
        # changed active drive must not hide the threads (it did up to .35).
        status, narrowed = self.call("/api/v1/ui/conversations/create", self.prefix + "/",
                                     {"drives": [self.finance]}, other=self.both)
        self.assertEqual(status, 200)
        status, whole = self.call("/api/v1/ui/conversations/create", self.prefix + "/",
                                  {}, other=self.both)
        self.assertEqual(status, 200)
        self.assertEqual(self.choose(self.legal)[0], 200)
        listed, _ = self.threads()
        self.assertEqual(listed[narrowed["conversation"]["id"]], [self.finance])
        self.assertEqual(listed[whole["conversation"]["id"]], [])
        status, got = self.call("/api/v1/ui/conversations/get", self.prefix + "/",
                                {"conversation_id": narrowed["conversation"]["id"]},
                                other=self.both)
        self.assertEqual((status, got["conversation"]["drives"]), (200, [self.finance]))

    def test_threads_of_an_earlier_scope_show_only_within_it(self):
        # Opened from the finance drive alone (an earlier day), then from the
        # root with finance and legal granted, then from legal alone.
        status, made = self.call("/api/v1/ui/conversations/create", self.finance + "/", {},
                                 other=[])
        self.assertEqual(status, 200)
        cid = made["conversation"]["id"]
        listed, _ = self.threads()
        self.assertEqual(listed[cid], [self.finance])
        status, body = self.call("/api/v1/ui/ask", self.prefix + "/",
                                 {"query": "x", "conversation_id": cid}, other=self.both)
        self.assertEqual((status, body["error"], body["drives"]),
                         (409, "conversation_scope_mismatch", [self.finance]))
        listed, hidden = self.threads(self.legal + "/", other=[])
        self.assertNotIn(cid, listed)
        self.assertGreaterEqual(hidden, 1)
        for path in ("get", "rename", "delete"):
            status, _ = self.call("/api/v1/ui/conversations/" + path, self.legal + "/",
                                  {"conversation_id": cid, "title": "t"}, other=[])
            self.assertEqual(status, 404)
        status, body = self.call("/api/v1/ui/ask", self.legal + "/",
                                 {"query": "x", "conversation_id": cid}, other=[])
        self.assertEqual(status, 404)
        status, body = self.call("/api/v1/ui/conversations/rename", self.prefix + "/",
                                 {"conversation_id": cid, "title": "Q4"}, other=self.both)
        self.assertEqual((status, body["title"]), (200, "Q4"))

    def test_a_namespace_an_earlier_build_wrote_is_recovered_once(self):
        hr = self.prefix + "/hr"
        written = self.service.scope.hashed_session_scope((self.legal, self.finance))
        legacy = self.service.chat_policy.history_scope(
            written, self.service.chat_policy.resolve(None))
        made = self.service.SESSIONS.create("u-root", legacy, title="old")
        directory = os.path.join(self.service.SESSIONS.conversations_dir,
                                 self.service.conversations.scope_key("u-root", legacy))
        self.assertFalse(os.path.exists(
            os.path.join(directory, self.service.conversations.SCOPE_FILE)))
        listed, _ = self.threads(other=[self.finance, hr])
        self.assertNotIn(made["id"], listed)
        listed, _ = self.threads(other=[hr, self.finance, self.legal])
        self.assertEqual(listed[made["id"]], [self.finance, self.legal])
        with open(os.path.join(directory, self.service.conversations.SCOPE_FILE),
                  encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["roots"], [self.legal, self.finance])
        listed, _ = self.threads(other=[hr, self.finance, self.legal])
        self.assertEqual(listed[made["id"]], [self.finance, self.legal])

    def test_the_task_list_names_the_drives_holding_other_tasks(self):
        self.service.JOBS.create("elsewhere-task", "u-root", self.legal + "/",
                                 {"origin": "background"})
        self.service.JOBS.update("u-root", self.legal, "elsewhere-task", status="done")
        status, body = self.call("/api/v1/ui/jobs", self.finance + "/", other=self.both)
        self.assertEqual(status, 200)
        self.assertIn({"drive": self.legal, "count": 1}, body["elsewhere"])
        status, body = self.call("/api/v1/ui/jobs", self.finance + "/", other=[])
        self.assertEqual(body["elsewhere"], [])
        status, body = self.call("/api/v1/ui/jobs", self.legal, other=self.both)
        self.assertIn("elsewhere-task", [job["job_id"] for job in body["jobs"]])

    def test_another_granted_drive_is_browsed_without_moving_the_active_one(self):
        # R-K5 3/3: the tile names one drive; the drive panel lists, searches
        # and opens the other granted drives, never one outside the grant.
        hr = self.prefix + "/hr"
        mirror = self.service.MetaMirror()
        for root in (self.finance, self.legal, hr):
            mirror.upsert(root, file=False, mtime=None, size=None)
            mirror.upsert(root + "/a.txt", file=True, mtime=1, size=5)
        reads = []

        def get_file(user, path, timeout=30.0):
            reads.append(path)
            return {"type": "get-file"}, b"hello"

        for patcher in (patch.object(self.service, "MIRROR", mirror),
                        patch.object(self.service.WSFS, "get_file", side_effect=get_file)):
            patcher.start()
            self.addCleanup(patcher.stop)
        named, other = self.finance + "/", [self.legal + "/"]

        status, body = self.call("/api/v1/ui/files/children", named,
                                 {"path": self.legal}, other=other)
        self.assertEqual(status, 200)
        self.assertEqual([e["path"] for e in body["entries"]], [self.legal + "/a.txt"])
        for path in (hr, self.legal + "/../hr", "/etc"):
            with self.subTest(path=path):
                status, _ = self.call("/api/v1/ui/files/children", named,
                                      {"path": path}, other=other)
                self.assertEqual(status, 403)

        def search(drives=None):
            body = {"action": "search", "mode": "files", "query": "files:a.txt"}
            if drives is not None:
                body["drives"] = drives
            return self.call("/api/v1/ui/query", named, body, other=other)

        status, body = search([self.legal])
        self.assertEqual(status, 200)
        self.assertEqual([f["path"] for f in body["files"]], [self.legal + "/a.txt"])
        status, body = search()
        self.assertEqual(sorted(f["path"] for f in body["files"]),
                         [self.finance + "/a.txt", self.legal + "/a.txt"])
        self.assertEqual(search([hr])[0], 403)

        status, _ = self.call("/api/v1/ui/file", named, {"path": self.legal + "/a.txt"},
                              other=other)
        self.assertEqual(status, 200)
        for path in (hr + "/a.txt", self.legal + "/../hr/a.txt"):
            with self.subTest(path=path):
                status, _ = self.call("/api/v1/ui/file", named, {"path": path}, other=other)
                self.assertEqual(status, 403)
        self.assertEqual(reads, [self.legal + "/a.txt"])
        status, body = self.call("/api/v1/ui/scope", named, other=other)
        self.assertEqual((body["active_drive"], body["choosable"]), (self.finance, False))

    def test_the_embedded_viewer_gets_another_drives_file_as_json(self):
        # R-M15: embedded, the UI asks for `encode: "base64"` and reads JSON;
        # the adapter answered raw bytes ("Invalid encoded document response").
        pdf = b"%PDF-1.4\n\x00\xff\xfe binary \x80\n%%EOF"
        reads = []

        def get_file(user, path, timeout=30.0):
            reads.append(path)
            return {"type": "get-file"}, pdf

        mirror = self.service.MetaMirror()
        mirror.upsert(self.legal + "/r.pdf", file=True, mtime=1, size=len(pdf))
        for patcher in (patch.object(self.service, "MIRROR", mirror),
                        patch.object(self.service.WSFS, "get_file", side_effect=get_file)):
            patcher.start()
            self.addCleanup(patcher.stop)
        named, other = self.finance + "/", [self.legal + "/"]
        status, body = self.call("/api/v1/ui/file", named,
                                 {"path": self.legal + "/r.pdf", "encode": "base64"},
                                 other=other)
        self.assertEqual(status, 200)
        self.assertEqual((body["ok"], body["name"], body["content_type"], body["size"]),
                         (True, "r.pdf", "application/pdf", len(pdf)))
        self.assertEqual(base64.b64decode(body["content_b64"]), pdf)
        status, raw = self.call("/api/v1/ui/file", named, {"path": self.legal + "/r.pdf"},
                                other=other)
        self.assertEqual((status, raw), (200, pdf))
        status, body = self.call("/api/v1/ui/file", named,
                                 {"path": self.prefix + "/hr/r.pdf", "encode": "base64"},
                                 other=other)
        self.assertEqual((status, body["ok"]), (403, False))
        self.assertEqual(reads, [self.legal + "/r.pdf"] * 2)


class DriveChoiceStoreTest(unittest.TestCase):
    def test_it_survives_a_restart_and_a_purge_forgets_it(self):
        import drive_choice
        with tempfile.TemporaryDirectory() as temp:
            store = drive_choice.DriveChoices.from_env({"ADAPTER_SESSION_DIR": temp})
            store.set("vvs:a", "/storage/drives/legal/")
            again = drive_choice.DriveChoices.from_env({"ADAPTER_SESSION_DIR": temp})
            self.assertEqual(again.get("vvs:a"), "/storage/drives/legal")
            self.assertIsNone(again.get("local:a"))
            again.purge()
            self.assertIsNone(drive_choice.DriveChoices.from_env(
                {"ADAPTER_SESSION_DIR": temp}).get("vvs:a"))

    def test_pick_only_returns_a_granted_root(self):
        import drive_choice
        granted = ["/storage/drives/a", "/storage/drives/b"]
        self.assertEqual(drive_choice.pick(granted, "/storage/drives/b/"), "/storage/drives/b")
        self.assertIsNone(drive_choice.pick(granted, "/storage/drives/c"))
        self.assertIsNone(drive_choice.pick(granted, ""))


if __name__ == "__main__":
    unittest.main()
