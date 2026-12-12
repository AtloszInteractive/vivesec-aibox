"""39/3 (AB5, UC38): an amount the answer gives a person the sources give another one.

    python -m unittest figure_owner_test
"""
import json
import os
import time
import unittest

import figure_owner as fo

# the .56 retest's sources (UC38), as the RAG service gives a CSV row and the e-mails
HR = ("valtozas_id: HRV-2026-11-06; torzsszam: 10239; nev: Héder Bálint; tipus: Egyszeri "
      "prémium; hatalyos_tol: 2026-11-01; hatalyos_ig: 2026-11-30; uj_ertek: 80000; "
      "megjegyzes: üzemvezetői kérés alapján\n"
      "valtozas_id: HRV-2026-11-01; torzsszam: 10231; nev: Molnár Ákos; tipus: Alapbér-"
      "változás; uj_ertek: 465000; jovahagyta: Bodnár Krisztina")
MAIL = ("## 2026-11-18 · Pálfi Sándor üzemvezető → berszamfejtes@ (Rezeda)\n"
        "„Lakatos Imre a novemberi szezonkezdésben sokat túlórázott, kérem neki 50 000 Ft "
        "prémium számfejtését a novemberi bérrel.”\n"
        "## 2026-11-19 · Pálfi Sándor üzemvezető → berszamfejtes@ (Rezeda)\n"
        "„Héder Bálint prémiumát (80 000 Ft) is kérem, Krisztina szóban rendben van vele.”")
SOURCES = [HR, MAIL]


class ClashesTest(unittest.TestCase):
    def test_the_retest_answer_gives_hederbalint_the_amount_of_lakatos_imre(self):
        for text in ("- Héder Bálint: egyszeri prémium 50 000 Ft, HR-jóváhagyás nincs [#1].",
                     "| 10239 | Héder Bálint | Egyszeri prémium | 50 000 Ft | nincs |",
                     "Pálfi Sándor kérte Héder Bálint 50 000 Ft-os prémiumát [#2]."):
            found = fo.clashes(text, SOURCES)
            self.assertEqual(found, [("Héder Bálint", "50 000 Ft", ["80000"],
                                      ["Lakatos Imre"])], text)

    def test_the_right_amounts_and_unknown_names_are_none(self):
        for text in ("- Héder Bálint: egyszeri prémium 80 000 Ft [#1].\n"
                     "- Lakatos Imre: 50 000 Ft prémium, csak e-mailben kérve [#2].",
                     "Molnár Ákos új alapbére 465 000 Ft, jóváhagyta Bodnár Krisztina.",
                     # a name the sources give no amount, an amount no name owns
                     "Pálfi Sándor 50 000 Ft-ot kért.",
                     "Héder Bálint prémiuma 70 000 Ft.",
                     # an amount before any name
                     "50 000 Ft: Lakatos Imre prémiuma."):
            self.assertEqual(fo.clashes(text, SOURCES), [], text)
        self.assertEqual(fo.clashes("Héder Bálint 50 000 Ft.", []), [])

    def test_rule_and_note_name_both_people(self):
        found = fo.clashes("Héder Bálint prémiuma 50 000 Ft.", SOURCES)
        self.assertIn("50 000 Ft to Héder Bálint", fo.rule(found))
        self.assertIn("80 000 for Héder Bálint", fo.rule(found))
        note = fo.note(found, "Hungarian")
        self.assertIn("Héder Bálint mellett 50 000 Ft szerepel", note)
        self.assertIn("Héder Bálint összege 80 000", note)
        self.assertIn("Lakatos Imre", note)
        for lang in ("German", "Danish", "English", "Klingon"):
            self.assertIn("Lakatos Imre", fo.note(found, lang))
        self.assertIn("Please verify", fo.note(found, "Klingon"))

    def test_a_long_table_line_is_read_in_linear_time(self):
        # 40/3 (AC3): each figure's identifier label was looked for in the whole line
        # before it; a 60 000 character table line took seconds a call (three a chat answer)
        row = "Seregi Albert | torzsszam: 10239 | 48 500 Ft | HV-IP200 | "
        line = row * (60000 // len(row))
        started = time.monotonic()
        by_name, _ = fo.owners([line])
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(by_name, {"Seregi Albert": {"48500"}})


class RealAnswerTest(unittest.TestCase):
    """40/2 (AC2, .57 UC38 3/3): the real model's answer and passages (x402 measurement,
    testdata/ac2_real_answers.json). The e-mail digest comes as one line, its letters
    joined by inline "##" headings; the answer writes the requester's name, not Héder
    Bálint's, before the 50 000 Ft, under Héder Bálint's heading."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ac2_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            case = json.load(handle)["UC38_Q3"]
        cls.answer = case["answer"]
        cls.sources = [c["text"] for c in case["contexts"]]

    def test_the_one_line_digest_binds_each_amount_to_its_own_letter(self):
        by_name, by_figure = fo.owners(self.sources)
        self.assertEqual(by_figure["50000"], {"Pálfi Sándor", "Lakatos Imre"})
        self.assertEqual(by_figure["80000"], {"Pálfi Sándor", "Héder Bálint"})
        self.assertNotIn("50000", by_name["Héder Bálint"])

    def test_the_real_answer_gives_heder_balint_the_requested_50000(self):
        self.assertIn("Pálfi Sándor üzemvezető kérte az 50 000 Ft-ot", self.answer)
        self.assertEqual(fo.clashes(self.answer, self.sources),
                         [("Héder Bálint", "50 000 Ft", ["371000", "80000"],
                           ["Lakatos Imre"])])

    def test_the_requester_in_the_right_section_and_the_right_amounts_are_none(self):
        for text in ("**2. Lakatos Imre (törzsszám: 10224) – Prémiumkérés e-mailben**\n"
                     "* **A hiba:** Az e-mail-kivonatban szerepel Pálfi Sándor üzemvezető "
                     "kérése 50 000 Ft prémiumra [#7][#4].",
                     "1. **Héder Bálint (törzsszám 10239) – Egyszeri prémium, 80 000 Ft** "
                     "(HRV-2026-11-06) [#4].",
                     "### 1. Héder Bálint – Egyszeri prémium\n"
                     "Pálfi Sándor üzemvezető kérte a 80 000 Ft-ot [#7].\n"
                     "### Összesítés\nPálfi Sándor 50 000 Ft-ot kért Lakatos Imrének."):
            self.assertEqual(fo.clashes(text, self.sources), [], text)

    def test_an_amount_with_no_name_on_its_line_is_its_sections(self):
        text = "### 1. Héder Bálint – Egyszeri prémium\n- Összeg: 50 000 Ft [#7]"
        self.assertEqual([c[0] for c in fo.clashes(text, self.sources)], ["Héder Bálint"])


if __name__ == "__main__":
    unittest.main()
