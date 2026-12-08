"""Q10/T06: an Office chat follow-up that reshapes the previous answer ("tedd
táblázatba", "Word-fájlként") is answered from that answer's passages, on the
grounded path, with the number check; no "general knowledge" note, no audit block
the model wrote itself, in the answer or in the saved document."""
import io
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import chat_followup as cf
import chat_policy
import llm
import office_task
import session
from store_http_test import ROOM, StandaloneHttpCase

CSV = ROOM + "/03_Minoseg/UC03__beszallitoi_minositesek.csv"
SOP = ROOM + "/03_Minoseg/UC03__SOP_lista.csv"
OLD = ROOM + "/03_Minoseg/ai-answer-2026-12-04.docx"
CHUNKS = {
    CSV + "#1": (CSV, "tanusitvany,beszallito,ervenyes_ig\n"
                      "TAN-FM-19044,Gumitech Kft.,2027-01-12\n"
                      "TAN-FM-18213,CellPower GmbH,2025-11-20,2026-11-20"),
    CSV + "#2": (CSV, "TAN-FM-20011,DisplayPro s.r.o.,2027-03-31"),
    SOP + "#1": (SOP, "SOP-014,v3,2024-10-15,2026-10-15"),
    OLD + "#1": (OLD, "A TAN-FM-19044 2027-02-12-én jár le.\n\n---\n"
                      "**Adatkontroll & Audit Info:**\n* Audit ID: 0ldaudit01"),
}
FIRST = "Az UC03__beszallitoi_minositesek.csv alapján mikor jár le a TAN-FM-19044?"


def history(*exchanges):
    turns = []
    for question, answer, sources in exchanges:
        turns.append({"role": "user", "content": question})
        turns.append({"role": "assistant", "content": answer, "sources": sources})
    return turns


def source(chunk, corpus="cases"):
    return {"chunk_id": chunk, "corpus_id": corpus, "source_path": CHUNKS[chunk][0]}


class ReshapeTest(unittest.TestCase):
    def test_a_change_of_form_is_recognised_in_four_languages(self):
        for message in ("Tedd táblázatba", "tedd táblázatba!", "Kérem Word-fájlként",
                        "Word fájlként is", "PDF-ként kérem", "Rövidítsd le", "Pontokba szedve",
                        "Put it in a table", "as a Word file please", "Make it shorter",
                        "Als Tabelle bitte", "Bitte kürzer", "Som tabel", "Gør det kortere"):
            with self.subTest(message=message):
                self.assertTrue(cf.reshapes(message))

    def test_a_new_question_is_not_a_change_of_form(self):
        for message in ("Melyik táblázatban van a TAN-FM-19044?", "Mikor jár le a TAN-FM-20011?",
                        "Tedd táblázatba az UC03__SOP_lista.csv sorait",
                        "Foglald össze, amit mondtál",
                        "Készíts táblázatot a 2025-ös auditok összes eltéréséről, beszállítónként, "
                        "a felelősökkel és a határidőkkel együtt", ""):
            with self.subTest(message=message):
                self.assertFalse(cf.reshapes(message))

    def test_the_sources_of_the_previous_answer_and_its_question(self):
        turns = history((FIRST, "2027-01-12 [#1].", [source(CSV + "#1"), source(CSV + "#2")]))
        found = cf.reshape("Tedd táblázatba", turns, ["cases"], lambda path: True)
        self.assertEqual(found, {"ids": [CSV + "#1", CSV + "#2"], "paths": [CSV],
                                 "question": FIRST})
        # A reshape of a reshape: the sources of the answer that had them, the first question.
        turns += history(("Tedd táblázatba", "| TAN-FM-19044 | 2027-01-12 |", []))
        found = cf.reshape("Word-fájlként", turns, ["cases"], lambda path: True)
        self.assertEqual((found["ids"], found["question"]), ([CSV + "#1", CSV + "#2"], FIRST))

    def test_no_sources_no_reshape(self):
        # The previous answer cited nothing: an older answer's sources are not taken.
        turns = history((FIRST, "2027-01-12 [#1].", [source(CSV + "#1")]),
                        ("Miért kék az ég?", "Rayleigh-szórás.", []))
        self.assertIsNone(cf.reshape("Tedd táblázatba", turns, ["cases"], lambda path: True))
        self.assertIsNone(cf.reshape("Mikor jár le?", turns[:2], ["cases"], lambda path: True))
        task = [{"role": "user", "content": FIRST, "task": "j1"},
                {"role": "assistant", "content": "[Task result]", "task": "j1"}]
        self.assertIsNone(cf.reshape("Tedd táblázatba", turns[:2] + task, ["cases"],
                                     lambda path: True))

    def test_a_source_outside_the_scope_or_hidden_now_is_left_out(self):
        turns = history((FIRST, "x [#1] [#2]", [source(CSV + "#1"), source(SOP + "#1", "other")]))
        found = cf.reshape("Tedd táblázatba", turns, ["cases"], lambda path: True)
        self.assertEqual(found["ids"], [CSV + "#1"])
        self.assertIsNone(cf.reshape("Tedd táblázatba", turns, ["cases"],
                                     lambda path: path != CSV))

    def test_the_cited_passages_come_first(self):
        contexts = [{"chunk_id": "b"}, {"chunk_id": "x"}, {"chunk_id": "a"}]
        self.assertEqual([c["chunk_id"] for c in cf.evidence_first(contexts, ["a", "b"])],
                         ["a", "b", "x"])


class FollowUpHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls, self.chats, self.condensed = [], [], []
        self.replies = []
        sessions = tempfile.TemporaryDirectory()
        self.addCleanup(sessions.cleanup)
        for path in (CSV, SOP, OLD):
            self.mirror.upsert(path, file=True, mtime=1, size=1)
        for target, name, value in (
                (self.service, "rag_post_json", self.post),
                (self.service, "SESSIONS", session.SessionManager(spill_dir=sessions.name)),
                (self.service, "APP_MODE", self.service.APP_WORKSPACE),
                (self.service, "OFFICE_TASK", office_task.settings({"ADAPTER_OFFICE_AGENT": "on"})),
                (llm, "GENERATE", "on"), (llm, "TITLES", False),
                (llm, "_chat", self.chat), (llm, "condense", self.condense)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        policy = patch.dict(os.environ, {"ADAPTER_CHAT_POLICY": "locked_hybrid"})
        policy.start()
        self.addCleanup(policy.stop)
        self.scope = self.service.scope.resolve(ROOM + "/")
        self.corpus = self.scope.corpus_ids[0]

    def post(self, path, body):
        self.calls.append((path, body))
        if path != "/rag/search_context":
            return {"documents": []} if path == "/rag/table_headers" else {"ok": True}
        allowed = set(body.get("source_paths") or [])
        scope = set(body.get("corpus_ids") or [])
        evidence = [c for c in body.get("evidence_chunk_ids") or [] if self.corpus in scope]
        ranked = evidence + [c for c in (OLD + "#1", CSV + "#2", SOP + "#1", CSV + "#1")
                             if c not in evidence and (not allowed or CHUNKS[c][0] in allowed)]
        return {"contexts": [{"text": CHUNKS[c][1], "source_path": CHUNKS[c][0], "chunk_id": c,
                              "corpus_id": self.corpus, "score": 0.7}
                             for c in ranked[:body["top_k"]]]}

    def chat(self, system, user, history=None, **kwargs):
        self.chats.append({"system": system, "user": user, "history": list(history or [])})
        return self.replies.pop(0), 0, 0

    def condense(self, question, history, lang=None):
        # The tester's turn: the rewriter took the change of form for a turn about
        # the conversation itself.
        self.condensed.append(question)
        return question, True

    def ask(self, query, reply):
        self.replies.append(reply)
        self.calls.clear()
        status, body = self.call("POST", "/api/v1/ui/query",
                                 {"query": query, "lang": "Hungarian", "profile": "hybrid"})
        self.assertEqual(status, 200, body)
        return body

    def searches(self):
        return [body for path, body in self.calls if path == "/rag/search_context"]

    def test_the_follow_ups_keep_the_sources_the_data_and_the_document_clean(self):
        first = self.ask(FIRST, "A TAN-FM-19044 tanúsítvány 2027-01-12-én jár le [#1].")
        self.assertEqual(first["office_source_bound"], "pointed")
        cited = first["citations"][0]["chunk_id"]

        table = self.ask("Tedd táblázatba", "| Tanúsítvány | Lejárat |\n| --- | --- |\n"
                                            "| TAN-FM-19044 | 2027-01-12 [#1] |")
        self.assertEqual(self.condensed, [])
        search = self.searches()[-1]
        self.assertEqual((search["source_paths"], search["evidence_chunk_ids"]), ([CSV], [cited]))
        self.assertEqual(search["question"], FIRST)
        prompt = self.chats[-1]
        self.assertIn("[#1] " + CSV + "\n" + CHUNKS[cited][1], prompt["user"])
        self.assertNotIn(OLD, prompt["user"])
        self.assertNotIn("Answer general questions directly", prompt["system"])
        self.assertEqual([t["role"] for t in prompt["history"]], ["user", "assistant"])
        self.assertEqual(table["office_source_bound"], cf.REASON_FOLLOW_UP)
        self.assertEqual(table["follow_up_sources"], 1)
        self.assertNotIn("Általános tudásból", table["answer"])
        self.assertNotIn("office_general", table)
        self.assertIsNotNone(table["confidence"])
        self.assertIn("TAN-FM-19044 | 2027-01-12", table["answer"])

        # A date the sources do not hold, written silently into the "Word" version.
        changed = self.ask("Word-fájlként", "| TAN-FM-19044 | 2027-02-12 [#1] |")
        self.assertNotIn("2027-02-12", changed["answer"])
        self.assertIn("suppressed", changed["backend"])

        # The model copies an old saved answer's audit block: it goes; the box's own
        # footer stays on the screen and out of the saved document.
        word = self.ask("Word-fájlként", "# Tanúsítványok\n\n| TAN-FM-19044 | 2027-01-12 [#1] |"
                                         "\n\n---\n**Adatkontroll & Audit Info:**\n"
                                         "* Audit ID: 0ldaudit01")
        self.assertEqual(word["answer"].count("Adatkontroll"), 1)
        self.assertNotIn("0ldaudit01", word["answer"])
        stored = self.service.SESSIONS.history(
            "anna", chat_policy.history_scope(self.scope.session_scope, "hybrid"), None)
        self.assertEqual(len(stored), 8)
        self.assertFalse(any("Adatkontroll" in t["content"] for t in stored))
        rendered = []
        render = self.service.docgen.render

        def spy(*args, **kwargs):
            rendered.append(render(*args, **kwargs))
            return rendered[-1]
        with patch.object(self.service.docgen, "render", side_effect=spy):
            status, saved = self.call("POST", "/api/v1/ui/save",
                                      {"name": "tanusitvanyok", "text": word["answer"],
                                       "format": "docx", "kind": "answer"})
        self.assertEqual(status, 200, saved)
        blob, fmt = rendered[0]
        self.assertEqual(fmt, "docx")
        document = zipfile.ZipFile(io.BytesIO(blob)).read("word/document.xml").decode("utf-8")
        self.assertIn("2027-01-12", document)
        for gone in ("Adatkontroll", "Audit ID", "0ldaudit01", "Confidence"):
            self.assertNotIn(gone, document)

    def test_a_turn_about_a_sourced_conversation_is_not_general_knowledge(self):
        self.ask(FIRST, "A TAN-FM-19044 tanúsítvány 2027-01-12-én jár le [#1].")
        summary = self.ask("Foglald össze, amit mondtál", "A TAN-FM-19044 tanúsítvány 2027-01-12-én jár le.")
        self.assertEqual(self.condensed, ["Foglald össze, amit mondtál"])
        self.assertIn("refers to the conversation itself", self.chats[-1]["system"])
        self.assertEqual(summary["office_source_bound"], cf.REASON_CONVERSATION)
        self.assertNotIn("Általános tudásból", summary["answer"])
        # Its figures are checked against the conversation: a day count of its own goes.
        days = self.ask("Foglald össze, amit mondtál", "683 nap van hátra.")
        self.assertNotIn("683", days["answer"])

    def test_a_saved_answer_on_the_drive_is_not_a_source(self):
        result = self.ask("Mikor jár le a TAN-FM-19044 tanúsítvány?", "2027-01-12 [#1].")
        self.assertNotIn(OLD, [c["path"] for c in result["citations"]])
        self.assertNotIn(OLD, self.chats[-1]["user"])


if __name__ == "__main__":
    unittest.main()
