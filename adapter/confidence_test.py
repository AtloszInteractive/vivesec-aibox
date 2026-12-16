"""Confidence bands for answers with fields left unfilled ('?').

  Push-Location adapter; python -m unittest confidence_test; Pop-Location
"""
import json
import os
import time
import unittest

import confidence

NOW = time.time()


def ctx(text="Revenue was 42. The contract was signed by Kiss Anna."):
    return {"score": 0.9, "source_path": "/d/f/a.txt", "text": text,
            "metadata": {"mtime": NOW - 86400}}


def score(answer):
    return confidence.score([ctx()], answer, question="revenue?", now=NOW)


_REAL = {}


def real_answer(key):
    """A raw answer of the real model with its passages (testdata/ac2_real_answers.json)."""
    if not _REAL:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ac2_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            _REAL.update(json.load(handle))
    case = _REAL[key]
    return dict(case, contexts=[dict(ctx(c["text"]), source_path=c["source_path"])
                                for c in case["contexts"]])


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

    def test_a_day_first_date_is_the_sources_date_reformatted(self):
        # AL12 (test 22): a German answer wrote "20.01.2027" for "2027-01-20" and
        # "24.11.2026" for "24 November 2026", and was withheld
        sources = [ctx("due_date: 2027-01-20; alarms between 2026-11-18 and 2026-11-25"),
                   ctx("Date received: 24 November 2026")]
        answer = "Frist 20.01.2027; Eingang 24.11.2026; Alarme 18.11.–25.11.2026"
        self.assertEqual(confidence._adherence(answer, sources, "")[1], [])
        # another day, a day of another year, a clause number without a year stay ungrounded
        self.assertEqual(confidence._adherence("Frist 21.01.2027", sources, "")[1],
                         ["21012027"])
        self.assertEqual(confidence._adherence("Eingang 24.11.2025", sources, "")[1],
                         ["24112025"])
        self.assertEqual(confidence._adherence("Ziffer 18.11. gilt", sources, "")[1], ["1811"])

    def test_the_fields_of_a_csv_row_are_figures_of_their_own(self):
        # Q10: the row's dates ran together into one digit string, and a day count
        # worked out by the model passed as a part of it.
        row = [ctx("TAN-FM-18213,CellPower GmbH,2025-11-20,2026-11-20,38")]
        self.assertEqual(confidence._adherence("2038-ig érvényes [#1].", row, "")[1], ["2038"])
        self.assertEqual(confidence._adherence(
            "Érvényes: 2025-11-20 – 2026-11-20, 38 nap [#1].", row, "")[1], [])
        for text, answer in (("1,234,567.5 Ft", "1 234 567 Ft"), ("4 850,50 Ft", "4 850,5 Ft"),
                             ("12,5%", "12,5%"), ("1.234,56", "1234")):
            self.assertEqual(confidence._adherence(answer, [ctx(text)], "")[1], [], text)


class DayCountTest(unittest.TestCase):
    """Test 6, V1: "1090 nap" (right: 38) passed because it stood in the full review's
    own per-file answer, which is model text; a right count was not provable at all."""

    REVIEW = {"score": 1.0, "source_path": "/d/uc03/UC03__beszallitoi_minositesek.csv",
              "origin": "review",
              "text": "A fájl válasza: a Fürjes minősítése 1090 nappal az audit előtt járt "
                      "le.\n- lejárat \"TAN-FM-19044,Fürjes Műanyagtechnika Kft.,2023-10-19,"
                      "2026-10-31\"",
              "evidence": "TAN-FM-19044,Fürjes Műanyagtechnika Kft.,2023-10-19,2026-10-31"}
    AUDIT = ctx("Auditellenőrző lista. Audit napja: 2026-12-08")

    def test_a_day_count_only_the_model_s_reading_holds_is_suppressed(self):
        c = confidence.score([self.REVIEW], "1090 nappal az audit napja előtt járt le [#1].",
                             question="Hány nappal az audit napja előtt járt le?", now=NOW)
        self.assertTrue(c["suppress"])
        self.assertEqual(c["components"]["context_adherence"]["ungrounded"], ["1090"])

    def test_a_day_count_its_dates_prove_is_grounded(self):
        answer = ("A minősítés 2026-10-31-én járt le [#1], az audit napja 2026-12-08 [#2]: "
                  "38 nappal előtte.")
        c = confidence.score([self.REVIEW, self.AUDIT], answer, question="Hány nappal?",
                             now=NOW)
        self.assertFalse(c["suppress"])
        self.assertEqual(confidence._adherence(answer, [self.REVIEW, self.AUDIT], "")[1], [])


