"""X51 (test 9, UC24): a verdict on a committed percentage against the answer's own
result. The answers are short forms of what the real model wrote; these tests show the
box's check, not how well a model answers.

    python -m unittest threshold_check_test
"""
import json
import os
import unittest

import threshold_check as tc

QUESTION = ("Mennyi volt augusztusban a rendelkezésre állás az eseménynapló "
            "szolgáltatáskiesési percei alapján, és teljesült-e a 99,8%-os vállalás?")
CALC = ("Összes kiesés: 118 + 24 + 51 = 193 perc.\n\n"
        "Rendelkezésre állás: (44 640 − 193) / 44 640 = **99,57 %**\n\n")
REPORT = ("A szolgáltató havi riportja augusztusra 99,92 %-os rendelkezésre állást jelent "
          "[#2], ami teljesnek minősíti a vállalást.")


class ThresholdTest(unittest.TestCase):
    def test_a_headline_against_the_computed_result_is_found(self):
        # B r1: "Igen, ... teljesült", then 99,57% and "nem teljesült"
        answer = ("## Rendelkezésre állás\n\n**Igen, a 99,8%-os vállalás teljesült** az "
                  "eseménynapló adatai szerint.\n\n" + CALC +
                  "A számolt 99,57 % alacsonyabb, mint a szerződésben vállalt 99,8 % [#4]. "
                  "Tehát nem teljesült a vállalás.\n\n" + REPORT)
        found = tc.clash(answer, QUESTION)
        self.assertEqual(found["sentence"],
                         "Igen, a 99,8%-os vállalás teljesült az eseménynapló adatai szerint.")
        self.assertEqual((found["result"], found["threshold"], found["met"]),
                         ("99,57%", "99,8%", False))
        self.assertIn("NOT met", tc.rule(found))
        self.assertEqual(tc.note(found, "Hungarian"),
                         "A rendszer ellenőrzése: a válasz saját számítása (99,57%) és a "
                         "vállalt érték (99,8%) alapján a vállalás nem teljesül.")

    def test_a_wrong_comparison_is_found(self):
        # B r3: "99,57 % elérné a 99,8 %-ot"
        answer = (CALC + "Az eseménynapló 193 kiesési percéből számolt 99,57 % elérné a "
                  "99,8 %-ot, azonban a számítás az alapidőtől függ.")
        self.assertFalse(tc.clash(answer, QUESTION)["met"])
        self.assertFalse(tc.clash(CALC + "Ez nem alacsonyabb, mint a vállalt 99,8%.",
                                  QUESTION)["met"])

    def test_a_consistent_answer_and_another_documents_figure_pass(self):
        # B r2 and A r1: the verdict holds; the report's 99,92% "teljesnek minősíti" is its own
        for answer in (
                CALC + "Ez alacsonyabb, mint a szerződésben vállalt 99,8% [#4], tehát a "
                "vállalás nem teljesült.\n\n" + REPORT,
                "Rendelkezésre állás = (44 640 − 193) / 44 640 = **99,57%**, ami "
                "**alacsonyabb**, mint a 99,8%-os vállalás [#4].",
                CALC + "A 99,8%-os vállalás nem teljesült.",
                # B2: a heading that asks, the result named "Ez" before the commitment
                "### Teljesült-e a 99,8%-os vállalás?\n\n" + CALC +
                "Ez alacsonyabb, mint a szerződésben vállalt 99,8% [#4].",
                CALC + "A vállalt 99,8% magasabb ennél, a vállalás nem teljesült.",
                "| Hónap | Riport | Számolt |\n|---|---|---|\n| aug | 99,92% teljesült | |\n"
                + CALC + "A vállalás nem teljesült."):
            self.assertIsNone(tc.clash(answer, QUESTION), answer)

    def test_a_result_above_the_commitment_and_an_upper_bound(self):
        calc = "(44 640 − 20) / 44 640 = 99,96%. "
        self.assertIsNone(tc.clash(calc + "A 99,8%-os vállalás teljesült.", QUESTION))
        self.assertTrue(tc.clash(calc + "A 99,8%-os vállalás nem teljesült.", QUESTION)["met"])
        upper = "Legfeljebb 2% lehet a hibaarány. Teljesült?"
        calc = "Hibaarány: 3 / 100 = 3%. "
        self.assertFalse(tc.clash(calc + "A 3%-os hibaarány mellett a feltétel teljesült.",
                                  upper)["met"])
        self.assertIsNone(tc.clash(calc + "A 3% nagyobb, mint a megengedett 2%.", upper))

    def test_no_commitment_or_no_calculation_leaves_it(self):
        self.assertIsNone(tc.clash("A 99,8%-os vállalás teljesült [#2].", QUESTION))
        self.assertIsNone(tc.clash(CALC + "A vállalás teljesült.", "Mennyi volt?"))

    def test_the_real_headline_beside_a_second_result_below_the_commitment(self):
        # 40/2 (AC2, x402 g2 r2, the real model): "Igen, ... teljesült", 99,57% and a
        # what-if 99,62% further down -- both below 99,8%, yet the answer went out unasked
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ac2_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            case = json.load(handle)["UC24_Q2_verdict"]
        found = tc.clash(case["answer"], case["question"])
        self.assertEqual(found["sentence"], "Igen, a 99,8%-os vállalás teljesült az "
                                            "eseménynapló szolgáltatáskiesési adatai szerint.")
        self.assertFalse(found["met"])
        # results on both sides of the commitment leave a sentence that names none open
        both = (CALC + "Csak a P1 kiesésekkel (44 640 − 20) / 44 640 = 99,96%.\n\n"
                "A 99,8%-os vállalás teljesült.")
        self.assertIsNone(tc.clash(both, QUESTION))


if __name__ == "__main__":
    unittest.main()
