"""R-M5: an Office chat question that needs every file (a list, a count, a total,
what is missing) reads its files whole, file by file, and says how many it read;
any other question, and the Matrix AI, keep the top-k search. The RAG and the
model are fakes: these tests say nothing about how well a real model answers or
how many of the 47 test questions it gets right."""
import json
import re
import tempfile
import unittest
import uuid
from unittest.mock import patch

import deep
import full_review as fr
import gpu_gate
import jobstore
import llm
import office_task
from store_http_test import OTHER, ROOM, StandaloneHttpCase


class KindTest(unittest.TestCase):
    POSITIVE = [
        ("Melyik szerződésből hiányzik a kötbér-klauzula?", fr.MISSING),
        ("melyik tetelbol hianyzik az azonosito", fr.MISSING),
        ("Melyik tételnél nincs megadva a sorozatszám?", fr.MISSING),
        ("Sorold fel az összes nyitott reklamációt!", fr.LIST),
        ("Hány panasz érkezett szeptemberben?", fr.COUNT),
        ("Mennyi a nyitott számlák összege összesen?", fr.TOTAL),
        ("Ellenőrizd az összes beszállítói szerződést.", fr.COMPLETE),
        ("Which contracts are missing a signature?", fr.MISSING),
        ("Which invoices do not have a purchase order number?", fr.MISSING),
        ("How many complaints were there in September?", fr.COUNT),
        ("What is the total of the open orders?", fr.TOTAL),
        ("List all suppliers with an expired certificate.", fr.LIST),
        ("Check every contract for a penalty clause.", fr.COMPLETE),
        ("Hvilke kontrakter mangler en underskrift?", fr.MISSING),
        ("Hvor mange klager kom der i september?", fr.COUNT),
        ("Hvad er beløbet i alt for de åbne ordrer?", fr.TOTAL),
        ("Opregn leverandørerne med udløbet certifikat.", fr.LIST),
        ("Gennemgå samtlige fakturaer.", fr.COMPLETE),
        ("In welchen Verträgen fehlt die Vertragsstrafe?", fr.MISSING),
        ("Wie viele Reklamationen gab es im September?", fr.COUNT),
        ("Wie hoch ist die Summe der offenen Rechnungen?", fr.TOTAL),
        ("Liste alle Lieferanten mit abgelaufenem Zertifikat auf.", fr.LIST),
        ("Prüfe sämtliche Verträge auf eine Vertragsstrafe.", fr.COMPLETE),
        ("Hány darab számla érkezett?", fr.COUNT),
        ("Hány naplóbejegyzés van?", fr.COUNT),
        ("Mennyi az ajánlatok bruttó összege?", fr.TOTAL),
        ("Add meg minden számla összegét.", fr.TOTAL),
    ]
    NEGATIVE = [
        # Test 6, V1/V6: one quantity or one amount, not every file.
        "Hány nappal az audit napja előtt járt le a Fürjes Műanyagtechnika minősítése?",
        "Hány napig érvényes az ajánlat?",
        "Hány százalékkal nőtt a költség?",
        "Mennyi a szerződés összege?",
        "Mi a számla végösszege?",
        "How many days before the audit did the qualification expire?",
        "Hvor mange dage før auditten udløb certifikatet?",
        "Wie viele Tage vor dem Audit lief die Qualifikation ab?",
        "Mi a felmondási idő a bérleti szerződésben?",
        "Foglald össze a jegyzőkönyvet!",
        "Ki írta alá a szerződést?",
        "Mennyibe kerül a licenc?",
        "Hány éves a cég?",
        "Who signed the lease?",
        "Summarize the meeting minutes.",
        "Is the price list up to date?",
        "Write the summary without tables.",
        "Hvad er opsigelsesfristen?",
        "Opsummer referatet.",
        "Hvem har underskrevet kontrakten?",
        "Wer hat den Vertrag unterschrieben?",
        "Fasse das Protokoll zusammen.",
        "Was kostet die Lizenz?",
        "",
    ]

    def test_questions_that_need_every_file(self):
        for question, kind in self.POSITIVE:
            with self.subTest(question=question):
                self.assertEqual(fr.kind(question), kind)

    def test_questions_the_best_passages_answer(self):
        for question in self.NEGATIVE:
            with self.subTest(question=question):
                self.assertIsNone(fr.kind(question))


