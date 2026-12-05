"""R-K9 / K2: the Office chat's retrieval (chat_focus), its "not found" answer and
the upload filter. The RAG and the model are fakes: these tests show which files
the passages may come from and what the box says, not how well a real model
answers or how good the real embedding's ranking is (harness: usecase_eval.py chat)."""
import json
import tempfile
import unittest
import uuid
from unittest.mock import patch

import chat_focus as cf
import jobstore
import llm
import office_task
from store_http_test import ROOM, StandaloneHttpCase

D = "/storage/drives/room"


def ctx(path, score=0.5, text=None, chunk=1):
    return {"source_path": path, "text": text or "szöveg %s" % path, "score": score,
            "chunk_id": "%s#%d" % (path, chunk)}


class FakeSearch:
    """search(question, top_k, max_tokens, source_paths) over a fixed ranking."""

    def __init__(self, ranked):
        self.ranked = ranked
        self.calls = []

    def __call__(self, question, top_k, max_tokens, source_paths=None):
        self.calls.append((top_k, list(source_paths or [])))
        allowed = set(source_paths or [])
        hits = sorted((c for c in self.ranked if not allowed or c["source_path"] in allowed),
                      key=lambda c: -c["score"])
        return [dict(c) for c in hits[:top_k]]


class CodesTest(unittest.TestCase):
    def test_the_codes_a_question_writes(self):
        self.assertEqual(cf.question_codes("UC11: csoportosítsd; UC 3 és K-1042"),
                         [("uc", 11, ""), ("uc", 3, ""), ("k", 1042, "")])
        self.assertEqual(cf.question_codes("UC03v2 auditcsomag"), [("uc", 3, "v2")])

    def test_periods_years_and_standards_are_not_codes(self):
        self.assertEqual(cf.question_codes("W46 és KW 47, Q1, H2, 2026, ISO 13485, v2, a 3. hét"),
                         [])

    def test_a_code_points_to_its_files_and_folders(self):
        files = [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC03v2__SOP.xlsx",
                 D + "/03_Medtech/UC01__panasz.xlsx", D + "/UC11_Gyartas/lapok.xlsx",
                 D + "/UC11_Gyartas/sub/kezikonyv.pdf", D + "/09_Irodai_sablonok/minta.docx"]
        chosen, basis, folders = cf.focus("A UC11 hibái", files, [D])
        self.assertEqual((chosen, basis, folders),
                         ([D + "/UC11_Gyartas/lapok.xlsx", D + "/UC11_Gyartas/sub/kezikonyv.pdf"],
                          cf.BASIS_CODE, ["UC11_Gyartas", "UC11_Gyartas/sub"]))
        # Without a suffix both versions of a case; with one, only that version.
        self.assertEqual(cf.focus("UC03 auditcsomag", files, [D])[0],
                         [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC03v2__SOP.xlsx"])
        self.assertEqual(cf.focus("UC3v2", files, [D])[0], [D + "/03_Medtech/UC03v2__SOP.xlsx"])
        # A code no file has, and a plain question: no focus.
        self.assertEqual(cf.focus("UC99 tételei", files, [D]), ([], None, []))
        self.assertEqual(cf.focus("Mikor jár le a szerződés?", files, [D]), ([], None, []))

    def test_a_product_code_on_one_file_is_not_a_group(self):
        # "HX-500 hibái" is about the machine: its manual alone would leave out the
        # maintenance sheets that list its faults.
        files = [D + "/05_Gyartas/HX-500_kezikonyv.pdf", D + "/05_Gyartas/karbantartas.xlsx",
                 D + "/05_Gyartas/K-1042_panasz.pdf", D + "/05_Gyartas/K-1042_valasz.docx",
                 D + "/usecase/v1-UC03/audit.xlsx"]
        self.assertEqual(cf.focus("A HX-500 hibái", files, [D]), ([], None, []))
        # Two files of one code are a matter; a code inside a folder name counts.
        self.assertEqual(cf.focus("K-1042 ügy", files, [D])[0],
                         [D + "/05_Gyartas/K-1042_panasz.pdf", D + "/05_Gyartas/K-1042_valasz.docx"])
        self.assertEqual(cf.focus("UC03 auditcsomag", files, [D])[0],
                         [D + "/usecase/v1-UC03/audit.xlsx"])

    def test_a_named_folder_and_a_code_inside_it(self):
        files = [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC01__panasz.xlsx",
                 D + "/05_Gyartas/UC03__lap.xlsx"]
        self.assertEqual(cf.focus("a 03_Medtech mappa", files, [D])[:2],
                         ([D + "/03_Medtech/UC01__panasz.xlsx", D + "/03_Medtech/UC03__audit.xlsx"],
                          cf.BASIS_FOLDER))
        self.assertEqual(cf.focus("a 03_Medtech mappában az UC03", files, [D])[0],
                         [D + "/03_Medtech/UC03__audit.xlsx"])


class RetrieveTest(unittest.TestCase):
    MED = D + "/03_Medtech"
    GY = D + "/05_Gyartas"
    SAVED = D + "/ViveSec/2026-12"

    def files(self):
        return [self.MED + "/UC01__szervizlapok.pdf", self.MED + "/UC01__panaszok.xlsx",
                self.GY + "/UC11__karbantartasi_lapok.xlsx", self.GY + "/UC11__kezikonyv.pdf"]

    def keep(self, path):
        return not path.startswith(self.SAVED + "/")

    def test_named_files_are_searched_as_before(self):
        search = FakeSearch([ctx(self.MED + "/UC01__panaszok.xlsx")])
        contexts, info = cf.retrieve("q", search, 5, 4000, self.files(), [D],
                                     named=[self.MED + "/UC01__panaszok.xlsx"])
        self.assertEqual(search.calls, [(5, [self.MED + "/UC01__panaszok.xlsx"])])
        self.assertEqual(info["basis"], cf.BASIS_NAMED)
        self.assertEqual(len(contexts), 1)

    def test_a_code_narrows_the_search_to_its_files(self):
        # The UC01 service sheets rank first, as in the test (J09: UC11 -> UC01).
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9),
                             ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.6),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.5)])
        contexts, info = cf.retrieve("UC11: csoportosítsd a tüneteket", search, 5, 4000,
                                     self.files(), [D], keep=self.keep)
        self.assertEqual({c["source_path"] for c in contexts},
                         {self.GY + "/UC11__karbantartasi_lapok.xlsx",
                          self.GY + "/UC11__kezikonyv.pdf"})
        self.assertTrue(all(paths and all("/UC11__" in p for p in paths)
                            for _, paths in search.calls))
        self.assertEqual((info["basis"], info["folders"], info["codes"]),
                         (cf.BASIS_CODE, ["05_Gyartas"], ["uc11"]))

    def test_nothing_in_the_named_place_is_not_answered_from_another_case(self):
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9)])
        contexts, info = cf.retrieve("UC11 hibái", search, 5, 4000, self.files(), [D],
                                     keep=self.keep)
        self.assertEqual(contexts, [])
        self.assertEqual((info["basis"], info["folders"]), (cf.BASIS_CODE, ["05_Gyartas"]))

    def test_our_saved_answers_are_left_out_before_the_cut(self):
        # J45: five saved answers to the same question rank first; the old cut of 5
        # then left nothing once they were taken out.
        saved = [ctx(self.SAVED + "/2026-12-04 20%02d valasz.docx" % i, 0.95, chunk=i)
                 for i in range(5)]
        search = FakeSearch(saved + [ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.6),
                                     ctx(self.GY + "/UC11__kezikonyv.pdf", 0.5)])
        contexts, info = cf.retrieve("karbantartási lapok tünetei", search, 5, 4000,
                                     self.files(), [D], keep=self.keep)
        self.assertTrue(contexts)
        self.assertFalse(any(c["source_path"].startswith(self.SAVED) for c in contexts))
        self.assertEqual(search.calls[0][0], cf.POOL_K)

    def test_an_unnamed_question_is_kept_to_the_files_its_words_point_to(self):
        # The pool mixes two cases; the request's words name UC11's files.
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9),
                             ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.8),
                             ctx(self.MED + "/UC01__panaszok.xlsx", 0.7),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.6)])
        contexts, info = cf.retrieve("Csoportosítsd a karbantartási lapok tüneteit, nézd meg "
                                     "a kézikönyvet", search, 5, 4000, self.files(), [D],
                                     keep=self.keep)
        self.assertEqual({c["source_path"] for c in contexts},
                         {self.GY + "/UC11__karbantartasi_lapok.xlsx",
                          self.GY + "/UC11__kezikonyv.pdf"})
        self.assertEqual((info["basis"], info["folders"]), (cf.BASIS_FOCUS, ["05_Gyartas"]))

    def test_many_files_are_searched_in_batches_merged_by_score(self):
        files = [self.GY + "/UC11__f%02d.csv" % i for i in range(45)]
        ranked = [ctx(path, 0.1 + i / 100.0) for i, path in enumerate(files)]
        search = FakeSearch(ranked)
        contexts, _ = cf.retrieve("UC11", search, 3, 4000, files, [D])
        self.assertEqual([len(paths) for _, paths in search.calls], [20, 20, 5])
        self.assertEqual([c["source_path"] for c in contexts], files[44:41:-1])
        again, _ = cf.retrieve("UC11", FakeSearch(list(reversed(ranked))), 3, 4000, files, [D])
        self.assertEqual(again, contexts)

    def test_the_budget_is_the_rag_s(self):
        long = " ".join(["szó"] * 3000)
        search = FakeSearch([ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.9, long),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.8)])
        contexts, _ = cf.retrieve("UC11", search, 5, 4000, self.files(), [D])
        self.assertEqual(len(contexts), 2)
        contexts = cf._cut(search.ranked + [ctx(self.GY + "/x.pdf", 0.1, long)], 5, 4000)
        self.assertEqual(len(contexts), 2)


