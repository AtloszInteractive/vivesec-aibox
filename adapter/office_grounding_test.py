"""R-K11: the Office chat on the hybrid profile answers questions about the box, its
products, the company and its documents from the documents only. The RAG and the
model call (llm._chat) are fakes: these tests show which path a question takes and
what the box says, not how a real model answers (harness: usecase_eval.py faq)."""
import unittest
from unittest.mock import patch

import llm
import office_grounding as og
import office_task
from store_http_test import ROOM, StandaloneHttpCase


class ReasonTest(unittest.TestCase):
    def test_product_company_and_attribute_questions_are_source_bound(self):
        cases = {
            "Milyen titkosítással dolgozik a vivesecbox?": og.REASON_PRODUCT,
            "Mit tegyek, ha ellopták a boxot?": og.REASON_PRODUCT,
            "Mit tud az Office AI?": og.REASON_PRODUCT,
            "What encryption does the ViVeSecBox use?": og.REASON_PRODUCT,
            "Hány szabadnap jár nálunk?": og.REASON_OWN,
            "Hol vannak az adataim?": og.REASON_OWN,
            "What is our refund policy?": og.REASON_OWN,
            "Wie hoch ist unser Umsatz?": og.REASON_OWN,
            "Hvad er vores returpolitik?": og.REASON_OWN,
            "Mi van, ha elfelejtettem a jelszavam?": og.REASON_TOPIC,
            "Ki fér hozzá a megosztott meghajtóhoz?": og.REASON_TOPIC,
            "Hogyan készül a mentés?": og.REASON_TOPIC,
            "Van kétfaktoros azonosítás?": og.REASON_TOPIC,
            "How do I reset my password?": og.REASON_TOPIC,
            "Welche Verschlüsselung wird verwendet?": og.REASON_TOPIC,
            "Hvordan gendanner jeg min adgangskode?": og.REASON_TOPIC,
        }
        for question, why in cases.items():
            self.assertEqual(og.reason(question), why, question)

    def test_general_questions_and_drafts_stay_general(self):
        for question in ("Miért kék az ég?", "Mi a különbség a TCP és az UDP között?",
                         "Írj egy rövid jelszó-szabályzat tervezetet egy kis irodának!",
                         "Please draft a password policy for a small office.",
                         "Hogyan számoljam ki a kamatos kamatot?", "Mi az a Dropbox?",
                         "Was ist der Unterschied zwischen vor und nach?", ""):
            self.assertIsNone(og.reason(question), question)
        # A product name binds a draft too.
        self.assertEqual(og.reason("Írj egy e-mailt a ViVeSecBox titkosításáról"),
                         og.REASON_PRODUCT)

    def test_names_and_pointed_files(self):
        self.assertIsNone(og.reason("Mikor alakult az Acme Kft.?"))
        self.assertEqual(og.reason("Mikor alakult az Acme Kft.?", ["Acme Kft."]),
                         og.REASON_PRODUCT)
        self.assertEqual(og.reason("Miért kék az ég?", pointed=True), og.REASON_POINTED)
        self.assertEqual(og.own_terms({"ADAPTER_OFFICE_OWN_TERMS": " FL-Konzol , ,X"}),
                         ["fl-konzol"])
        self.assertEqual(og.reason("Mit tud az FL-Konzol?", og.own_terms(
            {"ADAPTER_OFFICE_OWN_TERMS": "FL-Konzol"})), og.REASON_PRODUCT)

    def test_unsourced_exchanges_leave_the_history_of_a_bound_answer(self):
        history = [
            {"role": "user", "content": "Milyen titkosítás?"},
            {"role": "assistant", "content": "Általában TLS és AES-256.", "sources": []},
            {"role": "user", "content": "Mekkora a tárhely?"},
            {"role": "assistant", "content": "4 TB [#1].", "sources": [{"chunk_id": "c1"}]},
            {"role": "assistant", "content": "A feladat eredménye", "task": True},
        ]
        self.assertEqual(og.sourced_history(history), history[2:])

    def test_an_answer_saying_the_documents_lack_it(self):
        for answer in ("A dokumentumok között nincs erről információ, de általában TLS-t "
                       "használnak.",
                       "Erről nem találtam információt a dokumentumokban.",
                       "The documents do not mention the encryption; typically AES-256 is used.",
                       "There is no information about this in the provided documents.",
                       "Die Dokumente enthalten keine Angaben dazu.",
                       "Dokumenterne nævner ikke krypteringen."):
            self.assertTrue(og.admits_missing(answer), answer)
        for answer in ("Az ég a Rayleigh-szórás miatt kék.",
                       "A TCP kapcsolatorientált, az UDP nem.",
                       "Nincs szükség külön szoftverre."):
            self.assertFalse(og.admits_missing(answer), answer)

    def test_the_general_note_in_four_languages(self):
        notes = {lang: og.general_note(lang)
                 for lang in ("Hungarian", "English", "Danish", "German")}
        self.assertIn("Általános tudásból", notes["Hungarian"])
        self.assertIn("general knowledge", notes["English"])
        self.assertIn("generel viden", notes["Danish"])
        self.assertIn("allgemeinem Wissen", notes["German"])
        self.assertEqual(og.general_note(None), notes["English"])