class Model:
    """The map step's model: every FILE gets an answer, every excerpt with
    HIÁNYZIK a finding quoting it; `invent` adds a quote no excerpt holds.
    Every call is kept with the GPU gate class it ran in."""

    def __init__(self, invent=False, fail=False):
        self.invent = invent
        self.fail = fail
        self.calls = []

    def __call__(self, system, user, **kwargs):
        if not user.startswith("QUESTION:"):
            return "", 0, 0  # not the map step (the thread's title, in its own thread)
        self.calls.append((user, gpu_gate.current_class()))
        if self.fail:
            raise OSError("model down")
        files = re.findall(r"^FILE (\d+): (.+)$", user, re.M)
        excerpts = re.findall(r"^\[(\d+)\][^\n]*\n(.*)$", user, re.M)
        findings = [{"excerpt": int(n), "quote": text, "note": "hiányzik"}
                    for n, text in excerpts if "HIÁNYZIK" in text]
        if self.invent:
            findings.append({"excerpt": 1, "quote": "nincs ilyen mondat", "note": "kitalált"})
        answers = [{"file": int(n), "answer": "átnézve: %s" % path.rsplit("/", 1)[-1]}
                   for n, path in files]
        return json.dumps({"files": answers, "findings": findings}), 0, 0


def corpus_of(count, size=None, missing_every=3):
    files = {}
    for i in range(1, count + 1):
        text = "Szerződés %02d. Tétel T-%02d: azonosító %s" % (
            i, i, "HIÁNYZIK" if i % missing_every == 0 else "SN-%04d" % i)
        if size:
            text = text + " " + "x" * (size - len(text) - 1)
        files["/d/uc/f%02d.txt" % i] = text
    return files


def fetcher(files):
    def fetch(path):
        text = files.get(path)
        if text is None:
            return []
        return [{"text": text, "source_path": path, "chunk_id": path + "#1",
                 "corpus_id": "c"}]
    return fetch


