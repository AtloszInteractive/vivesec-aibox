"""E27 S7 over HTTP: the standalone administration endpoints of the adapter --
rooms, the ACL rules file, the virus definitions and the event log. The RAG
and clamd are fakes."""
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import acl
import updates
import acl_admin
import box_power
import clamd
import integration
from store_http_test import NOW, OTHER, ROOM, FakeScanner, StandaloneHttpCase

PREFIX = "/storage/drives"


class VersionedScanner(FakeScanner):
    reply = "ClamAV 1.4.6/28177/Sun Nov  8 06:23:52 2026"

    def version(self):
        if self.down:
            raise clamd.ScanUnavailable("down")
        return self.reply


class AdminHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.scanner = VersionedScanner()
        patcher = patch.object(self.service, "CLAMD", self.scanner)
        patcher.start()
        self.addCleanup(patcher.stop)

    def admin(self, method, path, body=None, **who):
        who.setdefault("drives", ())
        who.setdefault("drive", ROOM + "/")
        headers = self.headers(**who)
        if not who["drives"]:
            headers.pop("VVS-Drive")
        data = None if body is None else json.dumps(body).encode("utf-8")
        if data is not None:
            headers["Content-Type"] = "application/json"
        status, raw, _ = self.request(method, path, data, headers)
        return status, (json.loads(raw.decode("utf-8")) if raw else {})

    def acl_state(self):
        status, body = self.admin("GET", "/api/v1/ui/admin/acl")
        self.assertEqual(status, 200, body)
        return body

    # -- access ------------------------------------------------------------------
    def test_only_administrators_in_standalone_mode(self):
        paths = (("GET", "/api/v1/ui/admin/system", None), ("GET", "/api/v1/ui/admin/rooms", None),
                 ("GET", "/api/v1/ui/admin/acl", None), ("GET", "/api/v1/ui/admin/events", None),
                 ("POST", "/api/v1/ui/admin/rooms/create", {"name": "x"}),
                 ("POST", "/api/v1/ui/admin/rooms/delete", {"path": ROOM}),
                 ("POST", "/api/v1/ui/admin/acl", {"rules": {}, "base": "x"}))
        for method, path, body in paths:
            status, answer = self.admin(method, path, body, roles=("analyst",))
            self.assertEqual((status, answer.get("error")), (403, "forbidden"), path)
            headers = self.headers()
            headers.pop("VVS-Identity")
            status, _raw, _ = self.request(method, path, json.dumps(body or {}).encode(), headers)
            self.assertEqual(status, 401, path)
            with patch.object(self.service, "INTEGRATION", integration.MODE_VIVESECBOX):
                status, _ = self.admin(method, path, body)
                self.assertEqual(status, 404, path)
        self.assertFalse(os.path.exists(os.path.join(self.store.root, "rooms", "x")))

    def test_an_admin_without_rooms_can_administer(self):
        status, body = self.admin("GET", "/api/v1/ui/admin/rooms")
        self.assertEqual((status, body["rooms"]), (200, []))
        # A drive the token does not grant is still refused.
        status, _ = self.admin("GET", "/api/v1/ui/admin/rooms", drives=(OTHER + "/",))
        self.assertEqual(status, 403)

    def test_an_admin_role_makes_a_graph_admin_on_a_standalone_box_only(self):
        def graph_admin(principals, user="vvs-17ef8b9d7d"):
            handler = self.service.Handler.__new__(self.service.Handler)
            handler._access_ctx = acl.Access(principals, 1, True)
            return handler._is_graph_admin(user)

        with patch.object(self.service, "GRAPH_ADMINS", frozenset({"hanna"})):
            self.assertTrue(graph_admin(["role:admin"]))
            self.assertFalse(graph_admin(["role:analyst"]))
            self.assertTrue(graph_admin(["role:analyst"], user="Hanna"))
            with patch.object(self.service, "INTEGRATION", integration.MODE_VIVESECBOX):
                self.assertFalse(graph_admin(["role:admin"]))

    def test_leaders_may_load_structured_data_but_not_change_the_graph(self):
        class Directory:
            def lookup(self, caller):
                return SimpleNamespace(roles=caller.roles, error=None, source="token")

        def handler(roles):
            h = self.service.Handler.__new__(self.service.Handler)
            h._caller = SimpleNamespace(user="vvs-1", roles=roles, local=False)
            h._access_ctx = acl.Access(["role:" + r for r in roles], 1, True)
            return h

        with patch.object(self.service, "DIRECTORY", Directory()), \
                patch.object(self.service, "GRAPH_ADMINS", frozenset()):
            leader, analyst = handler(["leader"]), handler(["analyst"])
            self.assertEqual((True, False), (leader._can_import("vvs-1"), analyst._can_import("vvs-1")))
            self.assertFalse(leader._is_graph_admin("vvs-1"))
            self.assertTrue(handler(["admin"])._can_import("vvs-1"))
            with patch.object(self.service, "GRAPH_IMPORT_ROLES", frozenset({"leader", "analyst"})):
                self.assertTrue(analyst._can_import("vvs-1"))
            with patch.object(self.service, "GRAPH_IMPORT_ROLES", frozenset()):
                self.assertFalse(leader._can_import("vvs-1"))

    # -- shutting the box down (E70) -----------------------------------------------
    def test_power_from_the_admin_page(self):
        boot = "a1cae9ab-cefd-428a-8947-163eb5088a23"
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)

        def put(name, data):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                json.dump(data, handle)

        put("host.json", {"at": int(time.time()), "boot_id": boot, "enabled": True, "uptime_seconds": 60})
        channel = box_power.PowerChannel(folder, boot_id=boot)
        with patch.object(self.service, "POWER", box_power.PowerChannel(None)):
            status, body = self.admin("GET", "/api/v1/ui/admin/power")
            self.assertEqual((status, body["enabled"]), (200, False))
        with patch.object(self.service, "POWER", channel):
            status, body = self.admin("GET", "/api/v1/ui/admin/power", roles=("analyst",))
            self.assertEqual(status, 403)
            status, body = self.admin("POST", "/api/v1/ui/admin/power/request",
                                      {"action": "poweroff", "mode": "wait"}, roles=("analyst",))
            self.assertEqual(status, 403)
            self.assertFalse(os.path.exists(os.path.join(folder, "request.json")))
            status, body = self.admin("GET", "/api/v1/ui/admin/power")
            self.assertEqual((status, body["host_current"], body["jobs"], body["power"]["phase"]),
                             (200, True, {"running": 0, "queued": 0}, "idle"))
            status, body = self.admin("POST", "/api/v1/ui/admin/power/request", {"action": "reboot", "mode": "wait"})
            self.assertEqual(status, 202, body)
            with open(os.path.join(folder, "request.json"), encoding="utf-8") as handle:
                written = json.load(handle)
            self.assertEqual((written["action"], written["mode"], written["boot_id"]), ("reboot", "wait", boot))
            self.assertEqual(body["pending"]["action"], "reboot")
            os.remove(os.path.join(folder, "request.json"))  # the host took it
            put("state.json", {"phase": "draining", "boot_id": boot, "action": "reboot", "mode": "wait"})
            try:
                self.assertTrue(self.service._power_tick())
                with self.assertRaises(self.service.scheduler.Draining):
                    self.service.HEAVY_SCHEDULER.submit("j", "u", "/d", ("j",))
                with self.assertRaises(self.service.scheduler.Draining):
                    self.service.TASKS.submit("t", "u", "/d", ("t",))
                with open(os.path.join(folder, "jobs.json"), encoding="utf-8") as handle:
                    self.assertEqual(json.load(handle)["running"], 0)
                status, body = self.admin("POST", "/api/v1/ui/admin/update/install", {"version": "26.12.1"})
                self.assertEqual((status, body["error"]), (409, "box_shutting_down"))
                status, body = self.admin("POST", "/api/v1/ui/admin/power/request",
                                          {"action": "poweroff", "mode": "now"})
                self.assertEqual((status, body["error"]), (409, "already_shutting_down"))
            finally:
                put("state.json", {"phase": "cancelled", "boot_id": boot})
                self.assertFalse(self.service._power_tick())
        with open(os.path.join(self.service.STORE.root, "events.jsonl"), encoding="utf-8") as handle:
            events = [json.loads(line)["action"] for line in handle if line.strip()]
        self.assertIn("power_reboot", events)

    def test_license_upload_requires_admin_and_is_audited(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with patch.object(self.service, "UPDATES", updates.UpdateChannel(folder)):
            payload = {"content_b64": "e30="}
            status, _ = self.admin("POST", "/api/v1/ui/admin/update/license", payload, roles=("analyst",))
            self.assertEqual(status, 403)
            status, body = self.admin("POST", "/api/v1/ui/admin/update/license", payload)
            self.assertEqual(status, 202, body)
            self.assertNotIn("license", body["request"])
            with open(os.path.join(folder, "request.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["action"], "license")
        with open(os.path.join(self.service.STORE.root, "events.jsonl"), encoding="utf-8") as handle:
            self.assertIn("update_license", [json.loads(line)["action"] for line in handle if line.strip()])

    # -- system ------------------------------------------------------------------
    def test_system_reports_definition_age(self):
        database_time = 1794119032  # Sun Nov  8 06:23:52 2026 UTC
        with patch.object(time, "time", lambda: database_time + 3 * 86400):
            status, body = self.admin("GET", "/api/v1/ui/admin/system")
        self.assertEqual(status, 200)
        self.assertEqual(body["clamd"], {"reachable": True, "engine": "1.4.6", "database": 28177,
                                         "database_time": database_time, "age_days": 3.0,
                                         "stale": False})
        self.assertEqual((body["max_age_days"], body["scan"]), (7, "required"))
        self.assertTrue(body["acl"]["configured"])
        with patch.object(time, "time", lambda: database_time + 8 * 86400):
            status, body = self.admin("GET", "/api/v1/ui/admin/system")
        self.assertTrue(body["clamd"]["stale"])
        self.scanner.down = True
        status, body = self.admin("GET", "/api/v1/ui/admin/system")
        self.assertEqual((body["clamd"]["reachable"], body["clamd"]["age_days"]), (False, None))

    # -- virus definitions (Y1) -----------------------------------------------------
    def test_virus_definitions_upload_and_install_request(self):
        import base64
        import clamav_defs
        folder = os.path.join(self.dir.name, "updates")
        os.makedirs(folder)
        channel = clamav_defs.DefsChannel(folder)
        with patch.object(self.service, "CLAMAV_DEFS", channel):
            status, body = self.admin("GET", "/api/v1/ui/admin/clamav")
            self.assertEqual((status, body), (200, {"ok": True, "available": False}))
            with open(os.path.join(folder, clamav_defs.STATE), "w") as handle:
                json.dump({"status": "updated", "online": False, "files": {"daily.cvd": 28188}}, handle)
            data = b"ClamAV-VDB:06 Dec 2026 07-11 +0000:28203:1:90:m:d:b:1".ljust(700, b"\0")
            chunk = {"name": "daily.cvd", "offset": 0, "total": len(data),
                     "data": base64.b64encode(data).decode("ascii")}
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/upload", chunk, roles=("analyst",))
            self.assertEqual(status, 403)
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/upload", dict(chunk, data="%%"))
            self.assertEqual((status, body["error"]), (400, "invalid_chunk"))
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/upload", chunk)
            self.assertEqual((status, body["upload"]["version"]), (200, 28203))
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/download", {})
            self.assertEqual((status, body["error"]), (403, "online_off"))
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/install", {})
            self.assertEqual((status, body["request"]["action"], body["pending"]["action"]), (202, "upload", "upload"))
            status, body = self.admin("POST", "/api/v1/ui/admin/clamav/install", {})
            self.assertEqual((status, body["error"]), (409, "request_pending"))
        actions = [e["action"] for e in self.store.tail_events()]
        self.assertIn("clamav_upload", actions)
        self.assertIn("clamav_install", actions)

    # -- the box's time zone (AI26) ---------------------------------------------------
    def test_time_zone_from_the_admin_page(self):
        import box_timezone
        folder = os.path.join(self.dir.name, "updates")
        os.makedirs(folder)
        channel = box_timezone.ZoneChannel(folder, "Etc/UTC")
        with patch.object(self.service, "BOX_TIMEZONE", channel):
            status, body = self.admin("GET", "/api/v1/ui/admin/timezone")
            self.assertEqual((status, body["available"], body["zone"]), (200, False, "Etc/UTC"))
            status, body = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Europe/Berlin"})
            self.assertEqual((status, body["error"]), (404, "timezone_unavailable"))
            with open(os.path.join(folder, box_timezone.STATE), "w") as handle:
                json.dump({"zone": "Europe/Budapest", "conf_zone": "Europe/Budapest", "confirmed": False,
                           "zones": ["Europe/Berlin", "Europe/Budapest"]}, handle)
            status, body = self.admin("GET", "/api/v1/ui/admin/system")
            self.assertEqual((body["timezone"]["zone"], body["timezone"]["confirmed"]), ("Europe/Budapest", False))
            self.assertNotIn("zones", body["timezone"])
            for roles in (("analyst",), ("leader",)):
                status, body = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Europe/Berlin"},
                                          roles=roles)
                self.assertEqual(status, 403)
            with patch.object(self.service, "INTEGRATION", integration.MODE_VIVESECBOX):
                status, _ = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Europe/Berlin"})
                self.assertEqual(status, 404)
            self.assertFalse(os.path.exists(os.path.join(folder, box_timezone.REQUEST)))
            status, body = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Asia/Tokyo"})
            self.assertEqual((status, body["error"]), (400, "unknown_zone"))
            status, body = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Europe/Berlin"})
            self.assertEqual((status, body["pending"]["zone"], body["zones"]),
                             (202, "Europe/Berlin", ["Europe/Berlin", "Europe/Budapest"]))
            with open(os.path.join(folder, box_timezone.REQUEST), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["zone"], "Europe/Berlin")
            status, body = self.admin("POST", "/api/v1/ui/admin/timezone/set", {"zone": "Europe/Budapest"})
            self.assertEqual((status, body["error"]), (409, "request_pending"))
        self.assertIn("timezone_set", [e["action"] for e in self.store.tail_events()])

    # -- rooms -------------------------------------------------------------------
    def test_create_list_and_delete_rooms(self):
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": "Ügyek"})
        self.assertEqual(status, 200, body)
        room = PREFIX + "/Ügyek"
        self.assertEqual(body["room"], {"path": room, "name": "Ügyek", "stored": True,
                                        "indexed": True, "files": 0})
        self.assertEqual(self.store.kind(room), "folder")
        self.assertIn(room, self.rag.paths("/index/upsert/directory"))
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": "Ügyek"})
        self.assertEqual((status, body["error"]), (409, "exists"))
        for bad in ("a/b", "..", ".hidden", "", "x\u202e"):
            status, body = self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": bad})
            self.assertEqual((status, body["error"]), (400, "invalid_path"), bad)
        # A corpus known only from the index is listed too, with its files.
        self.mirror.upsert(OTHER, file=False, mtime=None, size=None)
        self.mirror.upsert(OTHER + "/a.pdf", file=True, mtime=1, size=1)
        status, body = self.admin("GET", "/api/v1/ui/admin/rooms")
        self.assertEqual([(r["name"], r["stored"], r["indexed"], r["files"]) for r in body["rooms"]],
                         [("other", False, True, 1), ("Ügyek", True, True, 0)])
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": OTHER})
        self.assertEqual((status, body["error"]), (409, "not_empty"))
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": OTHER + "/x"})
        self.assertEqual((status, body["error"]), (400, "not_a_room"))
        self.store.make_dirs(room + "/sub")
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": room})
        self.assertEqual(status, 200, body)
        self.assertIsNone(self.store.kind(room))
        self.assertIn(room, self.rag.paths("/index/drop/tree"))
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": room})
        self.assertEqual(status, 404)
        actions = [e["action"] for e in reversed(self.store.tail_events())]
        self.assertEqual(actions, ["room_create", "room_delete"])

    def test_default_rooms_are_created_on_start_once(self):
        locked, waits = [True], []

        def wait(seconds):
            waits.append(seconds)
            locked[0] = False

        with patch.object(self.service, "DEFAULT_ROOMS", ["common"]), \
                patch.object(self.service.STORAGE, "is_locked", lambda: locked[0]):
            # A locked volume is waited for; nothing is created on it.
            self.assertEqual(self.service._ensure_default_rooms(sleep=wait), [PREFIX + "/common"])
            self.assertEqual(len(waits), 1)
            self.assertEqual(self.store.kind(PREFIX + "/common"), "folder")
            self.assertIn(PREFIX + "/common", self.rag.paths("/index/upsert/directory"))
            self.assertEqual(self.store.tail_events()[0]["user"], "system")
            status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": PREFIX + "/common"})
            self.assertEqual(status, 200, body)
            # The next start does not bring the deleted room back.
            self.assertEqual(self.service._ensure_default_rooms(sleep=wait), [])
        self.assertIsNone(self.store.kind(PREFIX + "/common"))

    def test_a_room_with_files_or_pending_uploads_is_kept(self):
        self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": "cases"})
        status, _ = self.upload(ROOM + "/a.txt")
        self.assertEqual(status, 202)
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": ROOM})
        self.assertEqual((status, body["error"]), (409, "busy"))
        self.worker.drain()
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": ROOM})
        self.assertEqual((status, body["error"]), (409, "not_empty"))
        self.assertEqual(self.store.kind(ROOM + "/a.txt"), "file")

    def test_deleting_a_room_drops_its_rules(self):
        self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": "cases"})
        state = self.acl_state()
        rules = {"paths": {ROOM: {"allow": ["role:admin"]}, OTHER: {"deny": ["user:bob"]}}}
        status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": rules, "base": state["version"]})
        self.assertEqual(status, 200, body)
        status, body = self.admin("POST", "/api/v1/ui/admin/rooms/delete", {"path": ROOM})
        self.assertEqual((status, body["rules_removed"]), (200, 1))
        self.assertEqual(list(self.acl_state()["rules"]["paths"]), [OTHER])

    # -- ACL rules ---------------------------------------------------------------
    def test_rules_are_validated_normalised_and_versioned(self):
        state = self.acl_state()
        self.assertEqual((state["configured"], state["exists"], state["rules"]), (True, True, {}))
        self.assertEqual(state["levels"][0], "public")
        nfd = "/storage/drives/cases/U\u0308gyek"
        rules = {"paths": {nfd: {"allow": ["Group:Nyomozók", "role:admin"], "deny": [],
                                 "inherit": True, "classification": "bizalmas"},
                           ROOM + "/": {"deny": ["user:Bob"]},
                           OTHER: {"allow": None, "deny": [], "inherit": True}},
                 "clearance": {"default": "internal", "role:admin": "personal"},
                 "default_classification": "internal"}
        status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": rules, "base": state["version"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["rules"], {
            "paths": {ROOM: {"deny": ["user:bob"]},
                      "/storage/drives/cases/Ügyek": {"allow": ["group:nyomozók", "role:admin"],
                                                      "classification": "confidential"}},
            "clearance": {"default": "internal", "role:admin": "personal"},
            "default_classification": "internal"})
        # The policy applies it at once: bob no longer sees the room.
        self.assertFalse(self.service.ACL.allows(ROOM + "/a.txt", self.service.ACL.access_for("bob")))
        self.assertEqual(self.acl_state()["version"], body["version"])
        status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": rules, "base": state["version"]})
        self.assertEqual((status, body["error"]), (409, "rules_changed"))
        actions = [e["action"] for e in self.store.tail_events()]
        self.assertEqual(actions, ["acl_update"])

    def test_invalid_rules_are_refused_whole(self):
        state = self.acl_state()
        for rules in ({"paths": {"/etc/passwd": {}}}, {"paths": {ROOM + "/../x": {}}},
                      {"paths": {ROOM: {"allow": ["admins"]}}},
                      {"paths": {ROOM: {"allow": "role:admin"}}},
                      {"paths": {ROOM: {"classification": "top secret"}}},
                      {"paths": {ROOM: {"inherit": "no"}}},
                      {"paths": {ROOM: {"owner": "x"}}},
                      {"paths": {ROOM: {}, ROOM + "/": {}}},
                      {"clearance": {"everyone": "personal"}},
                      {"clearance": {"role:x": "nope"}},
                      {"default_classification": "x"}, {"other": 1}, []):
            status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": rules, "base": state["version"]})
            self.assertEqual((status, body.get("error")), (400, "invalid_rules"), rules)
            self.assertTrue(body["message"])
        self.assertEqual(self.acl_state()["version"], state["version"])

    def test_a_missing_or_unconfigured_rules_file(self):
        os.remove(self.rules_file)
        state = self.acl_state()
        self.assertEqual((state["exists"], state["version"], state["rules"]), (False, "none", {"paths": {}}))
        status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": {"paths": {}}, "base": "none"})
        self.assertEqual(status, 200, body)
        if os.name == "posix":
            self.assertEqual(os.stat(self.rules_file).st_mode & 0o777, 0o600)
        with patch.object(self.service, "ACL", acl.Policy()):
            state = self.acl_state()
            self.assertEqual(state["configured"], False)
            status, body = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": {}, "base": "none"})
            self.assertEqual((status, body["error"]), (409, "rules_not_configured"))

    def test_a_broken_file_is_shown_and_can_be_replaced(self):
        with open(self.rules_file, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        state = self.acl_state()
        self.assertIsNone(state["rules"])
        self.assertIn("JSON", state["error"])
        status, _ = self.admin("POST", "/api/v1/ui/admin/acl", {"rules": {}, "base": state["version"]})
        self.assertEqual(status, 200)

    # -- events ------------------------------------------------------------------
    def test_events_newest_first_with_a_limit(self):
        for name in ("a", "b", "c"):
            self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": name})
        status, body = self.admin("GET", "/api/v1/ui/admin/events?limit=2")
        self.assertEqual([e["path"] for e in body["events"]], [PREFIX + "/c", PREFIX + "/b"])
        self.assertEqual(body["events"][0]["user"], "anna")

    def test_events_limit_in_a_post_body(self):
        for name in ("a", "b", "c"):
            self.admin("POST", "/api/v1/ui/admin/rooms/create", {"name": name})
        status, body = self.admin("POST", "/api/v1/ui/admin/events", {"limit": 2})
        self.assertEqual(status, 200, body)
        self.assertEqual([e["path"] for e in body["events"]], [PREFIX + "/c", PREFIX + "/b"])
        status, body = self.admin("POST", "/api/v1/ui/admin/events", {"limit": "x"})
        self.assertEqual(status, 200)
        status, body = self.admin("POST", "/api/v1/ui/admin/events", {}, roles=("analyst",))
        self.assertEqual(status, 403)


class AclAdminTest(unittest.TestCase):
    def test_without_tree(self):
        rules = {"paths": {ROOM: {}, ROOM + "/a": {}, ROOM + "x": {}}, "clearance": {}}
        self.assertEqual(acl_admin.without_tree(rules, ROOM),
                         {"paths": {ROOM + "x": {}}, "clearance": {}})

    def test_empty_nodes_are_dropped_and_allow_nobody_is_kept(self):
        rules = acl_admin.validate({"paths": {ROOM: {"inherit": True}, OTHER: {"allow": []}}}, PREFIX)
        self.assertEqual(rules, {"paths": {OTHER: {"allow": []}}})


class ClamdVersionTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(clamd.parse_version("ClamAV 1.4.6/28177/Sun Nov  8 06:23:52 2026"),
                         {"engine": "1.4.6", "database": 28177, "database_time": 1794119032})
        self.assertEqual(clamd.parse_version("ClamAV 1.0.0"),
                         {"engine": "1.0.0", "database": None, "database_time": None})
        self.assertEqual(clamd.parse_version("ClamAV 1.4.6/28177/garbage")["database_time"], None)
        self.assertEqual(clamd.parse_version("nonsense")["engine"], None)


if __name__ == "__main__":
    unittest.main()
