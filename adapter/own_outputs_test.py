"""AH6: the box's own outputs are never a source and are private to their owner."""
import base64
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import acl
import graph
import own_outputs
import people
from store_http_test import ROOM, StandaloneHttpCase

FOLDER = "agent_outputs"


class OwnerKeyTest(unittest.TestCase):
    def test_a_key_is_readable_and_names_its_owner_back(self):
        for user, key in (("vvs-ca36bf52e9", "vvs-ca36bf52e9"), ("Anna", "anna"),
                          ("kovacs.janos", "kovacs.janos"), ("local:bob", "local~3abob"),
                          ("Ádám", "~c3~a1d~c3~a1m"), (".x.", "~2ex~2e")):
            self.assertEqual(own_outputs.owner_key(user), key)
            self.assertEqual(own_outputs.owner_of(key), user.casefold())

    def test_names_no_key_writes_have_no_owner(self):
        for name in ("riport.xlsx ", "a~zz", "~2", "a b", "", None):
            self.assertIsNone(own_outputs.owner_of(name), name)
        self.assertIsNone(own_outputs.owner_key("  "))
        self.assertIsNone(own_outputs.owner_key("x" * 300))


class PrivateRuleTest(unittest.TestCase):
    def setUp(self):
        self.policy = acl.Policy()
        self.policy.private_rule = own_outputs.private_rule(FOLDER)

    def sees(self, path, user, roles=()):
        access = acl.Access(["user:" + user] + ["role:" + r for r in roles], 1, True)
        return self.policy.allows(path, access)

    def test_a_users_folder_is_read_by_its_owner_and_the_administrators(self):
        path = ROOM + "/Agent_Outputs/anna/vizsgalat.xlsx"
        self.assertTrue(self.sees(path, "anna"))
        self.assertTrue(self.sees(path, "root", ("admin",)))
        self.assertFalse(self.sees(path, "bela", ("analyst",)))
        self.assertFalse(self.sees(ROOM + "/agent_outputs/anna", "bela"))

    def test_a_file_saved_before_the_folders_is_the_administrators_only(self):
        path = ROOM + "/agent_outputs/vizsgalat_36_30_555_0147.xlsx"
        self.assertFalse(self.sees(path, "anna"))
        self.assertTrue(self.sees(path, "root", ("admin",)))
        self.assertTrue(self.sees(ROOM + "/agent_outputs", "anna"))

    def test_other_folders_keep_their_rules(self):
        for path in (ROOM + "/DEMO/agent_outputs/x/a.csv", ROOM + "/kimenet/anna/a.csv"):
            self.assertTrue(self.sees(path, "bela"), path)
        self.policy.private_rule = own_outputs.private_rule(FOLDER, holds=lambda root: False)
        self.assertTrue(self.sees(ROOM + "/agent_outputs/anna/a.csv", "bela"))

    def test_a_rule_of_the_rules_file_on_the_folder_can_only_narrow_it(self):
        node = acl.parse_node({"allow": ["role:admin"]}, source="rules")
        self.policy._rules["paths"][ROOM + "/agent_outputs/anna"] = node
        self.assertFalse(self.sees(ROOM + "/agent_outputs/anna/a.csv", "anna"))


class FakeGraphClient:
    enabled = True

    def __init__(self):
        self.documents = {}

    def post(self, path, body):
        if path == "/ingest/document":
            self.documents[body["source_path"]] = base64.b64decode(body["content_b64"])
        elif path == "/graph/document/drop_tree":
            for key in [k for k in self.documents
                        if k == body["path"] or k.startswith(body["path"] + "/")]:
                del self.documents[key]
        return {"ok": True}


