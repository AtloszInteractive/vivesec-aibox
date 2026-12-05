"""Confidence bands for answers with fields left unfilled ('?').

  Push-Location adapter; python -m unittest confidence_test; Pop-Location
"""
import time
import unittest

import confidence

NOW = time.time()


def ctx(text="Revenue was 42. The contract was signed by Kiss Anna."):
    return {"score": 0.9, "source_path": "/d/f/a.txt", "text": text,
            "metadata": {"mtime": NOW - 86400}}


def score(answer):
    return confidence.score([ctx()], answer, question="revenue?", now=NOW)


class UnfilledFieldsTest(unittest.TestCase):
    def test_an_answer_with_unfilled_fields_is_never_green(self):
        for answer in ("1. Document identity -- Title: Contract | Date: ? | Author: ? [#1]",
                       "| Item | Owner | Date |\n| Revenue 42 [#1] | ? | ? |",
                       "Signed by Kiss Anna [#1]\nDeadline: **?**"):
            c = score(answer)
            self.assertEqual(("amber", 84), (c["band"], c["score"]), answer)
            self.assertIn("unfilled_fields", c["degraded"])
            self.assertFalse(c["suppress"])

    def test_questions_and_complete_answers_stay_as_they_were(self):
        for answer in ("The revenue was 42 [#1].",
                       "Signed by Kiss Anna [#1]. Who approved it? The documents do not say.",
                       "Revenue: 42 [#1]"):
            c = score(answer)
            self.assertEqual("green", c["band"], answer)
            self.assertNotIn("unfilled_fields", c["components"])
            self.assertNotIn("unfilled_fields", c["degraded"])

    def test_a_lower_score_is_not_raised(self):
        c = confidence.score([dict(ctx(), score=0.3)], "Date: ? [#1]", question="revenue?",
                             now=NOW)
        self.assertLess(c["score"], 84)
        self.assertIn("unfilled_fields", c["degraded"])


class NumberGroundingTest(unittest.TestCase):
    """Figures listed one after another are figures of their own; a heading's number is
    format. A figure the answer worked out itself is still not grounded."""

    TEXT = "Shipped 2026-10-12 and 2026-10-20. PO-2618 holds 29 items, 90 days notice."

    def adherence(self, answer):
        return confidence._adherence(answer, [ctx(self.TEXT)], "dates?")

    def test_a_list_of_grounded_figures_is_grounded(self):
        for answer in ("Days: 2026-10-12, 2026-10-20 [#1].", "PO-2618: 29 items [#1].",
                       "Notice from 2026-10-12, 90 days [#1].", "2026-10-12 / 2026-10-20",
                       "### 6.2. Deadlines\nDays: 2026-10-12, 2026-10-20 [#1]."):
            self.assertEqual(self.adherence(answer), (25, []), answer)

    def test_a_figure_of_its_own_still_fails(self):
        self.assertEqual(self.adherence("Days: 2026-10-12, 2026-10-28 [#1].")[1], ["20261028"])
        self.assertEqual(self.adherence("2618: 58 items")[1], ["58"])

    def test_a_named_day_of_the_source_may_be_written_as_an_iso_date(self):
        sources = [ctx("Erdős G.: december 5-ig demó, december 20-ig ajánlat. Január 15-ig "
                       "döntenek."), dict(ctx("x"), source_path="/d/atirat_2026-11-18.docx")]
        answer = "| 2026-12-05 | demó |\n| 2026-12-20 | ajánlat |\n| 2027-01-15 | döntés |"
        # the day and the year are in the sources; 2027 is not, so that date stays ungrounded
        self.assertEqual(confidence._adherence(answer, sources, "")[1], ["20270115"])
        self.assertEqual(confidence._adherence("2026-12-06", sources, "")[1], ["20261206"])
        self.assertEqual(confidence._adherence("5. Dezember 2026: 2026-12-05",
                                               [ctx("Frist: 5. Dezember 2026")], "")[1], [])


if __name__ == "__main__":
    unittest.main()