class ReviewTest(unittest.TestCase):
    def run_review(self, files, paths=None, model=None, **settings):
        model = model or Model()
        stages = []
        contexts, note, info = fr.review(
            list(paths or files), "Melyik tételből hiányzik az azonosító?", fr.MISSING,
            "Hungarian", fetcher(files), chat=model,
            settings_=dict(fr.DEFAULTS, **settings), basis=fr.BASIS_SCOPE,
            progress=lambda phase, done, total: stages.append((phase, done, total)))
        return contexts, note, info, stages, model

    def test_every_file_is_read_and_cited_on_its_own(self):
        files = corpus_of(12)
        contexts, note, info, stages, model = self.run_review(files)
        self.assertEqual([c["source_path"] for c in contexts], list(files))
        self.assertEqual((info["reviewed"], info["relevant"], info["partial"]), (12, 4, False))
        # Small files share a model call; every file still gets its own context.
        self.assertLess(len(model.calls), 12)
        missing = [c for c in contexts if "HIÁNYZIK" in c["text"]]
        self.assertEqual([c["source_path"] for c in missing],
                         ["/d/uc/f03.txt", "/d/uc/f06.txt", "/d/uc/f09.txt", "/d/uc/f12.txt"])
        for c in missing:
            quote = re.search(r'"(.+)"', c["text"]).group(1)
            self.assertIn(quote, files[c["source_path"]])
            self.assertEqual(c["chunk_id"], c["source_path"] + "#1")
        self.assertIn("A fájl válasza: átnézve: f01.txt", contexts[0]["text"])
        self.assertEqual(note["origin"], "search-note")
        self.assertIn("12 fájlból 12 fájlt olvastam el teljesen", note["text"])
        self.assertIn("ebből 4 fájlban", note["text"])
        self.assertEqual(stages[0], ("review", 0, 12))
        self.assertIn(("review", 12, 12), stages)

    def test_a_quote_no_excerpt_holds_is_dropped(self):
        contexts, _, _, _, _ = self.run_review(corpus_of(3), model=Model(invent=True))
        self.assertFalse(any("nincs ilyen mondat" in c["text"] for c in contexts))

    def test_the_call_limit_stops_the_review_and_says_which_files_are_unread(self):
        files = corpus_of(6, size=deep.BATCH_CHARS - 100)
        contexts, note, info, _, model = self.run_review(files, max_calls=2)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual([c["source_path"] for c in contexts], list(files)[:2])
        self.assertEqual((info["reviewed"], info["not_read"], info["partial"]), (2, 4, True))
        self.assertIn("6 fájlból 2 fájlt olvastam el", note["text"])
        self.assertIn("4 fájlt nem olvastam el: f03.txt, f04.txt, f05.txt, f06.txt", note["text"])
        self.assertIn("futtassa feladatként", note["text"])

    def test_a_file_too_large_for_the_limit_is_left_and_the_smaller_ones_read(self):
        files = corpus_of(3)
        files["/d/uc/f02.txt"] = files["/d/uc/f02.txt"] + " " + "x" * (deep.BATCH_CHARS * 5)
        contexts, note, info, _, _ = self.run_review(files, max_calls=2)
        self.assertEqual([c["source_path"] for c in contexts], ["/d/uc/f01.txt", "/d/uc/f03.txt"])
        self.assertEqual(info["limit"], "size")
        self.assertIn("(méret): 1 fájlt nem olvastam el: f02.txt", note["text"])

    def test_a_file_without_text_or_a_failed_call_is_not_counted_as_read(self):
        files = corpus_of(2)
        contexts, note, info, _, _ = self.run_review(files, paths=list(files) + ["/d/uc/x.png"])
        self.assertEqual((info["reviewed"], info["unreadable"]), (2, 1))
        self.assertIn("3 fájlból 2 fájlt", note["text"])
        self.assertIn("1 fájlnak nincs olvasható szövege", note["text"])
        contexts, note, info, _, _ = self.run_review(files, model=Model(fail=True))
        self.assertEqual((contexts, info["reviewed"], info["not_read"]), ([], 0, 2))
        self.assertIn("2 fájlból 0 fájlt", note["text"])

    def test_the_note_speaks_the_question_language(self):
        files = corpus_of(2)
        _, note, _ = fr.review(list(files), "Which file is missing the ID?", fr.MISSING,
                               "English", fetcher(files), chat=Model())
        self.assertIn("Full review: of the 2 files in the search scope I read 2 in full",
                      note["text"])

    def test_the_file_answers_are_asked_in_the_answer_language(self):
        # test 6 (V3): English per-file answers carried English words into the chat answer
        systems, model = [], Model()

        def chat(system, user, **kwargs):
            systems.append(system)
            return model(system, user, **kwargs)
        for lang, expected in (("Hungarian", "Write every answer and note in Hungarian;"),
                               (None, "in the language of the QUESTION;")):
            systems.clear()
            fr.review(list(corpus_of(2)), "Melyikből hiányzik?", fr.MISSING, lang,
                      fetcher(corpus_of(2)), chat=chat)
            self.assertTrue(systems)
            self.assertTrue(all(expected in system for system in systems), systems[0])
            self.assertIn(fr._HINTS[fr.MISSING], systems[0])

    def test_a_day_count_of_the_model_s_own_does_not_reach_the_answer_step(self):
        # V1: the file's answer computed a day count from a date of its own file.
        files = {"/d/uc03/minositesek.csv": "TAN-FM-19044,Fürjes Kft.,2023-10-19,2026-10-31"}

        class Days(Model):
            def __call__(self, system, user, **kwargs):
                self.calls.append((user, None))
                return json.dumps({
                    "files": [{"file": 1, "answer": "1090 nappal az audit előtt járt le "
                                                    "(2023-10-19 – 2026-10-31)"}],
                    "findings": [{"excerpt": 1, "quote": files["/d/uc03/minositesek.csv"],
                                  "note": "lejárt 1090 nappal előtte"}]}), 0, 0

        contexts, _, info = fr.review(list(files), "Hány beszállító minősítése járt le?",
                                      fr.COUNT, "Hungarian", fetcher(files), chat=Days())
        text = contexts[0]["text"]
        self.assertNotIn("1090", text)
        self.assertIn("A fájl válasza: [ellenőrizetlen] nappal az audit előtt", text)
        self.assertIn("lejárt [ellenőrizetlen] nappal előtte", text)
        self.assertEqual(info["unchecked_days"], 2)
        # Only the verbatim quote is evidence for the number check of the answer.
        self.assertEqual(contexts[0]["evidence"], files["/d/uc03/minositesek.csv"])

    def test_settings_fall_back_to_safe_values(self):
        self.assertEqual(fr.settings({}), fr.DEFAULTS)
        cfg = fr.settings({"ADAPTER_FULL_REVIEW": "off", "ADAPTER_FULL_REVIEW_MAX_FILES": "x",
                           "ADAPTER_FULL_REVIEW_MAX_CALLS": "0",
                           "ADAPTER_FULL_REVIEW_MAX_SECONDS": "99999"})
        self.assertEqual((cfg["enabled"], cfg["max_files"], cfg["max_calls"], cfg["max_seconds"]),
                         (False, 60, 1, 3600))
        self.assertTrue(fr.settings({"ADAPTER_FULL_REVIEW": "bogus"})["enabled"])


