import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import domain_profile  # noqa: E402
import service  # noqa: E402
from graph_store import MemoryGraphStore  # noqa: E402

DOC = {
    "document": {"doc_id": "d1", "corpus_id": "jelentesek-1", "source_path": "/s/d1.pdf"},
    "entities": [{"id": "p1", "type": "person", "subtype": "inmate", "label": "Kovács János"},
                 {"id": "p2", "type": "person", "label": "Szabó Éva"},
                 {"id": "ph", "type": "identifier", "subtype": "phone", "label": "+36301234567"}],
    "mentions": [{"id": "m1", "entity_id": "p1", "text": "Kovács János", "page": 1},
                 {"id": "m2", "entity_id": "p2", "text": "Szabó Éva", "page": 1},
                 {"id": "m3", "entity_id": "ph", "text": "+36 30 123 4567", "page": 1}],
    "relations": [{"id": "r1", "type": "VISITED", "a": "p2", "b": "p1", "start": "2026-03-01",
                   "end": "2026-03-01",
                   "evidence": [{"quote": "Szabó Éva meglátogatta Kovács Jánost", "page": 1}]},
                  {"id": "r2", "type": "USES", "a": "p2", "b": "ph",
                   "evidence": [{"quote": "+36 30 123 4567 (Szabó Éva)", "page": 1,
                                 "method": "rule"}]}],
}
SCOPE = {"corpus_ids": ["jelentesek-1"]}


