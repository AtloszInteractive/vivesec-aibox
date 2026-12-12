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

    def test_a_field_label_is_none(self):
        # 41/2 (AD2, .58 demo 01): the service report's "Elvégzett javítás:" (repair) field
        report = ("Elvégzett javítás: a nyomásérzékelő modul cseréje (új modul tétele: BT-5590), "
                  "24 órás terheléses próba hiba nélkül.")
        for text in ("| HV2026-08814 | BT-5521 | javítva |\n"
                     "**Elvégzett javítás:** Modulcsere (BT-5590), 24 órás próba.",
                     "A pumpa 2026. 11. 15-én érkezett.\nElvégzett javítás: modulcsere, 24 órás próba.",
                     "Sorozatszám: HV2026-08814\n**Javítás:** modulcsere, 24 órás próba."):
            self.assertEqual(sc.found(text, allowed=report), [], text)
        # a bold one the sources do not write, and one at the start of a line, stay
        self.assertEqual(sc.found("Az összeg 48 nap.\n**Pontosítás:** 49 nap.", allowed=report),
                         ["Pontosítás"])
        self.assertEqual(sc.found("Az összeg 48 nap.\nJavítás: 49 nap.", allowed=report),
                         ["Javítás"])
        # 42/1 (AE1, .59 demo 01): a field of the record at the start of a line, its
        # figures the sources' own, is no correction either; with no sources it stays one
        for text in ("A pumpa 2026. 11. 15-én érkezett.\nJavítás: modulcsere, 24 órás próba.",
                     "Az átvétel 2026. 11. 15.\n- Javítás: a modul cseréje (BT-5590)."):
            self.assertEqual(sc.found(text, allowed=report), [], text)
            self.assertEqual(sc.found(text), ["Javítás"], text)

    def test_a_correction_line_of_the_result_first_format(self):
        # 39/3 (AB4, .56 retest, UC39): the result first, then "Javítás: ..., nem ..."
        text = ("A Kőröshegyi Asztalosüzem Kft. októberi többlete 162 500 Ft [#1].\n\n"
                "- T-200: 6,5 óra × 14 000 = 91 000 Ft\n\n"
                "Javítás: a felülvizsgálandó többlet 302 500 Ft, nem 162 500 Ft.")
        self.assertEqual(sc.found(text), ["Javítás", "302 500 Ft, nem 162 500"])
        self.assertEqual(sc.found("Az összeg 48 nap.\nPontosítás: 49 nap."), ["Pontosítás"])
        for text in ("The total is 302 500 Ft, not 162 500 Ft.",
                     "Summe 302 500 Ft, nicht 162 500 Ft.",
                     "Summen er 302 500 kr., ikke 162 500 kr."):
            self.assertEqual(len(sc.found("First 162 500 Ft.\n" + text)), 1, text)

    def test_a_contrast_the_sources_or_the_answer_did_not_write_before_is_none(self):
        # the report's own figure set against the computed one is no self-correction
        self.assertEqual(sc.found("A rendelkezésre állás 99,57%, nem 99,92%.",
                                  allowed="Rendelkezésre állás: 99,92%"), [])
        self.assertEqual(sc.found("A díj 302 500 Ft, nem 162 500 Ft.\n",
                                  allowed="egyeztetett keret: 162 500 Ft"), [])
        self.assertEqual(sc.found("A díj 302 500 Ft, nem 162 500 Ft."), [])

    def test_rule_and_note_name_what_was_found(self):
        self.assertIn("\u201cVárjon\u201d", sc.rule(["Várjon"]))
        self.assertIn("\u201eVárjon\u201d", sc.note(["Várjon"], "Hungarian"))
        self.assertIn("Run as task", sc.note(["Wait"], "Klingon"))


if __name__ == "__main__":
    unittest.main()
