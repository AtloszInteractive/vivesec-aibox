"""E32 S2: the template library -- storing through the closed OOXML check,
the check again on every read, the count limit, who sees which template
(Matrix rooms, the Office AI's everybody), and the administration and user
endpoints over HTTP with every parameter in a JSON POST body (the ViVeSecBox
tile relays no X- headers and no GET query). All packages are built here."""
import base64
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import acl
import ooxml_guard_test as ogt
import template_library as tl
import templates
import templates_test
from store_http_test import OTHER, ROOM, StandaloneHttpCase
from templates_test import StreamScanner

book, deck, word = ogt.book, ogt.deck, ogt.word
ATTACHED = ogt.AttachedTemplateTest.TARGETS[1]


def attached_word():
    return ogt.AttachedTemplateTest.with_template(ogt.AttachedTemplateTest(), ATTACHED)


def macro_word():
    return word(**{"word/vbaProject.bin": b"x"})


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.lib = tl.TemplateLibrary(self.dir.name, max_templates=3)

    def stored_path(self, entry):
        return os.path.join(self.dir.name, "library", "%s.%s" % (entry["id"], entry["ext"]))

    def test_add_list_fetch_and_delete_every_format(self):
        report = self.lib.add(word(), "Napi jelentés.docx", "anna", rooms=[ROOM])
        sheet = self.lib.add(book(template=True), "Heti.xltx", "anna", all_rooms=True)
        slides = self.lib.add(deck(template=True), "C:\\sablonok\\Arculat.potx", "anna",
                              rooms=[OTHER + "/"])
        self.assertEqual([e["id"] for e in self.lib.entries()],
                         [slides["id"], sheet["id"], report["id"]])
        self.assertEqual((slides["name"], slides["format"], slides["template"], slides["rooms"]),
                         ("Arculat.potx", "pptx", True, [OTHER]))
        self.assertEqual((sheet["format"], sheet["all_rooms"], sheet["rooms"]),
                         ("xlsx", True, []))
        self.assertEqual(report["summary"]["format"], "docx")
        raw, pkg, entry = self.lib.fetch(sheet["id"], [ROOM])
        self.assertEqual((pkg.format, pkg.template, entry["name"]), ("xlsx", True, "Heti.xltx"))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), sheet["sha256"])
        self.lib.delete(sheet["id"])
        self.assertFalse(os.path.exists(self.stored_path(sheet)))
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.fetch(sheet["id"], None)
        self.assertEqual(caught.exception.code, "not_found")

    def test_a_presentation_is_the_default_slide_master(self):
        slides = self.lib.add(deck(template=True), "Arculat.potx", "anna", rooms=[OTHER + "/"])
        plain = self.lib.add(deck(), "Masik.pptx", "anna", all_rooms=True)
        document = self.lib.add(word(), "a.docx", "anna", all_rooms=True)
        self.assertIsNone(self.lib.default_master(None))
        self.assertFalse(tl.public(slides)["default_master"])
        for template_id, code in ((document["id"], "not_presentation"),
                                  ("0" * 24, "not_found")):
            with self.assertRaises(tl.LibraryError) as caught:
                self.lib.set_default(template_id, "anna")
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(self.lib.set_default(slides["id"], "anna")["id"], slides["id"])
        raw, pkg, entry = self.lib.default_master(None)
        self.assertEqual((pkg.format, pkg.template, entry["id"]), ("pptx", True, slides["id"]))
        self.assertIsNone(self.lib.default_master([ROOM]))     # not a template of that room
        self.assertEqual(self.lib.default_master([OTHER])[2]["id"], slides["id"])
        self.lib.set_default(plain["id"], "anna")               # at most one
        self.assertEqual([e["id"] for e in self.lib.entries() if e.get("default_master")],
                         [plain["id"]])
        self.assertTrue(tl.public(self.lib.fetch(plain["id"], None)[2])["default_master"])
        with open(self.stored_path(plain), "ab") as handle:    # changed on disk: built-in look
            handle.write(b"x")
        self.assertIsNone(self.lib.default_master(None))
        self.assertIsNone(self.lib.set_default(None, "anna"))
        self.assertEqual([e for e in self.lib.entries() if e.get("default_master")], [])
        self.lib.set_default(slides["id"], "anna")
        self.lib.delete(slides["id"])
        self.assertIsNone(self.lib.default_master(None))

    def test_an_attached_template_is_dropped_and_told(self):
        entry = self.lib.add(attached_word(), "Arculat.dotx", "anna", all_rooms=True)
        self.assertEqual(entry["notices"], [{"code": "attached_template_removed",
                                             "detail": ATTACHED}])
        with open(self.stored_path(entry), "rb") as handle:
            stored = handle.read()
        self.assertNotIn(b"attachedTemplate", stored)
        self.assertEqual(entry["sha256"], hashlib.sha256(stored).hexdigest())
        _raw, pkg, _ = self.lib.fetch(entry["id"], None)
        self.assertEqual(pkg.notices, [])

    def test_a_refused_package_is_not_kept(self):
        for raw, name, code in ((macro_word(), "a.docx", "macros"),
                                (word(), "a.docm", "macros"),
                                (word(), "a.xlsx", "not_xlsx"),
                                (b"not a zip", "a.pptx", "not_pptx"),
                                (word(), "a.txt", "not_ooxml")):
            with self.assertRaises(tl.LibraryError) as caught:
                self.lib.add(raw, name, "anna", all_rooms=True)
            self.assertEqual(caught.exception.code, code, name)
        self.assertEqual(self.lib.entries(), [])
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "library", "index.json")))

    def test_a_stored_copy_that_no_longer_passes_is_not_used(self):
        entry = self.lib.add(word(), "a.docx", "anna", all_rooms=True)
        with open(self.stored_path(entry), "wb") as handle:
            handle.write(b"garbage")
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.fetch(entry["id"], None)
        self.assertEqual(caught.exception.code, "broken")
        # Changed together with its hash: the closed check refuses it again.
        bad = macro_word()
        with open(self.stored_path(entry), "wb") as handle:
            handle.write(bad)
        index = os.path.join(self.dir.name, "library", "index.json")
        with open(index, encoding="utf-8") as handle:
            data = json.load(handle)
        data["templates"][0]["sha256"] = hashlib.sha256(bad).hexdigest()
        with open(index, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.fetch(entry["id"], None)
        self.assertEqual(caught.exception.code, "macros")
        os.unlink(self.stored_path(entry))
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.fetch(entry["id"], None)
        self.assertEqual(caught.exception.code, "broken")

    def test_who_sees_a_template(self):
        mine = self.lib.add(word(), "mine.docx", "anna", rooms=[ROOM])
        every = self.lib.add(word(), "every.docx", "anna", all_rooms=True)
        nobody = self.lib.add(word(), "nobody.docx", "anna")
        self.assertEqual({e["id"] for e in self.lib.listing([ROOM + "/"])},
                         {mine["id"], every["id"]})
        self.assertEqual({e["id"] for e in self.lib.listing([OTHER])}, {every["id"]})
        self.assertEqual(self.lib.listing([]), [])
        # The Office AI: every template, no assignment.
        self.assertEqual(len(self.lib.listing(None)), 3)
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.fetch(mine["id"], [OTHER])
        self.assertEqual(caught.exception.code, "not_visible")
        self.assertEqual(self.lib.fetch(nobody["id"], None)[2]["id"], nobody["id"])
        self.lib.assign(nobody["id"], False, [OTHER], "anna")
        self.assertEqual(self.lib.fetch(nobody["id"], [OTHER])[2]["rooms"], [OTHER])
        for rooms in (["/etc"], [ROOM + "/../other"], [ROOM + "/sub"], "x", [1]):
            with self.assertRaises(tl.LibraryError) as caught:
                self.lib.assign(mine["id"], False, rooms, "anna")
            self.assertEqual(caught.exception.code, "invalid_rooms", rooms)

    def test_limits_and_names(self):
        first = self.lib.add(word(), "a.docx", "anna")
        self.lib.add(word(), "b.docx", "anna")
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.add(word(), "A.DOCX", "anna")
        self.assertEqual(caught.exception.code, "name_exists")
        self.lib.add(word(), "c.docx", "anna")
        with self.assertRaises(tl.LibraryError) as caught:
            self.lib.add(word(), "d.docx", "anna")
        self.assertEqual(caught.exception.code, "library_full")
        self.assertEqual(len(os.listdir(os.path.join(self.dir.name, "library"))), 4)
        renamed = self.lib.rename(first["id"], "Napi jelentés (minta)", "bela")
        self.assertEqual((renamed["name"], renamed["updated_by"]),
                         ("Napi jelentés (minta)", "bela"))
        for name in ("", "   ", "x" * 121, None):
            with self.assertRaises(tl.LibraryError) as caught:
                self.lib.rename(first["id"], name, "bela")
            self.assertEqual(caught.exception.code, "invalid_name")
        self.assertEqual([tl.max_from_env(v) for v in (None, "", "x", "0", "501", "7")],
                         [50, 50, 50, 50, 50, 7])

    def test_off_and_unreadable(self):
        off = tl.TemplateLibrary.from_env({"ADAPTER_TEMPLATES_DIR": " "})
        self.assertFalse(off.configured)
        with self.assertRaises(tl.LibraryError) as caught:
            off.add(word(), "a.docx", "anna")
        self.assertEqual(caught.exception.code, "library_not_configured")
        lib = tl.TemplateLibrary.from_env({"ADAPTER_TEMPLATES_DIR": self.dir.name,
                                           "ADAPTER_TEMPLATE_LIBRARY_MAX": "9"})
        self.assertEqual((lib.root, lib.max_templates),
                         (os.path.join(self.dir.name, "library"), 9))
        lib.add(word(), "a.docx", "anna")
        with open(os.path.join(lib.root, "index.json"), "w") as handle:
            handle.write("{nope")
        for call in (lib.entries, lambda: lib.add(word(), "b.docx", "anna")):
            with self.assertRaises(tl.LibraryError) as caught:
                call()
            self.assertEqual(caught.exception.code, "library_unreadable")


class LibraryHttpTest(StandaloneHttpCase):
    ADMIN = "/api/v1/ui/admin/templates/library/"
    USER_LIST = "/api/v1/ui/templates/library/list"

    def setUp(self):
        super().setUp()
        root = os.path.join(self.dir.name, "templates")
        self.library = tl.TemplateLibrary(root, max_templates=4)
        self.clamd = StreamScanner()
        for name, value in (("TEMPLATE_LIBRARY", self.library), ("CLAMD", self.clamd),
                            ("TEMPLATES", templates.TemplateStore(root))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def office(self, on=True):
        patcher = patch.object(self.service, "_office_agent_on", lambda: on)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, path, body, **who):
        """A POST with a JSON body and nothing else the tile would drop: no X-
        headers, no query string."""
        status, answer = self.call("POST", path, body, **who)
        return status, answer

    def upload(self, raw, name, **fields):
        body = dict(fields, name=name, content_b64=base64.b64encode(raw).decode("ascii"))
        return self.send(self.ADMIN + "upload", body)

    def events(self):
        return [(e["action"], e.get("reason")) for e in reversed(self.store.tail_events())]

    def test_only_administrators(self):
        entry = self.library.add(word(), "a.docx", "anna", all_rooms=True)
        upload = {"name": "b.docx", "content_b64": base64.b64encode(word()).decode()}
        for action, body in (("list", {}), ("upload", upload),
                             ("rename", {"id": entry["id"], "name": "x"}),
                             ("assign", {"id": entry["id"], "all_rooms": False, "rooms": []}),
                             ("delete", {"id": entry["id"]})):
            status, answer = self.send(self.ADMIN + action, body, roles=("analyst",))
            self.assertEqual((status, answer.get("error")), (403, "forbidden"), action)
        self.assertEqual([(e["name"], e["all_rooms"]) for e in self.library.entries()],
                         [("a.docx", True)])

    def test_upload_list_rename_assign_and_delete(self):
        status, body = self.upload(word(), "Napi jelentés.docx", rooms=[ROOM])
        self.assertEqual(status, 200, body)
        entry = body["template"]
        self.assertEqual((entry["name"], entry["format"], entry["rooms"], entry["uploaded_by"]),
                         ("Napi jelentés.docx", "docx", [ROOM], "anna"))
        self.assertTrue(body["assignment"])
        status, body = self.send(self.ADMIN + "list", {})
        self.assertEqual((status, [e["id"] for e in body["templates"]]), (200, [entry["id"]]))
        self.assertEqual(body["limits"]["max_templates"], 4)
        status, body = self.send(self.ADMIN + "rename", {"id": entry["id"], "name": "Napi"})
        self.assertEqual((status, body["template"]["name"]), (200, "Napi"))
        status, body = self.send(self.ADMIN + "assign",
                                 {"id": entry["id"], "all_rooms": True, "rooms": [OTHER]})
        self.assertEqual((status, body["template"]["all_rooms"], body["template"]["rooms"]),
                         (200, True, []))
        status, body = self.send(self.ADMIN + "assign",
                                 {"id": entry["id"], "all_rooms": False, "rooms": ["/etc"]})
        self.assertEqual((status, body["error"]), (400, "invalid_rooms"))
        status, body = self.send(self.ADMIN + "delete", {"id": entry["id"]})
        self.assertEqual((status, body["templates"]), (200, []))
        status, body = self.send(self.ADMIN + "delete", {"id": entry["id"]})
        self.assertEqual((status, body["error"]), (404, "not_found"))
        self.assertEqual([a for a, _ in self.events()],
                         ["template_upload", "template_rename", "template_assign",
                          "template_delete"])

    def test_refused_uploads_are_audited_and_not_kept(self):
        status, body = self.upload(macro_word(), "a.docx", all_rooms=True)
        self.assertEqual((status, body["error"]), (422, "macros"))
        with patch.object(self.clamd, "scan_stream", lambda _stream: ("infected", "Eicar")):
            status, body = self.upload(word(), "b.docx")
        self.assertEqual((status, body["error"]), (422, "infected"))
        status, body = self.send(self.ADMIN + "upload", {"name": "c.docx", "content_b64": "%%"})
        self.assertEqual((status, body["error"]), (400, "invalid_content"))
        with patch.object(tl, "MAX_BYTES", 100):
            status, body = self.upload(word(), "d.docx")
        self.assertEqual((status, body["error"]), (413, "too_large"))
        self.assertEqual(self.library.entries(), [])
        self.assertEqual(self.events(), [("template_rejected", "macros"),
                                         ("template_rejected", "infected")])

    def test_the_default_slide_master_is_set_by_an_administrator_for_a_presentation_only(self):
        entry = self.library.add(deck(template=True), "Arculat.potx", "anna", all_rooms=True)
        document = self.library.add(word(), "a.docx", "anna", all_rooms=True)
        status, body = self.send(self.ADMIN + "default", {"id": entry["id"]}, roles=("analyst",))
        self.assertEqual((status, body.get("error")), (403, "forbidden"))
        self.assertIsNone(self.library.default_master(None))
        status, body = self.send(self.ADMIN + "default", {"id": document["id"]})
        self.assertEqual((status, body["error"]), (422, "not_presentation"))
        status, body = self.send(self.ADMIN + "default", {"id": 5})
        self.assertEqual((status, body["error"]), (400, "invalid_id"))
        status, body = self.send(self.ADMIN + "default", {"id": "0" * 24})
        self.assertEqual((status, body["error"]), (404, "not_found"))
        status, body = self.send(self.ADMIN + "default", {"id": entry["id"]})
        self.assertEqual((status, body["template"]["id"]), (200, entry["id"]), body)
        self.assertEqual({t["id"]: bool(t.get("default_master")) for t in body["templates"]},
                         {entry["id"]: True, document["id"]: False})
        status, body = self.send(self.USER_LIST, {})
        self.assertEqual([t["default_master"] for t in body["templates"]
                          if t["id"] == entry["id"]], [True])
        status, body = self.send(self.ADMIN + "default", {"id": None})
        self.assertEqual((status, body["template"]), (200, None))
        self.assertIsNone(self.library.default_master(None))
        self.assertEqual([a for a, _ in self.events()], ["template_default", "template_default"])

    def test_a_chunked_body_is_read_within_its_bound(self):
        def chunked(raw):
            data = json.dumps({"name": "a.docx", "all_rooms": True,
                               "content_b64": base64.b64encode(raw).decode()}).encode()
            headers = self.headers()
            headers["Content-Type"] = "application/json"
            status, answer, _ = self.request("POST", self.ADMIN + "upload",
                                             iter([data[:100], data[100:]]), headers, True)
            return status, json.loads(answer.decode("utf-8"))

        status, body = chunked(word())
        self.assertEqual((status, body["template"]["all_rooms"]), (200, True), body)
        with patch.object(tl, "MAX_BYTES", 100):
            status, body = chunked(word())
        self.assertEqual((status, body["error"]), (413, "too_large"))

    def test_the_count_limit(self):
        for index in range(4):
            status, _ = self.upload(word(), "t%d.docx" % index)
            self.assertEqual(status, 200)
        status, body = self.upload(word(), "t4.docx")
        self.assertEqual((status, body["error"]), (409, "library_full"))

    def test_an_attached_template_is_dropped_and_the_administrator_told(self):
        status, body = self.upload(attached_word(), "Arculat.dotx", all_rooms=True)
        self.assertEqual(status, 200, body)
        self.assertEqual([n["code"] for n in body["template"]["notices"]],
                         ["attached_template_removed"])
        upload = [e for e in self.store.tail_events() if e["action"] == "template_upload"]
        self.assertEqual(upload[0]["notices"], ["attached_template_removed"])

    def test_the_matrix_user_list_follows_the_rooms(self):
        mine = self.library.add(word(), "mine.docx", "anna", rooms=[ROOM])
        other = self.library.add(word(), "other.docx", "anna", rooms=[OTHER])
        every = self.library.add(book(), "every.xlsx", "anna", all_rooms=True)
        self.library.add(deck(), "none.pptx", "anna")
        status, body = self.send(self.USER_LIST, {}, user="bela", roles=("analyst",))
        self.assertEqual(status, 200, body)
        self.assertEqual({e["id"] for e in body["templates"]}, {mine["id"], every["id"]})
        self.assertNotIn("rooms", body["templates"][0])
        # The client may not widen its scope.
        status, _ = self.send(self.USER_LIST, {"drives": [OTHER + "/"]}, user="bela",
                              roles=("analyst",))
        self.assertEqual(status, 403)
        status, body = self.send(self.USER_LIST, {}, user="bela", roles=("analyst",),
                                 drives=(OTHER + "/",), drive=OTHER + "/")
        self.assertEqual({e["id"] for e in body["templates"]}, {other["id"], every["id"]})
        # The task path decides the same.
        access = acl.Access(["user:bela"], 1, True).to_dict()
        self.assertEqual(self.service.library_template(mine["id"], [ROOM], access)[2]["id"],
                         mine["id"])
        with self.assertRaises(tl.LibraryError) as caught:
            self.service.library_template(mine["id"], [OTHER], access)
        self.assertEqual(caught.exception.code, "not_visible")
        self.assertEqual(self.service.library_rooms([ROOM], None), [])

    def test_the_office_ai_has_no_assignment(self):
        self.office()
        status, body = self.upload(word(), "a.docx", all_rooms=False, rooms=[OTHER])
        self.assertEqual(status, 200, body)
        self.assertEqual((body["template"]["all_rooms"], body["assignment"]), (True, False))
        self.library.add(word(), "b.docx", "anna", rooms=[OTHER])
        status, body = self.send(self.ADMIN + "assign", {"id": body["template"]["id"],
                                                         "all_rooms": False, "rooms": [ROOM]})
        self.assertEqual((status, body["error"]), (409, "assignment_off"))
        status, body = self.send(self.USER_LIST, {}, user="bela", roles=("analyst",))
        self.assertEqual((status, len(body["templates"])), (200, 2))

    def test_not_configured(self):
        with patch.object(self.service, "TEMPLATE_LIBRARY", tl.TemplateLibrary(None)):
            status, body = self.upload(word(), "a.docx")
            self.assertEqual((status, body["error"]), (409, "library_not_configured"))
            status, body = self.send(self.USER_LIST, {}, user="bela", roles=("analyst",))
            self.assertEqual((status, body["configured"], body["templates"]), (200, False, []))

    def test_the_word_frame_upload_in_a_json_body_tells_its_notices(self):
        raw = templates_test.word_file()
        status, body = self.send("/api/v1/ui/admin/templates/docx",
                                 {"name": "Arculat.dotx",
                                  "content_b64": base64.b64encode(raw).decode("ascii")})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["version"]["name"], "Arculat.dotx")
        self.assertEqual([n["code"] for n in body["version"]["notices"]],
                         ["attached_template_removed"])
        status, body = self.send("/api/v1/ui/admin/templates/docx",
                                 {"name": "x.docx", "content_b64": ""})
        self.assertEqual((status, body["error"]), (400, "invalid_content"))


if __name__ == "__main__":
    unittest.main()