class ForwarderTest(unittest.TestCase):
    def test_an_own_output_is_not_sent_and_an_earlier_copy_is_dropped(self):
        client = FakeGraphClient()
        forward = graph.Forwarder(client, lambda path: {}, 1 << 20, 1 << 20, autostart=False)
        forward.exclude = lambda path: "/agent_outputs/" in path
        client.documents[ROOM + "/agent_outputs/a/x.xlsx"] = b"old"
        self.assertTrue(forward.file(ROOM + "/src.csv", "c", "d1", b"a,b"))
        self.assertFalse(forward.file(ROOM + "/agent_outputs/a/x.xlsx", "c", "d2", b"x"))
        while forward.deliver_one():
            pass
        self.assertEqual(list(client.documents), [ROOM + "/src.csv"])
        self.assertEqual(forward.counts["skipped_own_output"], 1)


class MatrixRunTest(StandaloneHttpCase):
    """A standalone box (Matrix): an export saved to the room, the room indexed
    again, a second export -- the graph and the RAG hold the source alone."""

    def setUp(self):
        rule, exclude = self.service.ACL.private_rule, self.service.GRAPH_FORWARD.exclude
        super().setUp()
        self.service.ACL.private_rule = rule
        self.graph = FakeGraphClient()
        forward = graph.Forwarder(self.graph, self.service._flat_acl, 1 << 20, 1 << 20,
                                  autostart=False)
        forward.exclude = exclude
        patcher = patch.object(self.service, "GRAPH_FORWARD", forward)
        patcher.start()
        self.addCleanup(patcher.stop)
        writers = patch.object(self.service, "STORE_WRITERS",
                               frozenset(("role:admin", "role:analyst")))
        writers.start()
        self.addCleanup(writers.stop)

    def deliver(self):
        while self.service.GRAPH_FORWARD.deliver_one():
            pass

    def export(self, user="anna"):
        status, body = self.call("POST", "/api/v1/ui/save", {
            "name": "vizsgalat_36_30_555_0147.xlsx", "format": "xlsx",
            "content_b64": base64.b64encode(b"PK export of " + user.encode()).decode()},
            user=user, roles=("analyst",))
        self.assertEqual((status, body.get("transferred")), (200, True), body)
        self.worker.drain()
        self.deliver()
        return body["path"]

    def reindex(self):
        for action, path in self.service._reindex_plan(ROOM):
            if action == "index":
                self.service._store_reindex_file(path)
        self.deliver()

    def rag_content(self):
        return sorted(p for p, body in self.rag.calls if p == "/index/upsert/file/check"
                      for p in [body["path"]])

    def test_exports_and_a_reindex_never_feed_the_graph_or_the_search(self):
        source = ROOM + "/DEMO/Karbejelentesek_2026Q4.csv"
        self.assertEqual(self.upload(source, b"nev,telefon\nNemeth Mark,+36305550147\n",
                                     roles=("analyst",))[0], 202)
        self.worker.drain()
        self.deliver()
        first = self.export()
        self.assertTrue(first.startswith(ROOM + "/agent_outputs/anna/"), first)
        self.reindex()
        second = self.export()
        self.assertNotEqual(first, second)
        self.assertEqual(list(self.graph.documents), [source])
        self.assertEqual(sorted(set(self.rag_content())), [source])
        status, body = self.call("GET", "/api/v1/ui/store/uploads", user="anna",
                                 roles=("analyst",))
        own = [u for u in body["uploads"] if u["path"] in (first, second)]
        self.assertEqual({(u["status"], u["reason"]) for u in own}, {("stored", "own_output")})

    def test_a_named_user_saves_into_a_folder_of_their_name(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        registry = people.People(os.path.join(directory.name, "people.json"))
        registry.remember("anna", "Kiss Anna")
        patcher = patch.object(self.service, "PEOPLE", registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service.ACL.private_rule = own_outputs.private_rule(
            FOLDER, assigned=registry.owner_of_folder)
        path = self.export()
        self.assertTrue(path.startswith(ROOM + "/agent_outputs/Kiss Anna/"), path)
        self.assertTrue(own_outputs.is_own_output(path, FOLDER))
        for user, roles, seen in (("anna", ("analyst",), True), ("root", ("admin",), True),
                                  ("bela", ("analyst",), False)):
            status, _ = self.call("POST", "/api/v1/ui/store/list",
                                  {"path": path.rsplit("/", 1)[0]}, user=user, roles=roles)
            self.assertEqual(status == 200, seen, (user, status))
        self.assertEqual(self.export("bela").split("/")[-2], "bela")

    def test_the_admin_lists_and_the_event_log_show_names(self):
        registry = people.People(None)
        registry.remember("anna", "Kiss Anna")
        registry.remember("root", "Gazda Géza")
        with patch.object(self.service, "PEOPLE", registry):
            events = self.service._named_events(
                [{"action": "upload", "user": "anna", "path": "/x"},
                 {"action": "schedule_pause", "user": "root", "owner": "anna"},
                 {"action": "upload", "user": "vvs-ca36bf52e9"}])
            self.assertEqual([e["user"] for e in events],
                             ["Kiss Anna", "Gazda Géza", "vvs-ca36bf52e9"])
            self.assertEqual(events[1]["owner"], "Kiss Anna")
            view = self.service.Handler._admin_schedule_view(
                {"schedule_id": "s1", "user": "anna", "drive": ROOM, "state": "paused",
                 "paused_by": "root", "request": {}, "recurrence": {"kind": "daily"}})
            self.assertEqual((view["owner"], view["owner_name"], view["paused_by"]),
                             ("anna", "Kiss Anna", "Gazda Géza"))

    def test_only_the_saver_and_an_administrator_see_a_saved_export(self):
        path = self.export()
        folder = path.rsplit("/", 1)[0]
        for user, roles, seen in (("anna", ("analyst",), True), ("root", ("admin",), True),
                                  ("bela", ("analyst",), False)):
            status, body = self.call("POST", "/api/v1/ui/store/list", {"path": folder},
                                     user=user, roles=roles)
            self.assertEqual(status == 200, seen, (user, status, body))
            if seen:
                entry = next(e for e in body["entries"] if e["path"] == path)
                self.assertEqual((entry["own_output"], entry["indexed"]), (True, False))
            status, _, _ = self.request("POST", "/api/v1/ui/file",
                                        json.dumps({"path": path}).encode("utf-8"),
                                        self.headers(user=user, roles=roles))
            self.assertEqual(status == 200, seen, (user, status))
            status, body = self.call("POST", "/api/v1/ui/store/list",
                                     {"path": ROOM + "/agent_outputs"}, user=user, roles=roles)
            names = [e["name"] for e in body.get("entries", [])]
            self.assertEqual("anna" in names, seen, (user, names))

    def test_outputs_indexed_before_are_dropped_but_kept_on_the_disk(self):
        old = ROOM + "/agent_outputs/vizsgalat_36_30_555_0147_2026-12-12.xlsx"
        source = ROOM + "/DEMO/a.csv"
        self.store.create_room("cases")
        for path in (old, source):
            self.mirror.upsert(path, file=True, mtime=1, size=3)
            self.graph.documents[path] = b"x"
        self.assertEqual(self.service._own_outputs_sweep(), 1)
        self.deliver()
        self.assertEqual(list(self.graph.documents), [source])
        self.assertIn(old, self.rag.paths("/index/drop/tree"))
        self.assertNotIn(source, self.rag.paths("/index/drop/tree"))
        self.assertIsNotNone(self.mirror.get(old))

    def test_an_old_upload_record_of_an_own_output_no_longer_reads_as_indexed(self):
        old = ROOM + "/agent_outputs/vizsgalat_36_30_555_0147_2026-12-12.xlsx"
        source = ROOM + "/DEMO/a.csv"
        for path, shown in ((old, ("stored", "own_output")), (source, ("indexed", None))):
            view = self.service._upload_view({"path": path, "status": "indexed", "chunks": 3})
            self.assertEqual((view["status"], view["reason"]), shown, path)


if __name__ == "__main__":
    unittest.main()
