"""Test 6 (V8): a negative or all-clear conclusion of an Office chat answer ("nem volt
SLA-sértés") that no passage states. The RAG and the model call (llm._chat) are fakes:
these tests show what the box finds and says, not how a real model answers."""
import unittest
from unittest.mock import patch

import llm
import negative_claim as nc
import office_task
from store_http_test import ROOM, StandaloneHttpCase

# UC24 (docs/usecase): the contract sets the limit, the provider's own report says 99,60%
# for September and has no August row; the incident log holds 180 + 150 minutes in
# September (99,24%, a breach) and a late critical notification.
CONTRACT = ROOM + "/UC24/szolgaltatoi_szerzodes_HostPro.docx"
REPORTS = ROOM + "/UC24/havi_SLA_riportok_Q3.xlsx"
TEXTS = {
    CONTRACT: ("Üzemeltetési szerződés – HostPro Kft. (kivonat)\nSLA: havi rendelkezésre állás "
               "≥ 99,5% (720 órás hónapra max. 216 perc kiesés).\nHavi SLA-riport a tárgyhót "
               "követő 10. napig.\nKritikus incidens bejelentése 1 órán belül."),
    REPORTS: ("| Hónap | Beérkezés | Szolgáltató által közölt rendelkezésre állás |\n"
              "| 2026-07 | 2026-08-08 | 99,78% |\n| 2026-09 | 2026-10-09 | 99,60% |"),
}
SOURCES = list(TEXTS.values())
# What the chat answered on the .43/.44 (V8), as the tester describes it.
V8_ANSWER = ("A talált részletek nem említenek kötbért [#1]. A szolgáltató riportja szerint a "
             "rendelkezésre állás 99,78% és 99,60% volt [#2], így nem volt SLA-sértés, ezért "
             "kötbér sem merült fel.")


