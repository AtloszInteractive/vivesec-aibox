"""41/3 (AD3, UC39): an amount already billed taken off the unbilled one.

    python -m unittest billed_offset_test
"""
import json
import os
import unittest

import billed_offset as bo


def _contexts():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                        "ad3_ad6_real_answers.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["UC39_Q2"]["contexts"]


# the .58 retest's answer (runs 2 and 3, as the tester wrote it down): the flat fee
# already billed (140 000 Ft) taken off the unbilled items (302 500 Ft)
RETEST = ("A Kőröshegyi Asztalosüzem Kft. nem számlázott többlete **162 500 Ft**.\n\n"
          "| Tétel | Összeg |\n|---|---|\n| T-100 többletoldal | 54 000 Ft [#3] |\n"
          "| T-110 többlet résztvevő | 22 500 Ft [#3] |\n| T-200 | 91 000 Ft [#8] |\n"
          "| T-220 | 135 000 Ft [#9] |\n| Összesen | 302 500 Ft |\n"
          "| Levonva: októberi átalánydíj | 140 000 Ft [#5] |\n"
          "| **Nem számlázott többlet** | **162 500 Ft** |\n")
RIGHT = ("Nem számlázott többlet: 54 000 + 22 500 + 91 000 + 135 000 = 302 500 Ft.\n"
         "Fedezet: 140 000 − 256 200 = −116 200 Ft (a számlázott átalány mínusz az "
         "önköltség).")


class FoundTest(unittest.TestCase):
    def test_the_flat_fee_taken_off_the_unbilled_items(self):
        contexts = _contexts()
        self.assertEqual(bo.found(RETEST, contexts), [(162500, 302500, 140000)])
        for text in ("Nem számlázott többlet: 302 500 − 140 000 = 162 500 Ft [#5].",
                     "A nem számlázott többlet 302 500 Ft, ebből levonva a már kiszámlázott "
                     "140 000 Ft átalánydíjat, 162 500 Ft marad."):
            self.assertEqual(bo.found(text, contexts), [(162500, 302500, 140000)], text)

    def test_the_billed_amount_in_the_margin_is_none(self):
        contexts = _contexts()
        for text in (RIGHT,
                     "Az átalánydíj 140 000 Ft [#2]; az önköltség 256 200 Ft; a fedezet "
                     "140 000 − 256 200 = −116 200 Ft.",
                     # 43/2 (x432): "összes óra" read as a total once made the margin's
                     # calculation an unbilled one, and the box wrote 256 200 for it
                     "**Ügyfél fedezete: −116 200 Ft** [#8]\n\nA fedezet kiszámítása: a "
                     "számlázott bevétel (140 000 Ft [#8]) mínusz az összes óra belső "
                     "önköltsége (30,5 óra × 8 400 Ft/óra = 256 200 Ft), tehát 140 000 − "
                     "256 200 = −116 200 Ft [#8]."):
            self.assertEqual(bo.found(text, contexts), [], text)
        # unbilled minus unbilled is no billed amount
        self.assertEqual(bo.found("Nem számlázott többlet: 302 500 − 54 000 = 248 500 Ft.",
                                  contexts), [])

    def test_the_real_answers_are_none(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ad3_ad6_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            case = json.load(handle)["UC39_Q2"]
        self.assertEqual(bo.found(case["answer"], case["contexts"]), [])

    def test_rule_and_note(self):
        found = [(162500, 302500, 140000)]
        self.assertIn("162 500", bo.rule(found))
        self.assertIn("= 302 500 − 140 000", bo.rule(found))
        self.assertIn("140 000", bo.note(found, "Hungarian"))
        self.assertTrue(bo.note(found, "Klingon"))


class RepairTest(unittest.TestCase):
    def test_the_retest_answer_gives_the_unbilled_items_sum(self):
        fixed, notes = bo.repair(RETEST, _contexts(), "Hungarian")
        self.assertIn("**302 500 Ft**.", fixed.split("\n")[0])
        self.assertNotIn("162 500", fixed)
        self.assertNotIn("Levonva", fixed)
        self.assertIn("| **Nem számlázott többlet** | **302 500 Ft** |", fixed)
        self.assertIn("| Összesen | 302 500 Ft |", fixed)
        self.assertEqual(bo.found(fixed, _contexts()), [])
        self.assertEqual(len(notes), 1)
        self.assertIn("302 500 Ft", notes[0])
        self.assertIn("162 500 Ft", notes[0])

    def test_a_calculation_and_a_deducting_clause(self):
        contexts = _contexts()
        fixed, _ = bo.repair("Nem számlázott többlet: 302 500 − 140 000 = 162 500 Ft [#5].",
                             contexts, "Hungarian")
        self.assertEqual(fixed, "Nem számlázott többlet: 302 500 Ft [#5].")
        fixed, _ = bo.repair("A nem számlázott többlet 302 500 Ft, ebből levonva a már "
                             "kiszámlázott 140 000 Ft átalánydíjat, 162 500 Ft marad.",
                             contexts, "Hungarian")
        self.assertEqual(fixed, "A nem számlázott többlet 302 500 Ft, 302 500 Ft marad.")

    def test_a_right_answer_is_left_alone(self):
        self.assertEqual(bo.repair(RIGHT, _contexts(), "Hungarian"), (RIGHT, []))

    def test_the_margin_keeps_the_billed_amount(self):
        answer = ("Nem számlázott többlet: 302 500 − 140 000 = 162 500 Ft.\n"
                  "| Fedezet: átalány mínusz önköltség | 140 000 Ft [#5] |")
        fixed, notes = bo.repair(answer, _contexts(), "Hungarian")
        self.assertEqual(fixed.split("\n"), ["Nem számlázott többlet: 302 500 Ft.",
                                             answer.split("\n")[1]])
        self.assertTrue(notes)


if __name__ == "__main__":
    unittest.main()