class UploadFilterTest(unittest.TestCase):
    def test_requests_go_in_four_languages(self):
        for text in ("A fájl tartalma nincs meg, másold be.",
                     "Kérlek, töltsd fel a fájlt, vagy csatold a dokumentumot.",
                     "Ha feltöltöd az Excel-fájlt, kiszámolom.",
                     "Please paste the content of the file here.",
                     "If you upload the spreadsheet, I can compute it.",
                     "Bitte laden Sie die Datei hoch.",
                     "Upload venligst filen her.",
                     "Vedhæft venligst dokumentet."):
            with self.subTest(text=text):
                self.assertEqual(llm.strip_upload_requests(text), ("", 1))

    def test_the_rest_of_the_answer_stays_verbatim(self):
        text = ("A CAPA-12 nyitott [#1].\nNem találtam a képzési adatokat. Kérlek, másold be "
                "ide a táblázatot.\n- Másold be a fájlt ide.\n- A SOP-7 lejárt [#2].")
        self.assertEqual(llm.strip_upload_requests(text),
                         ("A CAPA-12 nyitott [#1].\nNem találtam a képzési adatokat.\n"
                          "- A SOP-7 lejárt [#2].", 2))

    def test_document_text_tables_negations_are_not_requests(self):
        for text in ("Az SOP szerint töltse fel a tartályt 5 literre [#2].",
                     "| Lépés | Teendő |\n| 1 | Töltsd fel a fájlt |",
                     "> Töltsd fel a fájlt",
                     "A beszállítónak csatolnia kell a tanúsítványt.",
                     "A raktárat fel kell tölteni 200 darabra.",
                     "Nem kell semmit feltöltened.",
                     "Nothing needs to be uploaded.",
                     "```\npaste the file here\n```"):
            with self.subTest(text=text):
                self.assertEqual(llm.strip_upload_requests(text), (text, 0))

    def test_where_it_searched_and_what_to_do_in_four_languages(self):
        hu = llm.office_not_found("Hungarian", ["AI Use Case Teszt"], ["05_Gyartas"])
        self.assertIn("Kerestem itt: AI Use Case Teszt (mappa: 05_Gyartas).", hu)
        self.assertIn("futtasd feladatként", hu)
        many = llm.office_not_found("English", ["Drive"], ["f%d" % i for i in range(8)])
        self.assertIn("I searched: Drive (folder: f0, f1, f2, f3, f4 …).", many)
        for lang, words in (("Hungarian", ("feltöltened", "feladatként", "mappa: 05_Gyartas")),
                            ("English", ("uploaded", "task", "folder: 05_Gyartas")),
                            ("Danish", ("uploades", "opgave", "mappe: 05_Gyartas")),
                            ("German", ("hochgeladen", "Aufgabe", "Ordner: 05_Gyartas"))):
            hint = llm.office_hint(lang, ["Drive"], ["05_Gyartas"])
            for word in words:
                self.assertIn(word, hint)
        # The Matrix AI's sentence is unchanged; no drive, no "searched" part.
        self.assertNotIn("Kerestem", llm.office_not_found("Hungarian"))


