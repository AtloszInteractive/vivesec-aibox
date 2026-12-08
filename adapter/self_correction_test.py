"""34/4 (UC07): the self-corrections of a chat answer, and what is none.

    python -m unittest self_correction_test
"""
import unittest

import self_correction as sc


class FoundTest(unittest.TestCase):
    def test_the_retest_answer_corrects_itself(self):
        text = ("Az árhatás 19 100 × (341 − 312) = 309 400 Ft.\n\n"
                "Várjon – az októberi egységár is 312 Ft, így az árhatás 0 Ft.")
        self.assertEqual(sc.found(text), ["Várjon"])

    def test_in_every_answer_language(self):
        for text, said in (
                ("Az összeg 553 900 Ft. Bocsánat, javítom: 309 400 Ft.", ["Bocsánat", "javítom"]),
                ("Az összeg 48 nap.\nVárjunk, nézzük újra a sorokat.",
                 ["Várjunk", "nézzük újra"]),
                ("The total is 309 400. Wait, the October price is 341.", ["Wait"]),
                ("The total is 309 400.\n\nActually, the price is 341.", ["Actually"]),
                ("Die Summe ist 309 400. Moment, der Preis ist 341.", ["Moment"]),
                ("Summe 309 400. Ich habe mich verrechnet: 553 900.",
                 ["Ich habe mich verrechnet"]),
                ("Summen er 309 400. Vent, prisen er 341.", ["Vent"]),
                ("Summen er 309 400. Undskyld, beløbet er 553 900.", ["Undskyld"])):
            self.assertEqual(sc.found(text), said, text)

    def test_a_restart_before_any_figure_takes_nothing_back(self):
        self.assertEqual(sc.found("Hmm, nézzük újra.\nHelyes: 49 nap."), [])
        self.assertEqual(sc.found("Wait, the total is 341."), [])

    def test_ordinary_words_are_none(self):
        for text in ("Wait times are 3.5 days on average.",
                     "Die Lieferung ist im Moment, laut Vertrag, offen.",
                     "A várjon-e kérdésre a szerződés nem felel.",
                     "Kérjük, várjon a visszaigazolásra, mielőtt fizet.",
                     "A bocsánatot kérő levél 2026-10-12-én ment ki.",
                     "Der Kunde hat eine Entschuldigungsschreiben erhalten.",
                     "| Várjon, nézzük | 1 |",
                     "> Várjon, ez az idézet.",
                     "```\nWait, code\n```",
                     "<think>Wait, recheck</think>Az árhatás 553 900 Ft."):
            self.assertEqual(sc.found(text), [], text)

    def test_what_the_sources_write_is_none(self):
        letter = "Elnézést, a szállítás késik; a rendelést október 20-án teljesítjük."
        self.assertEqual(sc.found("A levél: " + letter, allowed=letter), [])
        self.assertEqual(sc.found("Az árhatás 0 Ft.\nElnézést, az árhatás 553 900 Ft.",
                                  allowed=letter), ["Elnézést"])

    def test_rule_and_note_name_what_was_found(self):
        self.assertIn("\u201cVárjon\u201d", sc.rule(["Várjon"]))
        self.assertIn("\u201eVárjon\u201d", sc.note(["Várjon"], "Hungarian"))
        self.assertIn("Run as task", sc.note(["Wait"], "Klingon"))


if __name__ == "__main__":
    unittest.main()
