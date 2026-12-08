"""Typical questions of a fresh chat from the domain profile (E33, starters.py),
unit and over HTTP with a mocked graph.

  Push-Location adapter; python -m unittest starters_test; Pop-Location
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

import orchestrator
import starters

BV_PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                          "graph_service", "profiles", "bv.json")
GENERIC_PROFILE = os.path.join(os.path.dirname(BV_PROFILE), "generic.json")
# What the Matrix UI offered before E33 (ViveSecApp STARTERS and their translations).
BV_BEFORE = {
    "en": [("Relations of a person", "Who is directly related to: "),
           ("Timeline of a person", "Show the timeline of: "),
           ("Visitors in a period", "Who visited this person in 2026: "),
           ("Shared cell", "Who was in the same cell at the same time as: "),
           ("Shared phone number", "Who uses the same phone number as: "),
           ("Common relations of two people", "Who do these two have in common: ")],
    "hu": [("Egy személy kapcsolatai", "Kikkel áll közvetlen kapcsolatban: "),
           ("Egy személy idővonala", "Mutasd meg az idővonalát: "),
           ("Látogatók egy időszakban", "Kik látogatták 2026-ban: "),
           ("Közös zárka", "Kik voltak egy zárkában ugyanabban az időben vele: "),
           ("Közös telefonszám", "Kik használják ugyanazt a telefonszámot, mint: "),
           ("Két személy közös kapcsolatai", "Kik a közös kapcsolataik: ")],
    "da": [("En persons relationer", "Hvem har direkte relation til: "),
           ("En persons tidslinje", "Vis tidslinjen for: "),
           ("Besøgende i en periode", "Hvem besøgte denne person i 2026: "),
           ("Fælles celle", "Hvem var i samme celle på samme tid som: "),
           ("Fælles telefonnummer", "Hvem bruger samme telefonnummer som: "),
           ("To personers fælles relationer", "Hvem har disse to til fælles: ")],
    "de": [("Beziehungen einer Person", "Wer steht in direkter Beziehung zu: "),
           ("Zeitachse einer Person", "Zeige die Zeitachse von: "),
           ("Besucher in einem Zeitraum", "Wer hat diese Person 2026 besucht: "),
           ("Gemeinsame Zelle", "Wer war zur selben Zeit in derselben Zelle wie: "),
           ("Gemeinsame Telefonnummer", "Wer nutzt dieselbe Telefonnummer wie: "),
           ("Gemeinsame Beziehungen zweier Personen", "Wen haben diese beiden gemeinsam: ")],
}
BV_LABEL = {"en": "Relationships", "hu": "Kapcsolatok", "da": "Relationer", "de": "Beziehungen"}


def profile(starter_list, relations=("VISITED", "USES"), **ui):
    return {"relation_types": [{"id": r} for r in relations],
            "ui": dict(ui, starters=starter_list)}


def starter(sid, needs=()):
    return {"id": sid, "needs": list(needs), "label": {"en": sid.title(), "hu": sid + " hu"},
            "template": {"en": sid + ": "}}


class BuildTest(unittest.TestCase):
    def test_language_codes_and_names(self):
        for raw, code in (("hu", "hu"), ("Hungarian", "hu"), ("DE", "de"), ("fr", "en"),
                          (None, "en")):
            self.assertEqual(code, starters.lang_code(raw), raw)
        self.assertEqual("da", starters.lang_code(None, "da"))
        self.assertEqual("en", starters.lang_code(None, "xx"))

    def test_a_question_needs_data_of_every_relation_type_it_names(self):
        prof = profile([starter("a"), starter("b", ["VISITED"]),
                        starter("c", ["VISITED", "USES"]), starter("d", ["CALLED"])])
        out = starters.build(prof, "hu", {"VISITED"})
        self.assertEqual(["a", "b"], [s["id"] for s in out["starters"]])
        self.assertEqual(("profile", "a hu", "a: "), (out["source"], out["starters"][0]["label"],
                                                      out["starters"][0]["template"]))
        # Data of a type the caller's profile lacks (a protected one) does not count.
        self.assertEqual(["a", "b"], [s["id"] for s in starters.build(
            prof, "en", {"VISITED", "CALLED"})["starters"]])
        self.assertEqual({"VISITED", "USES", "CALLED"}, starters.needed(prof))

    def test_without_a_profile_or_questions_the_document_questions(self):
        for prof in (None, {}, profile([starter("b", ["VISITED"])])):
            out = starters.build(prof, "de", set())
            self.assertEqual("documents", out["source"])
            self.assertEqual(["summarise", "deadlines", "compare", "topic"],
                             [s["id"] for s in out["starters"]])
            self.assertEqual("Fristen und Termine", out["starters"][1]["label"])
        for code in starters.LANGS:
            for s in starters.DOCUMENT_STARTERS:
                self.assertTrue(s["label"][code] and s["template"][code], (code, s["id"]))

    def test_the_label_comes_from_the_profile_else_none(self):
        prof = profile([starter("a")], graph_label={"en": "Links", "hu": "Kötések"})
        self.assertEqual("Kötések", starters.build(prof, "hu", set())["graph_label"])
        self.assertEqual("Links", starters.build(prof, "da", set())["graph_label"])
        self.assertIsNone(starters.build(profile([starter("a")]), "hu", set())["graph_label"])

    def test_protected_relations_are_hidden_from_a_non_member(self):
        prof = {"protected_principals": ["group:fefo"],
                "relation_types": [{"id": "PROVIDED_INFO", "protected": True}, {"id": "USES"}],
                "ui": {"starters": [starter("informants", ["PROVIDED_INFO"]), starter("x")]}}
        caller = orchestrator.for_caller(prof, {"membership_known": True, "principals": []})
        self.assertEqual(["x"], [s["id"] for s in starters.build(
            caller, "en", {"PROVIDED_INFO", "USES"})["starters"]])
        member = orchestrator.for_caller(prof, {"membership_known": True,
                                                "principals": ["group:fefo"]})
        self.assertEqual(["informants", "x"], [s["id"] for s in starters.build(
            member, "en", {"PROVIDED_INFO"})["starters"]])

    def test_ranking_is_opt_in_and_puts_the_most_data_first(self):
        items = [starter("a"), starter("b", ["VISITED"]), starter("c", ["USES"]), starter("d")]
        counts = {"VISITED": 2, "USES": 9}
        # Without the switch (the BV profile): the profile's own order.
        self.assertEqual(["a", "b", "c", "d"], [s["id"] for s in starters.build(
            profile(items), "en", set(counts), counts)["starters"]])
        self.assertEqual(["c", "b", "a", "d"], [s["id"] for s in starters.build(
            profile(items, rank_starters=True), "en", set(counts), counts)["starters"]])

    def test_subject_queries_and_the_visible_pick(self):
        prof = dict(profile([dict(starter("a", ["USES"]), subject="person"),
                             dict(starter("b"), subject="product"),
                             dict(starter("c"), subject="nonsense"), starter("d")]),
                    entity_subtypes=[{"id": "product", "type": "object"}])
        queries = starters.subject_queries(prof, prof["ui"]["starters"])
        self.assertEqual([(["a"], {"focus": {"types": ["person"]}, "group_by": "focus",
                                   "limit": 5, "relations": ["USES"]}),
                          (["b"], {"focus": {"subtypes": ["product"]}, "group_by": "focus",
                                   "limit": 5})], queries)
        res = {"rows": [{"node": {"label": "Hidden Person"}, "samples": [
                    {"evidence": [{"doc_id": "d1"}]}]},
                        {"node": {"label": "Seen\u202e Person\n"}, "samples": [
                            {"evidence": [{"doc_id": "d1"}, {"doc_id": "d2"}]}]}],
               "documents": {"d1": {"source_path": "/drives/hr/x"},
                             "d2": {"source_path": "/drives/finance/y"}}}
        visible = lambda path: path.startswith("/drives/finance/")  # noqa: E731
        self.assertEqual("Seen Person", starters.pick_subject(res, visible))
        self.assertIsNone(starters.pick_subject(res, lambda path: False))
        self.assertIsNone(starters.pick_subject({"rows": [{"node": {"label": "x" * 81},
                                                           "samples": []}]}, visible))
        out = starters.build(prof, "en", {"USES"}, {"USES": 1}, {"a": "Seen Person"})
        self.assertEqual([("a", "Seen Person"), ("b", None), ("c", None), ("d", None)],
                         [(s["id"], s.get("subject")) for s in out["starters"]])


class Graph:
    """The graph service as the endpoint sees it: relation counts per type."""

    def __init__(self, enabled=True, counts=None, fail=False, subjects=None):
        self.enabled, self.counts, self.fail, self.calls = enabled, counts or {}, fail, []
        self.subjects = subjects or {}

    def post(self, path, body, timeout=None):
        import graph
        self.calls.append((path, body))
        if self.fail:
            raise graph.GraphError(503, {"ok": False, "error": "away"})
        assert path == "/query/aggregate"
        if body["group_by"] == "focus":
            kind = (body["focus"].get("types") or body["focus"].get("subtypes"))[0]
            return self.subjects.get(kind) or {"rows": [], "documents": {}}
        assert body["group_by"] == "relation"
        return {"rows": [{"key": r, "count": self.counts[r]} for r in body["relations"]
                         if self.counts.get(r)]}


class StartersHttpTest(unittest.TestCase):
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
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, body, graph_mock, prof=None):
        headers = {"Content-Type": "application/json", "VVS-User": "lars",
                   "VVS-Drive": base64.urlsafe_b64encode(b"/storage/drives/finance").decode()}
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/v1/ui/starters" % self.server.server_port,
            data=json.dumps(body).encode("utf-8"), headers=headers)
        with patch.object(self.service, "GRAPH", graph_mock), \
                patch.object(orchestrator, "profile", lambda client: prof):
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

    def test_without_a_graph_the_document_questions(self):
        mock = Graph(enabled=False)
        status, out = self.request({"lang": "hu"}, mock, prof={"ui": {"starters": []}})
        self.assertEqual((200, False, "documents", None),
                         (status, out["graph"], out["source"], out["graph_label"]), out)
        self.assertEqual("Dokumentum összefoglalása", out["starters"][0]["label"])
        self.assertEqual([], mock.calls)

    @unittest.skipUnless(os.path.exists(BV_PROFILE), "needs graph_service/ next to adapter/")
    def test_bv_gives_the_texts_it_gave_before_byte_for_byte(self):
        with open(BV_PROFILE, encoding="utf-8") as f:
            bv = json.load(f)
        mock = Graph(counts={"VISITED": 3, "PLACED_IN": 2, "USES": 1})
        for code, expected in BV_BEFORE.items():
            status, out = self.request({"lang": code}, mock, prof=bv)
            self.assertEqual((200, True, "profile"), (status, out["graph"], out["source"]), out)
            self.assertEqual(BV_LABEL[code], out["graph_label"])
            self.assertEqual(expected, [(s["label"], s["template"]) for s in out["starters"]])
            self.assertEqual(json.dumps(expected, ensure_ascii=False).encode("utf-8"),
                             json.dumps([[s["label"], s["template"]] for s in out["starters"]],
                                        ensure_ascii=False).encode("utf-8"))
        # The count runs in the caller's own scope, every time (no cache).
        self.assertEqual(4, len(mock.calls))
        path, body = mock.calls[0]
        self.assertEqual(["PLACED_IN", "USES", "VISITED"], body["relations"])
        self.assertTrue(body["corpus_ids"])
        self.assertIn("access", body)
        # No cell placements in this scope: no "Shared cell" question.
        status, out = self.request({"lang": "en"}, Graph(counts={"VISITED": 1, "USES": 1}),
                                   prof=bv)
        self.assertNotIn("shared_cell", [s["id"] for s in out["starters"]])
        self.assertIn("visitors_period", [s["id"] for s in out["starters"]])

    @unittest.skipUnless(os.path.exists(GENERIC_PROFILE), "needs graph_service/ next to adapter/")
    def test_generic_ranks_and_names_a_visible_starting_entity(self):
        with open(GENERIC_PROFILE, encoding="utf-8") as f:
            generic = json.load(f)
        seen = "/storage/drives/finance/a.pdf"
        mock = Graph(counts={"WORKS_FOR": 1, "USES": 7, "PARTICIPATED_IN": 3}, subjects={
            # The top person rests only on a document of another drive: skipped.
            "person": {"rows": [
                {"node": {"label": "Outside Olga"}, "samples": [{"evidence": [{"doc_id": "x"}]}]},
                {"node": {"label": "Anna Berg"}, "samples": [{"evidence": [{"doc_id": "s"}]}]}],
                "documents": {"x": {"source_path": "/storage/drives/hr/b.pdf"},
                              "s": {"source_path": seen}}},
            "event": {"rows": [{"node": {"label": "Board meeting"},
                                "samples": [{"evidence": [{"doc_id": "x"}]}]}],
                      "documents": {"x": {"source_path": "/storage/drives/hr/b.pdf"}}}})
        status, out = self.request({"lang": "en"}, mock, prof=generic)
        self.assertEqual((200, "profile"), (status, out["source"]), out)
        self.assertEqual(["shared_identifier", "event_participants", "organisation_members",
                          "entity_connections", "timeline", "common_connections"],
                         [s["id"] for s in out["starters"]])
        subjects = {s["id"]: s.get("subject") for s in out["starters"]}
        self.assertEqual({"shared_identifier": "Anna Berg", "event_participants": None,
                          "organisation_members": None, "entity_connections": "Anna Berg",
                          "timeline": "Anna Berg", "common_connections": None}, subjects)
        focus = [body for _, body in mock.calls if body["group_by"] == "focus"]
        self.assertTrue(focus and all(body["corpus_ids"] and "access" in body for body in focus))

    def test_a_failed_count_offers_no_question_that_needs_data(self):
        prof = profile([starter("a"), starter("b", ["VISITED"])])
        status, out = self.request({"lang": "en"}, Graph(fail=True), prof=prof)
        self.assertEqual((200, ["a"]), (status, [s["id"] for s in out["starters"]]))
        # The profile itself unreadable: the document questions.
        import graph

        def away(client):
            raise graph.GraphError(503, {"ok": False, "error": "away"})
        with patch.object(orchestrator, "profile", away), \
                patch.object(self.service, "GRAPH", Graph()):
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/v1/ui/starters" % self.server.server_port,
                data=b"{}", headers={"Content-Type": "application/json", "VVS-User": "lars",
                                     "VVS-Drive": base64.urlsafe_b64encode(
                                         b"/storage/drives/finance").decode()})
            with urllib.request.urlopen(req, timeout=20) as response:
                out = json.load(response)
        self.assertEqual(("documents", True), (out["source"], out["graph"]))

    @unittest.skipUnless(os.path.exists(BV_PROFILE), "needs graph_service/ next to adapter/")
    def test_a_caller_no_record_rule_admits_is_told_so_and_nothing_more(self):
        """Test 7, B4: a yes/no for the UI's notice; the records stay hidden."""
        import acl
        with open(BV_PROFILE, encoding="utf-8") as f:
            bv = json.load(f)
        for principals, hidden in ((["user:lars"], True),
                                   (["user:lars", "group:bv-orszagos"], False),
                                   (["user:lars", "group:bv-intezet-02"], False)):
            with patch.object(self.service.Handler, "_access",
                              lambda _self, p=principals: acl.Access(p, 0, True)):
                status, out = self.request({"lang": "en"}, Graph(), prof=bv)
            self.assertEqual((200, hidden), (status, out["records_restricted"]), out)
        status, out = self.request({"lang": "en"}, Graph(enabled=False), prof=None)
        self.assertEqual((200, False), (status, out["records_restricted"]))

    def test_a_drive_outside_the_scope_is_refused(self):
        status, out = self.request({"lang": "en", "drives": ["/storage/drives/hr"]}, Graph(),
                                   prof=profile([starter("a")]))
        self.assertEqual(403, status, out)

    def test_the_status_tells_whether_a_graph_exists(self):
        with patch.object(self.service, "GRAPH", Graph(enabled=False)):
            self.assertFalse(self.service.app_settings()["graph"])
        with patch.object(self.service, "GRAPH", Graph()):
            self.assertTrue(self.service.app_settings()["graph"])


if __name__ == "__main__":
    unittest.main()