UC = ROOM + "/05_Gyartas"
MED = ROOM + "/03_Medtech"
SAVED = ROOM + "/ViveSec/2026-12"
TEXTS = {
    MED + "/UC01__szervizlapok.pdf": "Szervizlap: HX-500 túlmelegedés, ventilátor csere.",
    UC + "/UC11__karbantartasi_lapok.xlsx": "Gépcsalád HX; tünet: túlmelegedés; javítás.",
    UC + "/UC11__kezikonyv.pdf": "HX-500 kézikönyv: hibakeresési sorrend.",
}
CARD = "Futtassam feladatként? Javasolt fájlok: UC11__karbantartasi_lapok.xlsx"


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.ranked = [MED + "/UC01__szervizlapok.pdf", UC + "/UC11__karbantartasi_lapok.xlsx",
                       UC + "/UC11__kezikonyv.pdf"]
        self.seen = {}
        self.reply = "A HX gépcsaládnál túlmelegedés ismétlődik [#1]."
        for path in list(TEXTS) + [SAVED + "/2026-12-04 2041 valasz.docx"]:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/rag/search_context":
            allowed = set(body.get("source_paths") or [])
            hits = [p for p in self.ranked if not allowed or p in allowed][:body["top_k"]]
            return {"contexts": [{"text": TEXTS.get(p, "korábbi mentett válasz"),
                                  "source_path": p, "chunk_id": p + "#1", "score": 0.7}
                                 for p in hits]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def generate(self, question, contexts, **kwargs):
        self.seen.update(kwargs, contexts=contexts)
        return self.reply, "fake"

    def patches(self, office=True, model=True):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "condense", side_effect=self.condense)]
        if model:
            patches.append(patch.object(llm, "generate", self.generate))
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        return patches

    def condense(self, question, history, lang=None):
        self.seen["condensed"] = list(history)
        return question, False

    def ask(self, query, office=True, model=True, history=()):
        patches = self.patches(office, model)
        for patcher in patches:
            patcher.start()
        try:
            return self.service._answer(
                "anna", ROOM + "/", query, 5, "Hungarian", history_snapshot=list(history),
                access=self.service.ACL.access_for("anna", None, None))
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def searched(self):
        return [body for path, body in self.calls if path == "/rag/search_context"]

    def test_a_code_keeps_the_answer_to_its_case(self):
        result = self.ask("UC11: csoportosítsd az azonos tüneteket gépcsaládonként")
        self.assertEqual({c["source_path"] for c in self.seen["contexts"]},
                         {UC + "/UC11__karbantartasi_lapok.xlsx", UC + "/UC11__kezikonyv.pdf"})
        self.assertTrue(all(body["source_paths"] for body in self.searched()))
        self.assertEqual(self.seen["office"]["folders"], ["05_Gyartas"])
        self.assertEqual(result["office_focus"]["basis"], "code")
        self.assertNotIn("office_weak", result)

    def test_a_saved_answer_does_not_empty_the_context(self):
        # J45: saved answers to the same question rank first; the old cut of 5 then
        # left nothing once our own outputs were taken out.
        self.ranked = ["%s/2026-12-04 20%02d valasz.docx" % (SAVED, i)
                       for i in range(5)] + self.ranked
        self.ask("túlmelegedés karbantartási lapok")
        sources = [c["source_path"] for c in self.seen["contexts"]]
        self.assertTrue(sources)
        self.assertFalse(any(s.startswith(SAVED) for s in sources))

    def test_nothing_found_says_where_and_offers_the_task(self):
        self.ranked = [MED + "/UC01__szervizlapok.pdf"]
        jobs_dir = tempfile.TemporaryDirectory()
        self.addCleanup(jobs_dir.cleanup)
        access = self.service.ACL.access_for("anna", None, None)
        req_scope = self.service.scope.resolve(ROOM + "/")
        query = "UC11 tünetei"
        patches = self.patches(model=False) + [
            patch.object(self.service, "JOBS", jobstore.JobStore(jobs_dir.name)),
            patch.object(self.service, "SUGGEST_MODEL",
                         lambda system, user: json.dumps({"kind": "question"}))]
        for patcher in patches:
            patcher.start()
        try:
            results = []
            for suggest in (True, False):
                job_id = uuid.uuid4().hex
                request = {"query": query, "scope_drives": list(req_scope.drive_roots),
                           "access": access.to_dict(), "profile": "grounded", "history": []}
                if suggest:
                    request.update(suggest=True, office_mode="chat")
                self.service.JOBS.create(job_id, "anna", ROOM + "/", request)
                self.service._job_worker(job_id, "anna", ROOM + "/", query, 5, "Hungarian",
                                         history_snapshot=[])
                results.append(self.service.JOBS.get("anna", ROOM + "/", job_id)["result"])
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        offered, declined = results
        self.assertIn("(mappa: 05_Gyartas)", offered["answer"])
        self.assertIn("futtasd feladatként", offered["answer"])
        self.assertNotIn("Rendszerüzenet", offered["answer"])
        self.assertTrue(offered["office_weak"])
        self.assertEqual((offered["office_offer"]["kind"], offered["office_offer"]["by"]),
                         ("uncertain", "not_found"))
        # Turned down ("Dismiss" asks again with suggest: false): the answer alone.
        self.assertNotIn("office_offer", declined)

    def test_an_upload_request_is_taken_out_and_the_box_says_what_to_do(self):
        self.reply = ("A HX gépcsaládnál túlmelegedés ismétlődik [#1]. A javítások eredménye "
                      "nincs meg, másold be ide a fájl tartalmát.")
        result = self.ask("UC11 tünetei")
        self.assertIn("A HX gépcsaládnál túlmelegedés ismétlődik [#1].", result["answer"])
        self.assertNotIn("másold be", result["answer"])
        self.assertIn("> A fájlok a meghajtón vannak, semmit nem kell feltöltened", result["answer"])
        self.assertIn("(mappa: 05_Gyartas)", result["answer"])
        self.assertTrue(result["office_weak"])
        # Only a request: the box's own not-found answer instead.
        self.reply = "Kérlek, töltsd fel a fájlt."
        result = self.ask("UC11 tünetei")
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertNotIn("töltsd fel", result["answer"])

    def test_the_matrix_ai_is_unchanged(self):
        self.reply = "Kérlek, töltsd fel a fájlt."
        result = self.ask("UC11: csoportosítsd a tüneteket", office=False)
        self.assertIn("töltsd fel", result["answer"])
        self.assertEqual([(b["top_k"], b["source_paths"]) for b in self.searched()], [(5, [])])
        self.assertNotIn("office_focus", result)
        self.assertNotIn("office", self.seen)

    def test_a_dismissed_card_is_not_the_conversation(self):
        # T04: "Dismiss" asks the same question again; the card is not an answer.
        query = "UC11: csoportosítsd a tüneteket"
        history = [{"role": "user", "content": query},
                   {"role": "assistant", "content": CARD, "proposal_id": "p1",
                    "proposal_kind": "card"}]
        self.ask(query, history=history)
        self.assertEqual(self.seen["history"], [])
        self.assertNotIn("condensed", self.seen)
        self.assertTrue(self.seen["contexts"])
        # An answer with an offer under it stays in the conversation.
        earlier = [{"role": "user", "content": "Mi a HX-500?"},
                   {"role": "assistant", "content": "Egy gép [#1].", "proposal_id": "p2",
                    "proposal_kind": "offer"}]
        self.ask(query, history=earlier + history)
        self.assertEqual(self.seen["history"], earlier)
        self.assertEqual(self.seen["condensed"], earlier)


if __name__ == "__main__":
    unittest.main()