UC = ROOM + "/uc01"
CONTRACTS = {
    UC + "/szerzodes_a.txt": "A szerződés. Kötbér: 5%.",
    UC + "/szerzodes_b.txt": "B szerződés. Kötbér: HIÁNYZIK.",
    UC + "/szerzodes_c.docx": "C szerződés. Kötbér: 2%.",
    UC + "/szerzodes_d.txt": "D szerződés. Kötbér: HIÁNYZIK.",
}
SCAN = UC + "/alairas.png"
OUTPUT = ROOM + "/agent_outputs/korabbi_valasz.txt"
MISSING_Q = "Melyik szerződésből hiányzik a kötbér?"
PLAIN_Q = "Ki írta alá a B szerződést?"
# Test 6, V1: the tester's UC03 files, as far as the report shows them.
UC03 = ROOM + "/uc03"
AUDIT_FILES = {
    UC03 + "/UC03__beszallitoi_minositesek.csv":
        "Tanúsítvány azonosító,Beszállító,Utolsó audit,Minősítés érvényes\n"
        "TAN-FM-19044,Fürjes Műanyagtechnika Kft.,2023-10-19,2026-10-31\n"
        "TAN-FM-18213,CellPower GmbH,2024-02-20,2027-03-31",
    UC03 + "/UC03__audit_ellenorzolista.csv":
        "Audit napja: 2026-12-08\nKövetelmény,Téma\nA-04,Beszállítói minősítés",
}
V1_Q = "Hány nappal az audit napja előtt járt le a Fürjes Műanyagtechnika minősítése?"
# X34: a system export and an event log whose rows write none of the question's words.
LAB = ROOM + "/labor"
LAB_EXPORT = LAB + "/LB07__LIMS_export.csv"
LAB_LOG = LAB + "/LB07__mintakezelesi_esemenyek.csv"
LAB_REPORT = LAB + "/LB07__elteresi_bejelentes.md"
LAB_FILES = {
    LAB_EXPORT: "Columns: minta_id | beerkezes | statusz\n"
                "minta_id: M-1; beerkezes: 2026-11-12 07:05; statusz: kész\n"
                "minta_id: M-2; beerkezes: 2026-11-12 07:18; statusz: kész\n"
                "minta_id: M-3; beerkezes: 2026-11-12 07:31; statusz: kész",
    LAB_LOG: "Columns: idopont | minta_id | esemeny\n"
             "idopont: 2026-11-12 07:05; minta_id: M-1; esemeny: beérkezés\n"
             "idopont: 2026-11-12 07:40; minta_id: M-1; esemeny: centrifugálás\n"
             "idopont: 2026-11-12 08:20; minta_id: M-2; esemeny: beérkezés\n"
             "idopont: 2026-11-12 08:40; minta_id: M-2; esemeny: centrifugálás",
    LAB_REPORT: "Eltérési bejelentés: a mintakezelés hiányos volt a műszak alatt.",
}
LAB_Q = "Melyik mintához hiányzik a mintakezelési eseménynapló bejegyzés a LIMS-hez képest?"
LAB_CONFLICT_Q = "Melyik mintánál ellentmond a mintakezelési eseménynapló a LIMS-exportnak?"


class ServiceReviewTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.hits = [UC + "/szerzodes_b.txt"]
        self.model = Model()
        self.seen = {}
        self.texts = dict(CONTRACTS)
        self.reply = "A B és a D szerződésből hiányzik [#2] [#4]."
        for path in list(CONTRACTS) + [SCAN, OUTPUT]:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/rag/document_context":
            text = self.texts.get(body["source_path"]) or (
                "korábbi válasz HIÁNYZIK" if body["source_path"] == OUTPUT else None)
            contexts = [] if text is None else [{
                "text": text, "source_path": body["source_path"],
                "chunk_id": body["source_path"] + "#1", "page_number": 1}]
            return {"contexts": contexts, "document": {"source_path": body["source_path"],
                                                       "chunks_total": len(contexts),
                                                       "chunks_used": len(contexts),
                                                       "truncated": False}}
        if path == "/rag/search_context":
            return {"contexts": [{"text": self.texts[p], "source_path": p, "chunk_id": p + "#1",
                                  "score": 0.7} for p in self.hits],
                    "debug": {"retrieval": "hybrid"}}
        return {"ok": True}

    def generate(self, question, contexts, **kwargs):
        self.seen.update(kwargs, contexts=contexts)
        return self.reply, "fake"

    def patches(self, office=True, **review):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "generate", self.generate),
                   patch.object(llm, "_chat", self.model),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(self.service, "FULL_REVIEW", dict(fr.DEFAULTS, **review))]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        return patches

    def ask(self, query=MISSING_Q, files=None, office=True, history=(), **review):
        stages = []
        patches = self.patches(office, **review)
        for patcher in patches:
            patcher.start()
        access = self.service.ACL.access_for("anna", None, None)
        try:
            result = self.service._answer(
                "anna", ROOM + "/", query, 5, "Hungarian", files=list(files or []),
                history_snapshot=list(history), access=access,
                stage_callback=lambda phase, done, total: stages.append((phase, done, total)))
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        return result, stages

    def read(self):
        return [body["source_path"] for path, body in self.calls
                if path == "/rag/document_context"]

    def searches(self):
        return [body for path, body in self.calls if path == "/rag/search_context"]

    def test_a_missing_question_reads_every_file_of_the_scope(self):
        result, stages = self.ask()
        # Every file of the scope, our own earlier output left out, the image unfetched.
        self.assertEqual(sorted(self.read()), sorted(CONTRACTS))
        self.assertEqual(self.searches(), [])
        self.assertTrue(all(cls == "task" for _, cls in self.model.calls))
        self.assertEqual(self.seen["task"], "review")
        contexts = self.seen["contexts"]
        self.assertEqual(sorted(c["source_path"] for c in contexts[:-1]), sorted(CONTRACTS))
        self.assertEqual(contexts[-1]["origin"], "search-note")
        review = result["full_review"]
        self.assertEqual((review["basis"], review["files"], review["reviewed"],
                          review["relevant"], review["unreadable"], review["offer"]),
                         ("scope", 5, 4, 2, 1, False))
        self.assertEqual(result["retrieval_debug"]["retrieval"], "full-review")
        self.assertIn("> Teljes átnézés: a keresési hatókörbe tartozó 5 fájlból 4 fájlt "
                      "olvastam el teljesen; ebből 2 fájlban", result["answer"])
        self.assertIn("alairas.png", result["answer"])
        self.assertNotIn("Számolási megjegyzés", result["answer"])
        self.assertEqual(stages[0], ("queued", 0, 0))
        self.assertIn(("review", 4, 5), stages)
        # Citations stay per file, with the verbatim quote of the missing clause.
        cited = {c["path"]: c for c in result["citations"]}
        self.assertIn('"B szerződés. Kötbér: HIÁNYZIK."',
                      [c for c in contexts if c["source_path"] == UC + "/szerzodes_b.txt"][0]
                      ["text"])
        self.assertEqual(cited[UC + "/szerzodes_b.txt"]["chunk_id"], UC + "/szerzodes_b.txt#1")

    def test_named_files_are_the_review(self):
        named = [UC + "/szerzodes_a.txt", UC + "/szerzodes_b.txt"]
        result, _ = self.ask(files=named)
        self.assertEqual(self.read(), named)
        self.assertEqual((result["full_review"]["basis"], result["full_review"]["reviewed"]),
                         ("named", 2))
        self.assertIn("megnevezett vagy kijelölt 2 fájlból 2 fájlt", result["answer"])

    def test_a_named_file_outside_the_scope_is_never_read(self):
        outside = OTHER + "/szerzodes_x.txt"
        self.mirror.upsert(outside, file=True, mtime=1, size=1)
        result, _ = self.ask(files=[outside, UC + "/szerzodes_a.txt"])
        self.assertEqual(self.read(), [UC + "/szerzodes_a.txt"])
        self.assertEqual(result["full_review"]["files"], 1)

    def test_over_the_file_limit_the_best_hits_are_read_and_a_task_offered(self):
        self.hits = [UC + "/szerzodes_d.txt", UC + "/szerzodes_b.txt", UC + "/szerzodes_d.txt"]
        result, _ = self.ask(max_files=3, anchor_files=2)
        self.assertEqual(self.read(), [UC + "/szerzodes_d.txt", UC + "/szerzodes_b.txt"])
        review = result["full_review"]
        self.assertEqual((review["basis"], review["pool"], review["reviewed"], review["offer"],
                          review["partial"]), ("anchored", 5, 2, True, True))
        self.assertIn("Részleges átnézés: a keresési hatókörbe tartozó 5 fájl több, mint "
                      "amennyit a chat teljesen átnéz (legfeljebb 3)", result["answer"])

    def test_the_offer_reaches_the_chat_reply(self):
        self.hits = [UC + "/szerzodes_b.txt"]
        jobs_dir = tempfile.TemporaryDirectory()
        self.addCleanup(jobs_dir.cleanup)
        access = self.service.ACL.access_for("anna", None, None)
        req_scope = self.service.scope.resolve(ROOM + "/")
        patches = self.patches(max_files=3, anchor_files=1) + [
            patch.object(self.service, "JOBS", jobstore.JobStore(jobs_dir.name)),
            patch.object(self.service, "SUGGEST_MODEL",
                         lambda system, user: json.dumps({"kind": "question"}))]
        for patcher in patches:
            patcher.start()
        try:
            results = []
            for suggest in (True, False):
                job_id = uuid.uuid4().hex
                request = {"query": MISSING_Q, "scope_drives": list(req_scope.drive_roots),
                           "access": access.to_dict(), "profile": "grounded", "history": []}
                if suggest:
                    request.update(suggest=True, office_mode="chat")
                self.service.JOBS.create(job_id, "anna", ROOM + "/", request)
                self.service._job_worker(job_id, "anna", ROOM + "/", MISSING_Q, 5, "Hungarian",
                                         history_snapshot=[])
                results.append(self.service.JOBS.get("anna", ROOM + "/", job_id)["result"])
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        offered, declined = results
        self.assertEqual((offered["office_offer"]["kind"], offered["office_offer"]["by"]),
                         ("uncertain", "full_review"))
        self.assertEqual(offered["office_offer"]["text"],
                         "Futtassam feladatként, a teljes fájlokon?")
        # The user turned the offer down (suggest: false): the answer alone.
        self.assertNotIn("office_offer", declined)
        self.assertTrue(declined["full_review"]["offer"])

    def test_a_follow_up_is_reviewed_as_its_standalone_question(self):
        history = [{"role": "user", "content": "Mi van a kötbérről a szerződésekben?"},
                   {"role": "assistant", "content": "Több szerződés is említi."}]
        with patch.object(llm, "condense", return_value=(MISSING_Q, False)):
            result, _ = self.ask("És melyikből hiányzik?", history=history)
        self.assertEqual(result["full_review"]["reviewed"], 4)
        self.assertTrue(all(user.startswith("QUESTION: %s\n" % MISSING_Q)
                            for user, _ in self.model.calls))

    def test_a_plain_question_keeps_the_top_k_search(self):
        result, stages = self.ask(PLAIN_Q)
        self.assertEqual(self.read(), [])
        # R-K9: the Office chat's wider search, then the top k of the files it picks.
        self.assertEqual([body["top_k"] for body in self.searches()][-1], 5)
        self.assertEqual(result["retrieval_debug"]["retrieval"], "office-focus")
        self.assertEqual(self.model.calls, [])
        self.assertIsNone(self.seen.get("task"))
        self.assertNotIn("full_review", result)
        self.assertEqual(stages, [])

    def audit_files(self):
        self.texts.update(AUDIT_FILES)
        self.hits = list(AUDIT_FILES)
        for path in AUDIT_FILES:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def lab_files(self):
        self.texts.update(LAB_FILES)
        for path in LAB_FILES:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def test_x34_an_anchored_review_reads_the_registers_and_compares_them(self):
        # The search ranks the report and a contract; the export and the log only
        # their names and the question share.
        self.lab_files()
        self.hits = [LAB_REPORT, UC + "/szerzodes_b.txt"]
        self.reply = "Az M-3 hiányzik a naplóból, az M-2 beérkezése eltér [#1]."
        result, _ = self.ask(LAB_Q, max_files=3, anchor_files=3)
        self.assertEqual(result["full_review"]["basis"], "anchored")
        self.assertEqual(sorted(self.read()), sorted([LAB_REPORT, LAB_EXPORT, LAB_LOG]))
        first = self.seen["contexts"][0]
        self.assertEqual((first["origin"], first["source_path"]),
                         ("register-compare", LAB_EXPORT))
        self.assertIn("but not in LB07__mintakezelesi_esemenyek.csv at all: M-3", first["text"])
        self.assertIn('- M-2: LB07__LIMS_export.csv writes "beerkezes" = 2026-11-12 07:18; '
                      "LB07__mintakezelesi_esemenyek.csv writes beérkezés at 2026-11-12 08:20",
                      first["text"])
        pair = result["retrieval_debug"]["register_compare"]["pairs"][0]
        self.assertEqual((pair["only"][LAB_EXPORT], pair["conflicts"]), (["M-3"], ["M-2"]))
        self.assertEqual(self.seen["contexts"][-1]["origin"], "search-note")

    def test_x34_the_office_focus_compares_the_registers_of_its_unit(self):
        self.lab_files()
        self.hits = [LAB_EXPORT]
        self.reply = "Az M-2 beérkezése eltér [#1]."
        result, _ = self.ask(LAB_CONFLICT_Q)
        self.assertEqual(result["retrieval_debug"]["retrieval"], "office-focus")
        self.assertNotIn("full_review", result)
        self.assertEqual(sorted(self.read()), [LAB_EXPORT, LAB_LOG])
        self.assertEqual(self.seen["contexts"][0]["origin"], "register-compare")
        self.assertEqual(result["retrieval_debug"]["register_compare"]["pairs"][0]["conflicts"],
                         ["M-2"])

    def test_x34_a_question_without_a_comparison_reads_no_register(self):
        self.lab_files()
        self.hits = [LAB_EXPORT]
        result, _ = self.ask("Mikor érkezett be az M-2 minta a LIMS szerint?")
        # 42/2: only the small export the search found is read, whole, for its rows
        self.assertEqual(self.read(), [LAB_EXPORT])
        self.assertEqual(result["retrieval_debug"]["whole_tables"], [LAB_EXPORT])
        self.assertNotIn("register_compare", result["retrieval_debug"])

    def test_v1_a_days_between_question_is_a_search_not_a_full_review(self):
        # Test 6, V1: "Hány nappal…" read like "how many items" and went to the full
        # review, where each file was answered on its own and the day count computed there.
        self.audit_files()
        self.reply = ("A minősítés 2026-10-31-én járt le [#1], az audit napja 2026-12-08 "
                      "[#2]: 38 nappal előtte.")
        result, stages = self.ask(V1_Q)
        self.assertEqual(self.read(), [])
        self.assertEqual(self.model.calls, [])
        self.assertNotIn("full_review", result)
        self.assertEqual(result["retrieval_debug"]["retrieval"], "office-focus")
        # The subtraction of the answer's own dates is checked, not suppressed as made up.
        self.assertTrue(result["answer"].startswith(self.reply))
        self.assertNotIn("Számolási megjegyzés", result["answer"])
        self.assertIn("timings", result)
        self.assertEqual(stages, [])

    def test_v1_a_day_count_no_date_pair_gives_is_suppressed(self):
        self.audit_files()
        # 40/2: the withheld answer says why and suggests a task, no source row
        for reply in ("A minősítés 1090 nappal az audit napja előtt járt le [#1].",
                      "Utolsó audit 2023-10-19 [#1], lejárat 2026-10-31 [#1]: 1090 nap."):
            with self.subTest(reply=reply):
                self.reply = reply
                result, _ = self.ask(V1_Q)
                self.assertIn("Futtassa a kérdést feladatként", result["answer"])
                self.assertNotIn("TAN-FM-19044", result["answer"])
                self.assertNotIn("1090", result["answer"])

    def test_v1_a_review_s_own_day_count_does_not_ground_the_answer(self):
        # A count question still reads every file; the file answer's day count is the
        # model's, so the final answer cannot pass it on.
        self.audit_files()

        class Days(Model):
            def __call__(self, system, user, **kwargs):
                if not user.startswith("QUESTION:"):
                    return "", 0, 0
                self.calls.append((user, gpu_gate.current_class()))
                files = re.findall(r"^FILE (\d+): (.+)$", user, re.M)
                return json.dumps({"files": [
                    {"file": int(n), "answer": "Fürjes: 1090 nappal az audit előtt járt le"}
                    for n, _ in files], "findings": []}), 0, 0

        self.model = Days()
        self.reply = "1 beszállító: a Fürjes minősítése 1090 nappal az audit előtt járt le [#1]."
        result, _ = self.ask("Hány beszállító minősítése járt le az audit napja előtt?",
                             files=list(AUDIT_FILES))
        self.assertEqual(result["full_review"]["kind"], fr.COUNT)
        self.assertTrue(all("1090" not in c["text"] for c in self.seen["contexts"]))
        self.assertIn("Futtassa a kérdést feladatként", result["answer"])
        self.assertNotIn("1090", result["answer"])

    def test_the_matrix_ai_and_a_switched_off_review_keep_the_top_k_search(self):
        for office, review in ((False, {}), (True, {"enabled": False})):
            with self.subTest(office=office, review=review):
                self.calls.clear()
                result, _ = self.ask(office=office, **review)
                self.assertEqual(self.read(), [])
                tops = [body["top_k"] for body in self.searches()]
                if office:
                    self.assertEqual(tops[-1], 5)
                else:
                    self.assertEqual(tops, [5])
                self.assertNotIn("full_review", result)
        self.assertEqual(self.model.calls, [])

    def test_adapter_chat_top_k_replaces_the_office_chats_top_k_only(self):
        with patch.object(self.service, "OFFICE_CHAT_TOP_K", 10):
            self.ask(PLAIN_Q)
            self.assertEqual([body["top_k"] for body in self.searches()][-1], 10)
            self.calls.clear()
            self.ask(PLAIN_Q, office=False)
            self.assertEqual([body["top_k"] for body in self.searches()], [5])

    def test_adapter_chat_top_k_values(self):
        for value, k in (("10", 10), (" 15 ", 15), ("50", 20), (None, None), ("", None),
                         ("0", None), ("-3", None), ("ten", None), ("7.5", None)):
            with self.subTest(value=value):
                self.assertEqual(self.service._chat_top_k(value), k)

    def test_ae15_a_question_naming_several_folders_counts_the_proposal_s_folder(self):
        # "Árajánlatok ... 2021" names every Árajánlatok folder and the 2021 one;
        # the chat counted all of them (824) while the proposal card took the one
        # folder the request fits (292).
        quotes = ROOM + "/ADM 2021/Árak/Árajánlatok"
        other = [ROOM + "/ADM 2022/Árak/Árajánlatok/ajanlat_2022_%d.pdf" % i for i in range(3)] \
            + [ROOM + "/Projektek/2021/jegyzet_%d.txt" % i for i in range(4)]
        mine = [quotes + "/arajanlat_2021_%02d.pdf" % i for i in range(5)]
        for path in mine + other:
            self.mirror.upsert(path, file=True, mtime=1, size=1)
        self.texts = {}
        self.hits = []
        query = "Mennyi az Árajánlatok mappában lévő 2021-es árajánlatok bruttó összege, " \
                "és hány darab van?"
        patches = self.patches()
        for patcher in patches:
            patcher.start()
        try:
            access = self.service.ACL.access_for("anna", None, None)
            req_scope = self.service.scope.resolve(ROOM + "/")
            plan = self.service._review_plan(query, req_scope, access, [])
            _, record = self.service._suggest("anna", ROOM + "/", query, req_scope, access,
                                              force=True)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.assertEqual(plan["basis"], "folder")
        self.assertEqual(sorted(plan["files"]), sorted(record["files"]))
        self.assertEqual(sorted(plan["files"]), mine)


if __name__ == "__main__":
    unittest.main()
