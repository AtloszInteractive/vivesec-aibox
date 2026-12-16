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

    def test_a_figure_the_box_withheld_is_no_missing_one(self):
        # 54/1 (AL1, 53/2): a register column counted more than once is left out by the
        # box; asked again for it, the model would only make it up
        question = "Mennyi a jegyek száma és mennyi az állásidő a beszállítónál?"
        answer = "| Beszállító | Jegyek száma |\n|---|---|\n| Fertő Kft. | 20 |"
        self.assertEqual(af.missing(answer, question), ["állásidő"])
        contexts = [{"origin": "record-table", "withheld": ["osszes_allasido_perc"]},
                    {"origin": "graph", "withheld": ["jegyek"]}]
        self.assertEqual(af.box_withheld(contexts), ["osszes_allasido_perc"])
        self.assertEqual(af.missing(answer, question, withheld=af.box_withheld(contexts)), [])
        for said in ("Az állásidőt a box nem tudta megbízhatóan megszámolni.",
                     "The box could not reliably count the downtime (állásidő)."):
            self.assertEqual(af.missing(answer + "\n\n" + said, question), [], said)

    def test_the_billed_flat_fee_as_the_margin_misses_it(self):
        # 42/2 (AE2): the x422 measurement's answer (the .59 retest's first run alike)
        answer = ("**Nem számlázott többlet:** 54 000 + 22 500 + 91 000 + 135 000 = "
                  "**302 500 Ft**\n\n"
                  "**Ügyfél fedezete:** az átalánydíj 140 000 Ft/hó [#2], ez már "
                  "kiszámlázva [#3]. A fenti 302 500 Ft a fedezeten felüli, jóváhagyásra "
                  "váró többlet.")
        self.assertEqual(af.missing(answer, UC39), ["ügyfél fedezete"])
        self.assertEqual(af.missing("A többlet 302 500 Ft.\n\n| Tétel | Fedezet |\n|---|---|\n"
                                    "| Átalánydíj (kiszámlázva) | 140 000 Ft |", UC39),
                         ["ügyfél fedezete"])
        self.assertEqual(af.missing("A többlet 302 500 Ft. Fedezet: a kiszámlázott 140 000 Ft "
                                    "mínusz 30,5 óra × 8 400 Ft = −116 200 Ft.", UC39), [])
        self.assertIn("not the billed or flat fee itself", af.rule(["ügyfél fedezete"]))
        self.assertNotIn("flat fee", af.rule(["nem számlázott többlete"]))

    def test_a_margin_hedged_over_sources_with_a_cost_rate_misses_it(self):
        # 42/2 (AE2): the x422 measurement's third run read "fedezet" as a collateral
        answer = ("**Nem számlázott többlet:** 54 000 + 22 500 + 226 000 = **302 500 Ft**\n\n"
                  "**Ügyfél fedezete:** A keresés nem hozott a kérdéshez releváns részletet "
                  "az ügyfél fedezetéről. A mappában sem a fedezetre vonatkozó adat nem "
                  "szerepelt.")
        sources = ["Megbízási szerződés EF-02\nBelső önköltség (tervezéshez): 8 400 Ft/óra"]
        self.assertEqual(af.missing(answer, UC39), [])
        self.assertEqual(af.missing(answer, UC39, ["Átalánydíj 140 000 Ft/hó"]), [])
        self.assertEqual(af.missing(answer, UC39, sources), ["ügyfél fedezete"])
        # the surplus' hedge still answers it; a worked-out margin answers it
        self.assertEqual(af.missing("A többlet nem állapítható meg. Fedezet: 140 000 − "
                                    "256 200 = −116 200 Ft.", UC39, sources), [])

    def test_a_margin_other_than_the_box_s_misses_it(self):
        # 43/1 (AE2): the x431 measurement's first run read "fedezet" as the fees over the
        # client's quota, beside the box's note
        answer = ("**Összegzés:** Az októberi nem számlázott, felülvizsgálandó többlet "
                  "forintban **226 000 Ft**. Az ügyfél keretszerű fedezete (keretek "
                  "túllépése miatti számlázható többlet) **54 000 + 22 500 = 76 500 Ft**.")
        contexts = [{"origin": "cost-margin", "margins": ["−116 200 Ft"]},
                    {"text": "Belső önköltség 8 400 Ft/óra"}]
        margins = af.box_margins(contexts)
        self.assertEqual(margins, ["−116 200 Ft"])
        self.assertEqual(af.missing(answer, UC39), [])
        self.assertEqual(af.missing(answer, UC39, (), margins), ["ügyfél fedezete"])
        for right in ("Fedezet: 140 000 − 256 200 = −116 200 Ft [#1].",
                      "| Ügyfél | Fedezet |\n|---|---|\n| EF-02 | -116\u00a0200 Ft |",
                      "Fedezet: 140 000 Ft − 256 200 Ft = 116200 Ft veszteség."):
            self.assertEqual(af.missing("A többlet 226 000 Ft.\n" + right, UC39, (), margins),
                             [], right)
        # a figure that only starts or ends like the box's is not it
        self.assertEqual(af.missing("A többlet 226 000 Ft. Fedezet: 1 116 200 Ft.", UC39, (),
                                    margins), ["ügyfél fedezete"])
        self.assertIn("−116 200 Ft", af.rule(["ügyfél fedezete"], margins))
        self.assertNotIn("PRE-CALCULATION", af.rule(["ügyfél fedezete"]))
        self.assertEqual(af.box_margins([{"origin": "register-compare", "margins": ["1"]}]), [])

    def test_a_surplus_other_than_the_box_s_misses_it(self):
        # 43/2 (AE2): after 43/1 the model gave the hourly items only (226 000), without
        # the quota overruns the box's note adds (302 500)
        contexts = [{"origin": "cost-margin", "margins": ["−116 200 Ft"]},
                    {"origin": "unbilled-fees", "surpluses": ["302 500 Ft"]}]
        margins, surpluses = af.box_margins(contexts), af.box_surpluses(contexts)
        self.assertEqual(surpluses, ["302 500 Ft"])
        wrong = "A többlet 226 000 Ft. Fedezet: −116 200 Ft."
        self.assertEqual(af.missing(wrong, UC39, (), margins), [])
        self.assertEqual(af.missing(wrong, UC39, (), margins, surpluses),
                         ["Kőröshegyi Asztalosüzem Kft. októberi nem számlázott, "
                          "felülvizsgálandó többlete"])
        self.assertEqual(af.missing("A többlet 302\u00a0500 Ft. Fedezet: −116 200 Ft.", UC39,
                                    (), margins, surpluses), [])
        rule = af.rule(af.missing(wrong, UC39, (), margins, surpluses), margins, surpluses)
        self.assertIn("UNBILLED SURPLUS PRE-CALCULATION passage works the unbilled surplus "
                      "out from every unbilled row and every quota overrun: 302 500 Ft", rule)
        self.assertNotIn("COST AND MARGIN", rule)
        self.assertEqual(af.box_surpluses([{"origin": "cost-margin", "surpluses": ["1"]}]), [])

    def test_rule_and_note_quote_the_question(self):
        found = ["ügyfél fedezete"]
        self.assertIn("'ügyfél fedezete'", af.rule(found))
        self.assertIn("„ügyfél fedezete”", af.note(found, "Hungarian"))
        self.assertIn("„Futtatás feladatként”", af.note(found, "Hungarian"))
        self.assertIn("'ügyfél fedezete'", af.note(found, "Klingon"))


if __name__ == "__main__":
    unittest.main()
