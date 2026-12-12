"""41/3 (AD3, UC39): one source row counted twice, from two overlapping passages.

    python -m unittest record_twice_test
"""
import json
import os
import unittest

import record_twice as rt

ROW = ("datum: 2026-10-14; ugyfel_kod: EF-02; munkatars: Gulyás Márk; feladat_kod: T-200; "
       "ora: 6,5; szamlazas: nem")
PATH = "/d/UC39__munkaido.csv"
CONTEXTS = [{"source_path": "/d/UC39__szerzodes.md", "text": "Átalánydíj: 140 000 Ft/hó"},
            {"source_path": PATH, "text": "datum: 2026-10-02; feladat_kod: T-220; ora: 9,0\n"
                                          + ROW},
            {"source_path": PATH, "text": ROW + "\ndatum: 2026-10-20; feladat_kod: T-300; "
                                                "ora: 2,0"}]


def _real():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                        "ad3_ad6_real_answers.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["UC39_Q2"]


class FoundTest(unittest.TestCase):
    def test_the_real_answer_adds_the_shared_row_of_two_passages(self):
        case = _real()
        self.assertIn("6,5 óra [#8] + 6,5 óra [#9] = 13 óra", case["answer"])
        found = rt.found(case["answer"], case["contexts"])
        self.assertEqual([pair for pair, _ in found], [(8, 9)])
        self.assertIn("feladat_kod: T-200", found[0][1])

    def test_the_row_cited_from_both_passages_once_is_none(self):
        case = _real()
        for answer in ("T-200: 6,5 óra [#8][#9] × 14 000 = 91 000 Ft",
                       "T-200: 6,5 óra [#8] × 14 000 = 91 000 Ft; T-220: 9,0 óra [#7]"):
            self.assertEqual(rt.found(answer, case["contexts"]), [], answer)

    def test_a_table_row_of_each_passage(self):
        answer = ("| Dátum | Feladat | Óra |\n|---|---|---|\n"
                  "| 2026-10-14 | T-200 | 6,5 [#2] |\n| 2026-10-14 | T-200 | 6,5 [#3] |")
        self.assertEqual([p for p, _ in rt.found(answer, CONTEXTS)], [(2, 3)])
        # two rows of different days with the same hours are two rows
        answer = ("| Dátum | Feladat | Óra |\n|---|---|---|\n"
                  "| 2026-10-14 | T-200 | 6,5 [#2] |\n| 2026-10-15 | T-200 | 6,5 [#3] |")
        self.assertEqual(rt.found(answer, CONTEXTS), [])

    def test_passages_of_different_files_share_no_row(self):
        other = [CONTEXTS[1], dict(CONTEXTS[2], source_path="/d/other.csv")]
        self.assertEqual(rt.shared_rows(other), {})
        self.assertEqual(rt.found("6,5 óra [#1] + 6,5 óra [#2] = 13 óra", other), [])

    def test_rule_and_note(self):
        found = rt.found(_real()["answer"], _real()["contexts"])
        self.assertIn("T-200", rt.rule(found))
        self.assertIn("[#8]", rt.note(found, "Hungarian"))
        self.assertTrue(rt.note(found, "Klingon"))


if __name__ == "__main__":
    unittest.main()
