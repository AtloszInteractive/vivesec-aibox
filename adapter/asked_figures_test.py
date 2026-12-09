"""41/3 (AD3, UC39): a figure the question asks for that the answer does not give.

    python -m unittest asked_figures_test
"""
import json
import os
import unittest

import asked_figures as af

UC39 = ("Mennyi a Kőröshegyi Asztalosüzem Kft. októberi nem számlázott, felülvizsgálandó "
        "többlete forintban, és mennyi az ügyfél fedezete?")


class AskedTest(unittest.TestCase):
    def test_a_question_of_two_figures_gives_both(self):
        self.assertEqual([stem for _, stem in af.asked(UC39)], ["tobbl", "fedez"])
        self.assertEqual(af.asked("What is the unbilled excess, and what is the margin?")[1][0],
                         "margin")

    def test_a_question_of_one_figure_gives_none(self):
        for question in ("Mennyi a nem számlázott többlet?", "Mi a határidő?",
                         "Melyik mintához hiányzik a bejegyzés?", ""):
            self.assertEqual(af.asked(question), [], question)


class MissingTest(unittest.TestCase):
    def test_the_real_answer_without_a_margin_figure_misses_it(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ad3_ad6_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            case = json.load(handle)["UC39_Q2"]
        # the answer has a "fedezete" heading, but no figure under it
        self.assertIn("**Az ügyfél fedezete:**", case["answer"])
        self.assertEqual(af.missing(case["answer"], case["question"]), ["ügyfél fedezete"])

    def test_a_figure_a_table_column_or_a_hedge_gives_it(self):
        for answer in ("Többlet: 302 500 Ft. Fedezet: 140 000 − 256 200 = −116 200 Ft.",
                       "A többlet 302 500 Ft.\n\n**Az ügyfél fedezete:**\n\n−116 200 Ft",
                       "| Ügyfél | Többlet | Fedezet |\n|---|---|---|\n"
                       "| EF-02 | 302 500 Ft | −116 200 Ft |",
                       "A többlet 302 500 Ft; a fedezet nem állapítható meg a forrásokból."):
            self.assertEqual(af.missing(answer, UC39), [], answer)

    def test_rule_and_note_quote_the_question(self):
        found = ["ügyfél fedezete"]
        self.assertIn("'ügyfél fedezete'", af.rule(found))
        self.assertIn("„ügyfél fedezete”", af.note(found, "Hungarian"))
        self.assertIn("'ügyfél fedezete'", af.note(found, "Klingon"))


if __name__ == "__main__":
    unittest.main()