FAQ = ROOM + "/Vivesec/ViVeSec_GYIK_technikai.docx"
POLICY = ROOM + "/IT/szabalyzat.docx"
TEXTS = {
    FAQ: "Milyen titkosítást használ a ViVeSecBox? A fájlokat AES-SIV titkosítja, a "
         "kulcscsere Curve25519.",
    POLICY: "Elfelejtett jelszó esetén a helpdesk e-mailben küld visszaállító linket.",
}


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.chats = []
        self.ranked = [FAQ]
        self.reply = "A ViVeSecBox AES-SIV titkosítást használ [#1]."
        for path in TEXTS:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/rag/search_context":
            allowed = set(body.get("source_paths") or [])
            hits = [p for p in self.ranked if not allowed or p in allowed][:body["top_k"]]
            return {"contexts": [{"text": TEXTS[p], "source_path": p, "chunk_id": p + "#1",
                                  "score": 0.7} for p in hits]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def chat(self, system, user, history=None, **kwargs):
        self.chats.append({"system": system, "user": user, "history": list(history or [])})
        return self.reply, 0, 0

    def ask(self, query, office=True, history=(), profile="hybrid"):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "_chat", self.chat),
                   patch.object(llm, "condense", lambda q, h, lang=None: (q, False))]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        try:
            return self.service._answer(
                "anna", ROOM + "/", query, 5, "Hungarian", history_snapshot=list(history),
                access=self.service.ACL.access_for("anna", None, None), profile=profile)
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def test_a_product_question_without_passages_is_not_filled_in(self):
        # The tester's case: the FAQ did not come back; the model would have said
        # "TLS and AES-256". No model call, the box says where it searched.
        self.ranked = []
        self.reply = "Nincs róla dokumentum, de általában TLS-t és AES-256-ot használnak."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        self.assertEqual(self.chats, [])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertIn("Kerestem itt:", result["answer"])
        self.assertNotIn("AES-256", result["answer"])
        self.assertEqual(result["office_source_bound"], og.REASON_PRODUCT)
        self.assertTrue(result["office_weak"])
        self.assertEqual(result["profile"], "hybrid")

    def test_a_product_question_takes_the_grounded_path(self):
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        system = self.chats[0]["system"]
        self.assertIn("reply EXACTLY", system)
        self.assertNotIn("Answer general questions directly", system)
        self.assertIn("AES-SIV", result["answer"])
        self.assertIsNotNone(result["confidence"])
        self.assertNotIn("office_general", result)
        # The keyword search runs by word stems for the Office chat.
        self.assertTrue(all(body.get("lexical_stems") for path, body in self.calls
                            if path == "/rag/search_context"))

    def test_an_ungrounded_figure_in_a_bound_answer_is_suppressed(self):
        self.reply = "A ViVeSecBox AES-256 titkosítást használ [#1]."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        self.assertNotIn("AES-256", result["answer"])
        self.assertIn("suppressed", result["backend"])

    def test_a_bound_answer_does_not_reuse_an_unsourced_one(self):
        history = [{"role": "user", "content": "Milyen titkosítás van a boxon?"},
                   {"role": "assistant", "content": "Általában TLS és AES-256.", "sources": []}]
        self.ask("És a jelszó helyreállítása a vivesecboxon?", history=history)
        self.assertEqual(self.chats[0]["history"], [])

    def test_a_general_question_stays_hybrid_and_is_marked(self):
        self.ranked = []
        self.reply = "Az ég a Rayleigh-szórás miatt kék."
        result = self.ask("Miért kék az ég?")
        self.assertIn("Answer general questions directly", self.chats[0]["system"])
        self.assertIn(llm.OFFICE_HYBRID_RULE, self.chats[0]["system"])
        self.assertIn("Az ég a Rayleigh-szórás miatt kék.", result["answer"])
        self.assertIn("> Általános tudásból válaszoltam", result["answer"])
        self.assertTrue(result["office_general"])
        self.assertNotIn("office_source_bound", result)

    def test_a_cited_hybrid_answer_is_not_marked(self):
        self.reply = "A HX-500 léghűtéses [#1]."
        result = self.ask("Mi a HX-500 hűtése?")
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("office_general", result)

    def test_an_unsourced_answer_saying_no_document_is_replaced(self):
        self.reply = "A dokumentumokban nincs erről információ, de általában léghűtéses."
        result = self.ask("Mi a HX-500 hűtése?")
        self.assertNotIn("léghűtéses", result["answer"])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertIn("unsourced answer replaced", result["backend"])
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertTrue(result["office_weak"])

    def test_the_matrix_ai_hybrid_is_unchanged(self):
        self.ranked = []
        self.reply = "Nincs róla dokumentum, de általában TLS-t használnak."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?", office=False)
        self.assertIn("általában TLS", result["answer"])
        self.assertNotIn(llm.OFFICE_HYBRID_RULE, self.chats[0]["system"])
        self.assertNotIn("office_source_bound", result)
        self.assertNotIn("office_general", result)
        self.assertFalse(any(body.get("lexical_stems") for path, body in self.calls
                             if path == "/rag/search_context"))

    def test_the_grounded_profile_is_unchanged(self):
        self.ask("Miért kék az ég?", profile="grounded")
        self.assertIn("reply EXACTLY", self.chats[0]["system"])


if __name__ == "__main__":
    unittest.main()