class ServiceHttpTest(unittest.TestCase):
    def setUp(self):
        self.state = service.State(MemoryGraphStore(), domain_profile.load("bv"))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), service.make_handler(self.state))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def post(self, path, body, headers=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode("utf-8"),
                                     method="POST", headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_put_then_query_within_scope(self):
        self.assertEqual(200, self.post("/graph/document/put", DOC)[0])
        status, body = self.post("/query/find", dict(SCOPE, text="kovacs janos"))
        self.assertEqual(200, status)
        self.assertEqual(["p1"], [e["id"] for e in body["entities"]])
        status, body = self.post("/query/path", dict(SCOPE, a="p1", b="ph"))
        self.assertEqual(2, body["path"]["hops"])
        status, body = self.post("/query/timeline", dict(SCOPE, id="p1"))
        self.assertEqual(["VISITED"], [e["type"] for e in body["timeline"]])

    def test_query_without_scope_fails_closed(self):
        self.post("/graph/document/put", DOC)
        self.assertEqual(400, self.post("/query/find", {"text": "Kovács"})[0])
        status, body = self.post("/query/find", {"corpus_ids": [], "text": "Kovács"})
        self.assertEqual((200, []), (status, body["entities"]))

    def test_relation_outside_profile_is_rejected(self):
        bad = json.loads(json.dumps(DOC))
        bad["relations"][0]["type"] = "BRIBED"
        status, body = self.post("/graph/document/put", bad)
        self.assertEqual(400, status)
        self.assertIn("RELATED_TO", body["error"])

    def test_relation_endpoint_types_are_checked(self):
        bad = json.loads(json.dumps(DOC))
        bad["relations"][1]["type"] = "VISITED"
        self.assertEqual(400, self.post("/graph/document/put", bad)[0])

    def test_profile_set_needs_a_higher_version(self):
        profile = domain_profile.load("bv")
        self.assertEqual(409, self.post("/profile/set", {"profile": profile})[0])
        profile["version"] += 1
        profile["relation_types"][-1]["synonyms"] = ["része"]
        status, body = self.post("/profile/set", {"profile": profile})
        self.assertEqual((200, True), (status, body["reprocess_required"]))
        self.assertEqual(profile["version"], self.state.profile["version"])

    def test_a_structured_source_change_keeps_documents_current(self):
        profile = domain_profile.load("bv")
        tag = domain_profile.profile_tag(profile)
        profile["version"] += 1
        profile["structured_sources"][0]["title"] = "FŐNIX"
        status, body = self.post("/profile/set", {"profile": profile})
        self.assertEqual((200, False), (status, body["reprocess_required"]))
        self.assertEqual(tag, domain_profile.profile_tag(self.state.profile))
        # A later extraction change moves the tag to its own version.
        profile = json.loads(json.dumps(self.state.profile))
        profile["version"] += 1
        profile["relation_types"][-1]["synonyms"] = ["része"]
        status, body = self.post("/profile/set", {"profile": profile})
        self.assertEqual((200, True), (status, body["reprocess_required"]))
        self.assertEqual("bv@%d/e%d" % (profile["version"], domain_profile.EXTRACTOR_REVISION),
                         domain_profile.profile_tag(self.state.profile))
        self.assertNotIn("extraction_version", self.state.profile)

    def test_a_carried_extraction_version_needs_the_same_rules(self):
        profile = domain_profile.load("bv")
        profile["version"] += 1
        profile["structured_sources"][0]["title"] = "FŐNIX"
        self.post("/profile/set", {"profile": profile})
        saved = json.loads(json.dumps(self.state.profile))
        self.assertEqual(saved, domain_profile.validate(json.loads(json.dumps(saved))))
        # The saved file edited by hand: new rules, a higher version, the old marks kept.
        saved["version"] += 1
        saved["relation_types"][-1]["synonyms"] = ["része"]
        edited = domain_profile.validate(saved)
        self.assertNotIn("extraction_version", edited)
        self.assertEqual("bv@%d/e%d" % (saved["version"], domain_profile.EXTRACTOR_REVISION),
                         domain_profile.profile_tag(edited))

    def test_api_key_is_enforced_when_set(self):
        old = service.API_KEY
        service.API_KEY = "secret"
        try:
            self.assertEqual(401, self.post("/profile/get", {})[0])
            self.assertEqual(200, self.post("/profile/get", {}, {"X-API-Key": "secret"})[0])
        finally:
            service.API_KEY = old

    def test_a_profile_saved_without_ui_keeps_the_templates(self):
        # E33: a profile saved before the `ui` block existed (or by an editor that
        # does not know it) keeps BV's wording, and the documents stay current.
        profile = domain_profile.load("bv")
        tag = domain_profile.profile_tag(profile)
        bare = {k: v for k, v in profile.items() if k != "ui"}
        bare["version"] += 1
        status, body = self.post("/profile/set", {"profile": bare})
        self.assertEqual((200, False), (status, body["reprocess_required"]))
        self.assertEqual(profile["ui"], self.state.profile["ui"])
        self.assertEqual(tag, domain_profile.profile_tag(self.state.profile))
        self.assertEqual(profile["ui"], self.post("/profile/get", {})[1]["profile"]["ui"])

    def test_the_saved_profile_file_takes_its_templates_ui_on_start(self):
        import tempfile
        bare = {k: v for k, v in domain_profile.load("bv").items() if k != "ui"}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "profile.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(bare, f, ensure_ascii=False)
            old = service.PROFILE_PATH
            service.PROFILE_PATH = path
            try:
                loaded = service.initial_profile()
            finally:
                service.PROFILE_PATH = old
        self.assertEqual(domain_profile.load("bv")["ui"], loaded["ui"])

    def test_switching_to_another_template_still_needs_a_higher_version(self):
        # The profile editor (E33): a template's own version may be lower than the
        # active profile's; the saved one must still be newer.
        generic = domain_profile.load("generic")
        status, body = self.post("/profile/set", {"profile": generic})
        self.assertEqual((409, "version"), (status, body.get("field")))
        generic["version"] = self.state.profile["version"] + 1
        status, body = self.post("/profile/set", {"profile": generic})
        self.assertEqual((200, True, "generic"),
                         (status, body["reprocess_required"], self.state.profile["id"]))
        # Back to the BV template: newer again, its documents read again.
        bv = domain_profile.load("bv")
        self.assertEqual(409, self.post("/profile/set", {"profile": bv})[0])
        bv["version"] = self.state.profile["version"] + 1
        self.assertEqual(200, self.post("/profile/set", {"profile": bv})[0])

    def test_a_dry_run_says_what_saving_would_do_and_saves_nothing(self):
        import tempfile
        profile = domain_profile.load("bv")
        profile["version"] += 1
        profile["relation_types"][-1]["synonyms"] = ["része"]
        with tempfile.TemporaryDirectory() as tmp:
            old = service.PROFILE_PATH
            service.PROFILE_PATH = os.path.join(tmp, "profile.json")
            try:
                status, body = self.post("/profile/set", {"profile": profile, "dry_run": True})
                self.assertFalse(os.path.exists(service.PROFILE_PATH))
            finally:
                service.PROFILE_PATH = old
        self.assertEqual((200, True, True, False),
                         (status, body["dry_run"], body["reprocess_required"], body["persisted"]))
        self.assertEqual(profile["version"], body["profile"]["version"])
        self.assertEqual(profile["version"] - 1, self.state.profile["version"])
        # Only the name changed: no reprocessing.
        named = domain_profile.load("bv")
        named["version"] += 1
        named["name"]["en"] = "Prisons"
        body = self.post("/profile/set", {"profile": named, "dry_run": True})[1]
        self.assertFalse(body["reprocess_required"])
        self.assertEqual(400, self.post("/profile/set", {"profile": named, "dry_run": "yes"})[0])

    def test_a_refused_profile_names_the_field_at_fault(self):
        profile = domain_profile.load("bv")
        profile["version"] += 1
        profile["relation_types"][3]["label"] = {"hu": "csak magyarul"}
        status, body = self.post("/profile/set", {"profile": profile})
        self.assertEqual((400, "relation_types[3].label"), (status, body["field"]))
        profile = domain_profile.load("bv")
        profile["ui"]["starters"][2]["needs"] = ["BRIBED"]
        status, body = self.post("/profile/set", {"profile": profile, "dry_run": True})
        self.assertEqual((400, "ui.starters[2].needs"), (status, body["field"]))

    def test_a_template_whole(self):
        status, body = self.post("/profile/template", {"id": "manufacturing"})
        self.assertEqual((200, "manufacturing"), (status, body["profile"]["id"]))
        self.assertIn("ui", body["profile"])
        for bad in ("../bv", "nope", None):
            self.assertEqual(404, self.post("/profile/template", {"id": bad})[0])


if __name__ == "__main__":
    unittest.main()