class UnsupportedTest(unittest.TestCase):
    def test_the_v8_answer(self):
        self.assertEqual(nc.unsupported(V8_ANSWER, SOURCES), ["nem volt SLA-sértés"])

    def test_negative_and_all_clear_conclusions_in_four_languages(self):
        cases = {
            "SLA-sértés nem történt a negyedévben [#2].": "SLA-sértés nem történt",
            "Egyik hónapban sem volt eltérés [#2].": "sem volt eltérés",
            "Nincs eltérés a riport és a napló között.": "Nincs eltérés",
            "A szolgáltató nem sértette meg az SLA-t [#2].": "nem sértette meg",
            "Minden határidő teljesült [#1].": "Minden határidő teljesült",
            "A kötbér nem szerepel a részletekben, mivel nem volt SLA-sértés.":
                "nem volt SLA-sértés",
            "No penalty applies because there was no SLA breach [#1].": "no SLA breach",
            "The availability target was not breached in Q3.": "was not breached",
            "All deadlines were met [#1].": "All deadlines were met",
            "Es gab keine SLA-Verletzung [#1].": "keine SLA-Verletzung",
            "Alle Fristen wurden eingehalten.": "Alle Fristen wurden eingehalten",
            "Der var ingen afvigelse i kvartalet [#2].": "ingen afvigelse",
            "Alle frister blev overholdt.": "Alle frister blev overholdt",
        }
        for answer, phrase in cases.items():
            with self.subTest(answer=answer):
                self.assertEqual(nc.unsupported(answer, SOURCES), [phrase])

    def test_hedged_questions_conditions_and_other_negatives_are_no_conclusion(self):
        for answer in (
                "A talált részletek alapján nem állapítható meg, volt-e SLA-sértés: a 2026-08-as "
                "riport hiányzik [#2].",
                "A talált részletek alapján nem látszik SLA-sértés, de az augusztusi riport "
                "hiányzik.",
                "Volt SLA-sértés a negyedévben?",
                "Ha nem volt SLA-sértés, kötbér nem jár.",
                "A talált részletek nem említenek kötbért, nincs kötbér-kikötés [#1].",
                "Nem volt késedelmi kamat a számlán [#1].",
                "A szeptemberi riport 99,60% [#2], a határ 99,5% [#1].",
                "There is no information about breaches in the retrieved passages.",
                "Whether there was a breach cannot be established from the passages.",
                "Ob es eine Abweichung gab, ist aus den Textstellen nicht ersichtlich.",
                "Det fremgår ikke af uddragene, om der var et brud."):
            with self.subTest(answer=answer):
                self.assertEqual(nc.unsupported(answer, SOURCES), [])

    def test_a_conclusion_a_passage_states_is_supported(self):
        stated = SOURCES + ["Negyedéves összegzés: Q3-ban SLA-sértés nem történt."]
        self.assertEqual(nc.unsupported(V8_ANSWER, stated), [])
        self.assertEqual(nc.unsupported("Nincs eltérés [#1].", ["Eltérés: nincs"]), [])
        self.assertEqual(nc.unsupported("There was no SLA breach [#1].",
                                        ["Megállapítás: nem volt SLA-sértés."]), [])
        # Only the same kind of conclusion supports it.
        self.assertEqual(nc.unsupported("Nincs eltérés [#1].", ["Nem volt SLA-sértés."]),
                         ["Nincs eltérés"])

    def test_the_note_in_four_languages(self):
        self.assertEqual(
            nc.note("Hungarian", ["nem volt SLA-sértés"], "Futtatás feladatként"),
            "A válasz tagadó megállapítását („nem volt SLA-sértés”) a talált részletek nem "
            "mondják ki, és a box nem ellenőrizte, hogy az adatok teljesek-e (minden időszak "
            "és tétel, a határérték). Ha valami hiányzik, ez a részletekből nem állapítható "
            "meg; teljes, ellenőrzött vizsgálathoz használja a „Futtatás feladatként” gombot.")
        self.assertIn('("no SLA breach")', nc.note("English", ["no SLA breach"], "Run as a task"))
        self.assertIn("„keine Verletzung“", nc.note("German", ["keine Verletzung"], "x"))
        self.assertIn("negative konklusion", nc.note("Danish", ["ingen brud"], "x"))


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.chats = []
        self.reply = V8_ANSWER
        for path in TEXTS:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body):
        if path == "/rag/search_context":
            return {"contexts": [{"text": TEXTS[p], "source_path": p, "chunk_id": p + "#1",
                                  "score": 0.7} for p in TEXTS][:body["top_k"]]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def chat(self, system, user, history=None, **kwargs):
        self.chats.append({"system": system, "user": user})
        return self.reply, 0, 0

    def ask(self, query, office=True, profile="hybrid"):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "PROMPT_PROFILE", "strict"),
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
                "anna", ROOM + "/", query, 5, "Hungarian", history_snapshot=[],
                access=self.service.ACL.access_for("anna", None, None), profile=profile)
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def assert_noted(self, result):
        self.assertIn("nem volt SLA-sértés, ezért", result["answer"])
        self.assertIn("> A válasz tagadó megállapítását („nem volt SLA-sértés”) a talált "
                      "részletek nem mondják ki", result["answer"])
        self.assertIn("„Futtatás feladatként” gombot", result["answer"])
        self.assertEqual(result["office_negative_claims"], ["nem volt SLA-sértés"])
        self.assertIn("unsupported negative claim noted", result["backend"])

    def test_the_v8_question_on_the_hybrid_path(self):
        # The probe names no document: it stays hybrid; the answer cites its passages.
        result = self.ask("Mekkora kötbért fizetett a HostPro Kft. a Q3-as SLA-sértésekért?")
        self.assertIn("Answer general questions directly", self.chats[0]["system"])
        self.assertIn(llm.STRICT_NEGATIVE_TAIL, self.chats[0]["user"])
        self.assertNotIn("office_source_bound", result)
        self.assert_noted(result)

    def test_the_v8_question_on_the_grounded_path(self):
        result = self.ask("Mekkora kötbért ír elő a szerződés az SLA-sértésre?")
        self.assertEqual(result["office_source_bound"], "document")
        self.assertIn("A negative or all-clear conclusion", self.chats[0]["system"])
        self.assert_noted(result)
        self.assertNotEqual(result["confidence"]["band"], "green")
        self.assertIn("negative_claim", result["confidence"]["degraded"])

    def test_a_hedged_or_stated_conclusion_is_not_noted(self):
        self.reply = ("A talált részletek nem említenek kötbért [#1]. Az augusztusi riport "
                      "hiányzik [#2], így nem állapítható meg, volt-e SLA-sértés.")
        result = self.ask("Mekkora kötbért fizetett a HostPro Kft. a Q3-as SLA-sértésekért?")
        self.assertNotIn("tagadó megállapítását", result["answer"])
        self.assertNotIn("office_negative_claims", result)
        TEXTS[REPORTS] += "\nÖsszegzés: a negyedévben SLA-sértés nem volt."
        try:
            self.reply = V8_ANSWER
            result = self.ask("Mekkora kötbért fizetett a HostPro Kft. a Q3-as SLA-sértésekért?")
        finally:
            TEXTS[REPORTS] = TEXTS[REPORTS].rsplit("\n", 1)[0]
        self.assertNotIn("tagadó megállapítását", result["answer"])

    def test_the_matrix_ai_is_unchanged(self):
        result = self.ask("Mekkora kötbért ír elő a szerződés az SLA-sértésre?", office=False,
                          profile="grounded")
        self.assertNotIn("tagadó megállapítását", result["answer"])
        self.assertNotIn("office_negative_claims", result)


if __name__ == "__main__":
    unittest.main()