class CalculationTest(unittest.TestCase):
    """Test 6, V7: a small calculation written out as an equation of source figures is
    recomputed; V9: a figure with a broken grouping is not a part of the source's."""

    HOURS = ctx("Kiss Anna: 8 óra; Nagy Béla: 6,5 óra; Tóth Ede: 4 óra")

    def test_a_written_out_sum_of_source_figures_is_grounded(self):
        c = confidence.score([self.HOURS], "Összesen 8 + 6,5 + 4 = 18,5 óra [#1].",
                             question="Hány óra összesen?", now=NOW)
        self.assertFalse(c["suppress"])
        self.assertEqual(c["components"]["context_adherence"]["points"], 25)

    def test_a_wrong_sum_or_an_unsourced_operand_is_suppressed(self):
        for answer, bad in (("Összesen 8 + 6,5 + 4 = 19 óra [#1].", ["19"]),
                            ("Összesen 8 + 6,5 + 5 = 19,5 óra [#1].", ["5"]),
                            ("Összesen 8 - 4 = 3 óra [#1].", ["3"])):
            c = confidence.score([self.HOURS], answer, question="Hány óra?", now=NOW)
            self.assertTrue(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"]["ungrounded"], bad, answer)

    def test_a_broken_grouping_is_not_grounded(self):
        offer = [ctx("Javasolt keret: 2 340 000 Ft")]
        self.assertEqual(confidence._adherence("Keret: 2 340 00 Ft [#1].", offer, "")[1],
                         ["234000"])
        self.assertEqual(confidence._adherence("Keret: 2 340 000 Ft [#1].", offer, "")[1], [])
        self.assertEqual(confidence._adherence("Kód: 2 340 00 [#1].",
                                               [ctx("Kód: 2 340 00")], "")[1], [])


class UncheckedCalculationTest(unittest.TestCase):
    """X1 (test 8): UC04 Q2 and UC07 Q2 got the defensive reply because one figure of a
    short answer was a step of a calculation the box could not check. Such an answer
    stays, marked (amber, a note); a fabricated figure still replaces it."""

    ANNUAL = [ctx("2. változat: a felelősség felső határa az éves díj; havi díj 4 850 000 Ft."),
              ctx("3. változat: a felelősség felső határa 3 havi díj; havi díj 5 140 000 Ft.")]
    PRICES = [ctx("KRT-0450: terület 19 100 m², régi egységár 312 Ft/m², új egységár 341 Ft/m².")]

    def score(self, contexts, answer):
        return confidence.score(contexts, answer, question="Mennyi?", now=NOW)

    def test_the_uc04_and_uc07_answers_are_marked_not_suppressed(self):
        for contexts, answer, figures in (
                (self.ANNUAL, "2. változat: 12 × 4 850 000 = 58 200 000 Ft [#1]; 3. változat: "
                              "3 × 5 140 000 = 15 420 000 Ft [#2]. Csökkenés: 58 200 000 − "
                              "15 420 000 = 42 780 000 Ft.", ["58 200 000", "42 780 000"]),
                (self.ANNUAL, "A korlát 58 200 000 Ft-ról 15 420 000 Ft-ra csökken [#1][#2].",
                 ["58 200 000", "15 420 000"]),
                (self.PRICES, "Az árhatás 553 900 Ft: 19 100 m², 29 Ft/m² áremelkedés "
                              "(312 → 341) [#1].", ["29", "553 900"]),
                (self.PRICES, "Árhatás: 19 100 m² × 29 Ft = 553 900 Ft [#1] (312 → 341 Ft/m²).",
                 ["29", "553 900"])):
            c = self.score(contexts, answer)
            self.assertFalse(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"]["points"], 10, answer)
            self.assertEqual(confidence.unchecked_figures(c["components"]), figures, answer)
            self.assertEqual(c["band"], confidence.AMBER, answer)
            self.assertIn("unchecked_calculation", c["degraded"])

    def test_a_checked_calculation_is_not_marked(self):
        c = self.score(self.PRICES, "Árhatás: 19 100 m² × (341 − 312) = 553 900 Ft [#1].")
        self.assertEqual(c["components"]["context_adherence"], {"points": 25, "max": 25})
        self.assertEqual(confidence.unchecked_figures(c["components"]), [])

    def test_a_fabricated_figure_is_still_suppressed(self):
        for answer, bad in (("Árhatás: 650 000 Ft [#1].", ["650000"]),
                            ("Árhatás: 19 100 m² × 31 Ft = 592 100 Ft [#1].", ["31"]),
                            ("Árhatás: 19 100 m² × 29 Ft = 555 000 Ft [#1].", ["29", "555000"])):
            c = self.score(self.PRICES, answer)
            self.assertTrue(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"]["ungrounded"], bad, answer)

    def test_the_note_and_the_defensive_reply_in_four_languages(self):
        for lang, start, end in (
                ("Hungarian", "A válasz számolt értékét (553 900)", "„Futtatás feladatként” gombot."),
                ("English", "The box could not check", "use the 'Run as task' button."),
                ("Danish", "Boksen kunne ikke", "kontrolleret beregning."),
                ("German", "Die Box konnte", "„Als Aufgabe ausführen“.")):
            note = confidence.calculation_note(lang, ["553 900"], {
                "Hungarian": "Futtatás feladatként", "English": "Run as task",
                "Danish": "Kør som opgave", "German": "Als Aufgabe ausführen"}[lang])
            self.assertTrue(note.startswith(start) and note.endswith(end), note)
            self.assertNotIn("feladat", confidence.calculation_note(lang, ["1"]).lower())
            refusal = confidence.standard_refusal(lang)
            for label in ("Rendszerüzenet", "System message", "Systembesked", "Systemmeldung"):
                self.assertNotIn(label, refusal)
class DerivedFigureScoreTest(unittest.TestCase):
    """X13 (test 8): UC13, UC15, UC24 Q2 got the defensive reply: a day count of a date
    range, a percentage, a sum of a log's minutes and the minutes of a month are no
    fabrications. A figure the sources give no way still replaces a short answer."""

    FEE = [ctx("KH-2026/0412: terület 24 m2, időtartam 2026-06-01 – 2026-08-29, "
               "díj 450 Ft/m2/nap"), ctx("Befizetés: 864 000 Ft")]
    BUDGET = [ctx("P-2026-04 hűtőkamra-csere: keret 3 200 000 Ft, tényleges 3 870 000 Ft; "
                  "D-2026-112 jóváhagyta")]
    LOG = [ctx("Augusztus: INC-301 kiesés 120 perc; INC-305 kiesés 73 perc"),
           ctx("Havi SLA-riport: rendelkezésre állás 99,92%; vállalás 99,8%")]

    def score(self, contexts, answer):
        return confidence.score(contexts, answer, question="Mennyi?", now=NOW)

    def test_the_test_8_answers_are_checked(self):
        for contexts, answer in (
                (self.FEE, "A díj 24 m² × 90 nap × 450 Ft = 972 000 Ft [#1]. Befizetve "
                           "864 000 Ft [#2], a hiány 972 000 − 864 000 = 108 000 Ft."),
                (self.BUDGET, "A túllépés 3 870 000 − 3 200 000 = 670 000 Ft [#1], ez 20,9% "
                              "[#1]; a D-2026-112 jóváhagyta."),
                (self.LOG, "193 perc kiesés [#1]; a hónap 44 640 perc, (44 640 − 193) / "
                           "44 640 = 99,57%, a 99,8% nem teljesül; a riport 99,92%-a nem "
                           "igazolt [#2].")):
            c = self.score(contexts, answer)
            self.assertFalse(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"], {"points": 25, "max": 25},
                             answer)

    def test_an_unchecked_step_is_marked_not_suppressed(self):
        for contexts, answer, figures in (
                (self.LOG, "193 perc kiesés [#1]; (44 640 − 193) / 44 640 = 99,57%.",
                 ["99,57"]),
                ([ctx("terület 24 m2, díj 450 Ft/m2/nap")],
                 "A díj 24 m² × 90 nap × 450 Ft = 972 000 Ft [#1].", ["972 000"])):
            c = self.score(contexts, answer)
            self.assertFalse(c["suppress"], answer)
            self.assertEqual(confidence.unchecked_figures(c["components"]), figures, answer)
            self.assertEqual(c["band"], confidence.AMBER, answer)

    def test_the_result_put_first_is_marked_with_its_calculation(self):
        # 39/3 (AB3, .56 retest, UC24): the result first, its calculation under it, was
        # withheld ("99,57%" above the equation read as a fabricated figure)
        for answer, unchecked in (
                ("Augusztusban a rendelkezésre állás 99,57%, a 99,8%-os vállalás nem "
                 "teljesült.\n\nSzámolás: 120 + 73 = 193 perc kiesés [#1]; "
                 "(44 640 − 193) / 44 640 = 99,57%. A riport 99,92%-ot közöl [#2].",
                 ["44640", "9957"]),
                ("Augusztus 31 napos, azaz 44 640 perces hónap; a kiesés 193 perc [#1].",
                 ["31"])):
            c = self.score(self.LOG, answer)
            self.assertFalse(c["suppress"], answer)
            adherence = c["components"]["context_adherence"]
            self.assertEqual((adherence["points"], adherence["unchecked"]), (10, unchecked),
                             answer)
            self.assertNotIn("ungrounded", adherence, answer)
        # a result put first that no calculation of the answer gives is still withheld
        c = self.score(self.LOG, "Augusztusban 31 napos hónapban 99,61% [#2].")
        self.assertTrue(c["suppress"])
        self.assertEqual(c["components"]["context_adherence"]["ungrounded"], ["31", "9961"])

    def test_a_figure_the_sources_give_no_way_is_still_suppressed(self):
        for contexts, answer, bad in (
                (self.LOG, "A rendelkezésre állás 99,95% [#2].", ["9995"]),
                (self.LOG, "Augusztusban 250 perc kiesés [#1].", ["250"]),
                (self.BUDGET, "A túllépés 3 870 000 − 3 200 000 = 670 000 Ft, ez 25,3% [#1].",
                 ["253"])):
            c = self.score(contexts, answer)
            self.assertTrue(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"]["ungrounded"], bad, answer)


class PercentFactorScoreTest(unittest.TestCase):
    """X48 (test 9, UC19 Q2): 16 338 000 × 0,92 = 15 030 960 with the 8% of a passage was
    withheld ("092" read as a figure, the factor 1 − 8% not derivable); a factor or result
    the passages give no way still is."""

    OFFER = [ctx("Ajánlatkérés: 420 db LX-HB150; listaár 38 900 Ft/db"),
             ctx("KSZ-02: értékesítői hatáskörben legfeljebb 8% kedvezmény adható")]

    def score(self, contexts, answer):
        return confidence.score(contexts, answer, question="Mennyi?", now=NOW)

    def test_a_passage_percent_applied_to_an_amount_is_checked(self):
        for answer in (
                "420 × 38 900 = 16 338 000 Ft [#1]; 8% kedvezménnyel [#2]: "
                "16 338 000 × 0,92 = 15 030 960 Ft.",
                "Listaáron 420 × 38 900 = 16 338 000 Ft [#1], kedvezménnyel 16 338 000 × "
                "(1 − 0,08) = 15 030 960 Ft [#2].",
                "Listaáron 420 × 38 900 = **16 338 000 Ft** [#1], a 8%-os kedvezménnyel [#2] "
                "16 338 000 × 0,92 = **15 030 960 Ft**.",
                "- 420 db × 38 900 Ft = 16 338 000 Ft [#1]\n"
                "- 8% [#2]: 16 338 000 × (1 − 0,08) = 15 030 960 Ft"):
            c = self.score(self.OFFER, answer)
            self.assertFalse(c["suppress"], answer)
            self.assertEqual(c["components"]["context_adherence"], {"points": 25, "max": 25},
                             answer)
        # the calculation only named, not written out: marked, not withheld
        c = self.score(self.OFFER, "Listaáron **16 338 000 Ft** (420 × 38 900) [#1], a 8%-os "
                                   "kedvezménnyel [#2] **15 030 960 Ft** (16 338 000 × 0,92).")
        self.assertFalse(c["suppress"])
        self.assertEqual(c["components"]["context_adherence"]["points"], 10)

    def test_a_wrong_result_or_an_invented_factor_is_still_suppressed(self):
        for answer, bad in (
                ("420 × 38 900 = 16 338 000 Ft [#1]; 8% [#2]: 16 338 000 × 0,92 = "
                 "15 130 960 Ft.", "15130960"),
                ("420 × 38 900 = 16 338 000 Ft [#1]; kedvezménnyel 16 338 000 × 0,85 = "
                 "13 887 300 Ft [#2].", "085")):
            c = self.score(self.OFFER, answer)
            self.assertTrue(c["suppress"], answer)
            self.assertIn(bad, c["components"]["context_adherence"]["ungrounded"], answer)

    def test_a_wrong_listed_equation_suppresses_a_long_answer(self):
        # UC07 (.50): "- 19 100 × 29 = 309 400 Ft" under a bullet was not read at all
        prices = [ctx("KRT-0450: terület 19 100 m², régi egységár 312 Ft/m², új egységár "
                      "341 Ft/m².")]
        c = self.score(prices, "Árhatás [#1]:\n- egységár 312 → 341 Ft/m²\n"
                               "- 19 100 × 29 = 309 400 Ft")
        self.assertTrue(c["suppress"])
        self.assertIn("309400", c["components"]["context_adherence"]["ungrounded"])

    def test_the_minutes_of_a_31_day_month_are_checked(self):
        # UC24 (.50): "augusztus 31 napos" read as an unsupported date figure
        log = DerivedFigureScoreTest.LOG
        c = self.score(log, "120 + 73 = 193 perc kiesés [#1]. Augusztus 31 napos: "
                            "31 × 24 × 60 = 44 640 perc; (44 640 − 193) / 44 640 = 99,57%, "
                            "a 99,8% vállalás [#2] nem teljesül.")
        self.assertFalse(c["suppress"])
        self.assertEqual(c["components"]["context_adherence"], {"points": 25, "max": 25})


class WithheldTest(unittest.TestCase):
    """40/2 (AC2, .57 UC24/UC39): a withheld answer leaves a short explanation and the task
    suggestion, never the source rows (X48 gave them, the report's wrong 99,92% among
    them, read as the answer)."""

    FEE = [ctx("KH-2026/0412 kérelem\nTerület: 24 m², időszak: 90 nap.\n"
               "Díjtétel: 450 Ft/m²/nap.\nMegjegyzés: nincs."),
           ctx("Befizetés: 864 000 Ft (2026-05-20)")]
    ANSWER = ("A díj 24 m² × 90 nap × 450 Ft = 1 134 000 Ft [#1]; befizetve 864 000 Ft "
              "[#2], különbözet 270 000 Ft.")

    def test_an_explanation_and_the_task_suggestion_in_four_languages(self):
        for lang, head, task in (("Hungarian", "A válasz egyes számait", "feladatként"),
                                 ("English", "The box could", "as a task"),
                                 ("Danish", "Boksen kunne", "som en opgave"),
                                 ("German", "Die Box konnte", "als Aufgabe")):
            text = confidence.withheld(lang, self.ANSWER, self.FEE, ["1134000", "270000"])
            self.assertTrue(text.startswith(head), text)
            self.assertIn(task, text)
            for raw in ("864 000", "450", "Befizetés", "[#", "\n- ", "1 134 000"):
                self.assertNotIn(raw, text)
        text = confidence.withheld("Hungarian", self.ANSWER, self.FEE, ["1134000"],
                                   "Futtatás feladatként")
        self.assertTrue(text.endswith("használja a „Futtatás feladatként” gombot."), text)

    def test_no_source_row_of_the_real_uc24_answer(self):
        case = real_answer("UC24_Q2")
        text = confidence.withheld("Hungarian", case["answer"], case["contexts"], ["44640"],
                                   "Futtatás feladatként")
        self.assertNotIn("99,92", text)
        self.assertNotIn("INC-2026", text)
        self.assertEqual(text.count("\n"), 0)


class RealAnswerTest(unittest.TestCase):
    """40/2 (AC2): raw answers of the real model (.57, x402 measurement) with the passages
    it was given (testdata/ac2_real_answers.json)."""

    def test_uc24_month_minutes_with_its_label_figure_are_not_withheld(self):
        # "**Augusztus 31 nap = 31 × 24 × 60 = 44 640 perc**": the label's 31 was read as
        # a side of the chain, 31 ≠ 44 640, the answer withheld (.57, 3/3 at the tester)
        case = real_answer("UC24_Q2")
        self.assertIn("Augusztus 31 nap = 31 × 24 × 60 = 44 640 perc", case["answer"])
        c = confidence.score(case["contexts"], case["answer"], question=case["question"],
                             now=NOW)
        self.assertFalse(c["suppress"], c["components"]["context_adherence"])
        self.assertEqual(c["components"]["context_adherence"], {"points": 25, "max": 25})


class LegalTextTest(unittest.TestCase):
    """AK12 (test 21, knowledge pack K18): a NIS2 text question was answered "no answer with
    unchecked figures": "NIS2 23. cikke" read as 223, "24/72 órás" as 2472, and the source's
    "huszonnégy órán belül" did not back "24 órán belül"."""

    NIS2 = ctx("Az (EU) 2022/2555 irányelv 2023. január 16-án lépett hatályba. Bejelentés "
               "jelentős incidensnél (23. cikk): korai figyelmeztetés huszonnégy órán belül, "
               "incidensbejelentés hetvenkét órán belül, zárójelentés egy hónapon belül. "
               "Bírság: legfeljebb 10 000 000 EUR vagy a világszintű éves forgalom 2 %-a. "
               "A vezetők személyesen felelősek (20. cikk).")
    PRODUCT = ctx("A ViVeSec Box a NIS2 technikai kontrolljait támogatja: immutable mentés, "
                  "auditnapló, titkosítás. A bejelentés a szervezet feladata.")
    QUESTION = "Mit mondjunk az ügyfélnek a NIS2 bejelentési kötelezettségéről?"
    # the shape of the real answer of the model (.161, qwen4:35b-a3b, 2026-12-14)
    ANSWER = ("## A NIS2 bejelentési kötelezettsége\n\n"
              "A NIS2 23. cikke három lépésben ír elő bejelentést [#1]:\n\n"
              "| Lépés | Határidő |\n|---|---|\n"
              "| Korai figyelmeztetés | 24 órán belül |\n"
              "| Incidensbejelentés | 72 órán belül |\n"
              "| Zárójelentés | 1 hónapon belül |\n\n"
              "A bírság legfeljebb 10 000 000 EUR vagy a forgalom 2%-a [#1]. A vezetők "
              "személyesen felelősek (20. cikk) [#1].\n\n"
              "A ViVeSec Box a NIS2 21. cikkének technikai kontrolljait támogatja [#2], de a "
              "24/72 órás/1 hós határidők betartása a szervezet feladata [#2].")

    def adherence(self, answer, contexts, question=None):
        c = confidence.score(contexts, answer, question=question or self.QUESTION, now=NOW)
        return c, c["components"]["context_adherence"]

    def test_the_real_answer_is_grounded(self):
        c, comp = self.adherence(self.ANSWER, [self.NIS2, self.PRODUCT])
        self.assertFalse(c["suppress"], comp)
        self.assertEqual({"points": 25, "max": 25}, comp)

    def test_a_figure_in_another_form_of_the_source_is_grounded(self):
        for answer in ("Az irányelv 2023-01-16-án lépett hatályba [#1].",
                       "A korai figyelmeztetés huszonnégy, a bejelentés 72 órán belül jár [#1].",
                       "A bírság legfeljebb 10 000 000 euró, vagyis 10 millió euró [#1].",
                       "Az (EU) 2022/2555 irányelv (NIS2) [#1] a forgalom 2 %-áig bírságol."):
            c, comp = self.adherence(answer, [self.NIS2])
            self.assertEqual({"points": 25, "max": 25}, comp, answer)

    def test_an_identifier_of_a_legal_act_or_article_is_no_quantity(self):
        # none of these identifiers is in the passage
        for answer in ("A bejelentést a NIS2 23. cikkének (4) bekezdése írja elő [#1].",
                       "Lásd az irányelv 34. cikkét és a 2023. évi XXIII. törvényt [#1].",
                       "Article 21(2)(d) and Art. 23 of Directive (EU) 2022/2555 apply [#1].",
                       "Az ISO/IEC 27001:2022 A.8.13 kontrollja és a GDPR 32. cikk [#1].",
                       "A 2016/679/EU rendelet és az (EU) 2019/881 rendelet [#1]."):
            c, comp = self.adherence(answer, [self.NIS2])
            self.assertFalse(c["suppress"], (answer, comp))
            self.assertNotIn("ungrounded", comp, answer)

    def test_digits_of_a_code_or_a_short_pair_stay_apart(self):
        self.assertEqual({"2", "23"}, confidence._numbers("NIS2 23. cikk"))
        self.assertEqual({"24", "72", "1"}, confidence._numbers("24/72 órás/1 hós"))
        self.assertEqual({"20222555"}, confidence._numbers("2022/2555"))
        self.assertEqual({"20261012"}, confidence._numbers("2026/10/12"))

    def test_a_fabricated_figure_is_still_caught(self):
        for answer in ("Bejelentés 48 órán belül [#1].",
                       "A bírság legfeljebb 15 000 000 EUR [#1].",
                       "A bírság a forgalom 9 %-a [#1]."):
            c, comp = self.adherence(answer, [self.NIS2])
            self.assertTrue(c["suppress"], answer)


class PruneTest(unittest.TestCase):
    """AK12: an unbacked figure in the answer of a text question costs its sentence, not the
    whole answer; a fabricated amount, a question about figures and a wrong calculation
    still withhold it all."""

    SOURCE = ctx("A NIS2 (EU) 2022/2555 irányelv. Bejelentés: korai figyelmeztetés huszonnégy "
                 "órán belül. A ViVeSec Box auditnaplót és immutable mentést ad. A licenc "
                 "éves díja 120 000 Ft.")
    QUESTION = "Mit mondjunk az ügyfélnek a NIS2 bejelentési kötelezettségéről?"
    ANSWER = ("## Bejelentés\n\n"
              "A korai figyelmeztetés 24 órán belül jár [#1]. A teljes bejelentés 72 órán "
              "belül esedékes. A ViVeSec Box auditnaplót és immutable mentést ad [#1].\n\n"
              "| Lépés | Határidő |\n|---|---|\n"
              "| Korai figyelmeztetés | 24 órán belül |\n"
              "| Teljes bejelentés | 72 órán belül |\n\n"
              "- A bejelentés a szervezet feladata [#1].")

    def test_only_the_sentences_with_unbacked_figures_go(self):
        c = confidence.score([self.SOURCE], self.ANSWER, question=self.QUESTION, now=NOW)
        self.assertTrue(c["suppress"])
        text, removed = confidence.prune(self.ANSWER, [self.SOURCE], self.QUESTION)
        self.assertEqual(2, removed)
        self.assertNotIn("72", text)
        self.assertNotIn("Teljes bejelentés", text)
        for kept in ("A korai figyelmeztetés 24 órán belül jár [#1].",
                     "A ViVeSec Box auditnaplót és immutable mentést ad [#1].",
                     "| Korai figyelmeztetés | 24 órán belül |",
                     "- A bejelentés a szervezet feladata [#1]."):
            self.assertIn(kept, text)
        c = confidence.score([self.SOURCE], text, question=self.QUESTION, now=NOW)
        self.assertFalse(c["suppress"])
        self.assertNotIn("ungrounded", c["components"]["context_adherence"])

    def test_the_note_in_four_languages(self):
        for lang, head in (("Hungarian", "A válaszból kimaradt 2 mondat"),
                           ("English", "Sentences left out of this answer: 2."),
                           ("Danish", "Sætninger udeladt af svaret: 2."),
                           ("German", "Aus der Antwort weggelassene Sätze: 2.")):
            self.assertTrue(confidence.pruned_note(lang, 2).startswith(head), lang)

    def test_a_fabricated_amount_withholds_the_whole_answer(self):
        for answer in (self.ANSWER + "\n\nA bevezetés díja 450 000 Ft.",
                       "A licenc ára 99 000 EUR [#1]. A ViVeSec Box auditnaplót ad [#1]. "
                       "A NIS2 bejelentést ír elő [#1]. A mentés immutable [#1].",
                       "A korai figyelmeztetés 24 órán belül jár [#1]. Díj: $ 1 500."):
            self.assertTrue(confidence.score([self.SOURCE], answer, question=self.QUESTION,
                                             now=NOW)["suppress"], answer)
            self.assertIsNone(confidence.prune(answer, [self.SOURCE], self.QUESTION), answer)

    def test_a_question_about_figures_withholds_the_whole_answer(self):
        for question in ("Mennyi a licenc éves díja?", "Hány órán belül kell bejelenteni?",
                         "What does the licence cost?", "Was kostet die Lizenz?",
                         "Számold ki a 2026-os költséget!"):
            self.assertIsNone(confidence.prune(self.ANSWER, [self.SOURCE], question), question)

    def test_a_wrong_calculation_withholds_the_whole_answer(self):
        answer = ("A ViVeSec Box auditnaplót és immutable mentést ad [#1]. A bejelentés a "
                  "szervezet feladata [#1]. Két év díja 120 000 + 120 000 = 250 000 Ft [#1].")
        self.assertIsNone(confidence.prune(answer, [self.SOURCE], self.QUESTION))

    def test_too_little_left_withholds_the_whole_answer(self):
        answer = ("A teljes bejelentés 72 órán belül esedékes, a zárójelentés 30 napon belül, "
                  "a hatóság 14 napon belül válaszol. Lásd [#1].")
        self.assertIsNone(confidence.prune(answer, [self.SOURCE], self.QUESTION))

    def test_a_grounded_answer_is_not_pruned(self):
        answer = "A korai figyelmeztetés 24 órán belül jár [#1]."
        self.assertIsNone(confidence.prune(answer, [self.SOURCE], self.QUESTION))


class SourceFormsTest(unittest.TestCase):
    """AL3 (test 22, pack v3 K08, K19): a short answer to a count or margin question wrote the
    source's figures in another form and was withheld whole."""

    SOURCE = {"text": "Az AI Box egyszerre 25–30 aktív kérdezőt szolgál ki. Fiókok: legfeljebb "
                      "1\u00a0500. Árrés a hardveren 18 – 22%, a licencen 30%. Listaár: 1,2 M "
                      "Ft, az Üzleti 2,4 millió Ft, a licenc 480 ezer Ft. Partnerek: több mint "
                      "2 ezer felhasználó. Hossz: 5 m.",
              "source_path": "/d/pack/kapacitas.md", "score": 0.66}

    def check(self, answer, question):
        return confidence.score([self.SOURCE], answer, question=question, now=NOW)

    def test_the_sources_figures_in_another_form_are_backed(self):
        for question, answer in (
                ("Hány felhasználó használhatja egyszerre?",
                 "Egyszerre 25-30 kérdező [#1], legfeljebb 1 500 fiók [#1], több mint 2000 "
                 "felhasználó [#1]."),
                ("Mekkora árrést kap a viszonteladó?",
                 "A hardveren 18-22 %, a licencen 30 % [#1]. Listaár 1 200 000 Ft [#1]."),
                ("What does a reseller earn and pay?",
                 "18-22% on hardware [#1]; HUF 2,400,000 and HUF 480,000 a year [#1].")):
            result = self.check(answer, question)
            self.assertFalse(result["suppress"], answer)
            self.assertNotIn("ungrounded", result["components"]["context_adherence"], answer)

    def test_a_figure_the_sources_do_not_write_is_still_withheld(self):
        for question, answer in (
                ("Mekkora árrést kap a viszonteladó?", "A hardveren 18-25 % [#1]."),
                ("Mennyi a licenc?", "A licenc 490 000 Ft [#1]."),
                ("Mennyi a listaár?", "A listaár 1 300 000 Ft [#1]."),
                ("How long is it?", "It is 5 000 000 long [#1].")):
            self.assertTrue(self.check(answer, question)["suppress"], answer)


if __name__ == "__main__":
    unittest.main()
