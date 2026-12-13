"""Small calculations checked by arithmetic (test 6, V7) and broken digit groupings (V9).

  Push-Location adapter; python -m unittest arith_check_test; Pop-Location
"""
import unittest

import arith_check

SOURCES = ["Kiss Anna: 8 óra, Nagy Béla: 6,5 óra, Tóth Ede: 4 óra. Egységár: 1 200 Ft, 3 db.",
           "ticket,perc\nT-101,45\nT-102,30\nT-105,25",
           "Hours: 1,234.5 | Stunden: 1.234,5 | Ajánlat: 2 340 000 Ft"]


def check(text):
    result = arith_check.check(text, SOURCES)
    return sorted(result.proven), sorted(result.bad)


class EquationTest(unittest.TestCase):
    def test_a_small_calculation_of_source_figures_is_proven(self):
        for text, result in (("Összesen 8 + 6,5 + 4 = 18,5 óra.", "185"),
                             ("8 óra + 6,5 óra + 4 óra = 18,5 óra", "185"),
                             ("Total 8 + 6.5 + 4 = 18.5 hours", "185"),
                             ("45 perc + 30 perc + 25 perc = 100 perc", "100"),
                             ("8 - 4 = 4 óra", "4"),
                             ("8 − 6,5 = 1,5", "15"),
                             ("(8 + 6,5 + 4) / 3 = 6,17 óra", "617"),
                             ("1 200 Ft × 3 = 3 600 Ft", "3600"),
                             ("3 x 1 200 Ft = 3 600 Ft", "3600"),
                             ("1,234.5 + 8 = 1,242.5", "12425"),
                             ("1.234,5 + 8 = 1.242,5", "12425"),
                             ("18,5 = 8 + 6,5 + 4", "185")):
            self.assertEqual(check(text), ([result], []), text)

    def test_a_result_of_an_earlier_equation_is_an_operand(self):
        self.assertEqual(check("8 + 6,5 + 4 = 18,5 óra; 18,5 × 1 200 = 22 200 Ft"),
                         (["185", "22200"], []))

    def test_a_wrong_result_is_not_proven(self):
        for text, result in (("8 + 6,5 + 4 = 19 óra", "19"), ("8 + 6,5 = 14 óra", "14"),
                             ("45 + 30 + 25 = 110 perc", "110"),
                             ("(8 + 6,5 + 4) / 3 = 7", "7")):
            self.assertEqual(check(text), ([], [result]), text)

    def test_an_operand_no_source_writes_is_not_proven(self):
        self.assertEqual(check("8 + 7 = 15"), ([], ["7"]))
        # 5 is only a digit of 6,5; 234 only a part of 2 340 000
        self.assertEqual(check("8 + 5 = 13"), ([], ["5"]))
        self.assertEqual(check("234 + 8 = 242"), ([], ["234"]))

    def test_a_count_with_its_items_listed_is_proven(self):
        self.assertEqual(check("3 ticket (T-101, T-102, T-105)"), (["3"], []))
        self.assertEqual(check("3 ticket: T-101, T-102 és T-105."), (["3"], []))
        self.assertEqual(check("3 ticket:\n- T-101\n- T-102\n- T-105"), (["3"], []))
        self.assertEqual(check("4 ticket (T-101, T-102, T-105)"), ([], []))

    def test_dates_and_plain_text_are_no_equations(self):
        for text in ("2026-12-08 - 2026-10-31 = 38 nap", "Összesen: 18 óra.",
                     "TAN-FM-19044 = 38", "lásd a 3. pontot"):
            self.assertEqual(arith_check.check(text, SOURCES).spans, [], text)


class UncheckedCalculationTest(unittest.TestCase):
    """X1 (test 8): a calculation the box cannot fully check is marked, not refused; a
    fabricated figure stays unsupported."""

    FEES = ["2. változat: a felelősség felső határa a tizenkét havi díj; havi díj 4 850 000 Ft.",
            "3. változat: a felelősség felső határa 3 havi díj; havi díj 5 140 000 Ft."]
    ANNUAL = ["2. változat: a felelősség felső határa az éves díj; havi díj 4 850 000 Ft.",
              "3. változat: a felelősség felső határa 3 havi díj; havi díj 5 140 000 Ft."]
    PRICES = ["KRT-0450: terület 19 100 m², régi egységár 312 Ft/m², új egységár 341 Ft/m²."]
    UC04 = ("12 × 4 850 000 = 58 200 000 Ft; 3 × 5 140 000 = 15 420 000 Ft; "
            "58 200 000 − 15 420 000 = 42 780 000 Ft")

    def test_a_number_word_of_a_source_is_a_source_figure(self):
        self.assertEqual(arith_check.word_values(
            ["tizenkét havi díj", "three months", "zwölf Monate", "tolv måneder",
             "huszonnégy óra", "twenty-four", "vierundzwanzig"]),
            {arith_check.Decimal(v) for v in (12, 3, 24)})
        # an article, and common words of another language, are no numbers
        self.assertEqual(arith_check.word_values(["egy ajánlat, one offer, to the fire"]), set())
        result = arith_check.check(self.UC04, self.FEES)
        self.assertEqual((result.bad, result.unchecked), ([], []))
        self.assertIn("42780000", result.proven)

    def test_a_calendar_factor_no_source_writes_is_unchecked(self):
        result = arith_check.check(self.UC04, self.ANNUAL)
        self.assertEqual(result.bad, [])
        self.assertEqual(result.unchecked, ["12"])
        # the chain's later result rests on the unchecked one
        self.assertEqual(result.unchecked_results, ["58 200 000", "42 780 000"])
        self.assertEqual(result.proven, {"15420000"})

    def test_a_step_its_line_gives_is_unchecked(self):
        result = arith_check.check("Az egységár 312-ről 341 Ft/m²-re nő; "
                                   "19 100 m² × 29 Ft = 553 900 Ft.", self.PRICES)
        self.assertEqual((result.bad, result.unchecked, result.unchecked_results),
                         ([], ["29"], ["553 900"]))
        self.assertEqual(arith_check.check("19 100 m² × (341 − 312) = 553 900 Ft",
                                           self.PRICES).proven, {"553900"})

    def test_a_fabricated_operand_or_a_wrong_result_stays_unsupported(self):
        for text, bad in (("19 100 m² × 31 Ft = 592 100 Ft", ["31"]),
                          ("19 100 m² × 290 Ft = 5 539 000 Ft", ["290"]),
                          ("19 100 m² × 29 Ft = 555 000 Ft", ["555000", "29"]),
                          ("12 × 7 = 84", ["12", "7"])):
            result = arith_check.check(text, self.PRICES)
            self.assertEqual((result.bad, result.unchecked_results), (bad, []), text)

    def test_a_figure_worked_out_in_words_is_found(self):
        self.assertEqual(arith_check.implicit(
            "Az árhatás 553 900 Ft: 19 100 m², 29 Ft/m² áremelkedés (312 → 341).",
            self.PRICES, {"553900", "29"}), [("29", "29"), ("553900", "553 900")])
        self.assertEqual(arith_check.implicit(
            "A korlát 58 200 000 Ft-ról 15 420 000 Ft-ra csökken.", self.ANNUAL,
            {"58200000", "15420000"}), [("58200000", "58 200 000"), ("15420000", "15 420 000")])
        # a figure no operation gives, and one whose terms are elsewhere, are not
        self.assertEqual(arith_check.implicit("Az árhatás 650 000 Ft.", self.PRICES,
                                              {"650000"}), [])
        self.assertEqual(arith_check.implicit("Különbség: 29 Ft.\n(312 → 341)", self.PRICES,
                                              {"29"}), [])

    def test_an_hours_times_rate_operand_of_a_sum_is_unchecked(self):
        # 41/3 (AD3, UC39): 91 000 = 6,5 óra of a log row × 14 000 Ft/óra of the fee list
        sources = ["feladat_kod: T-200; ora: 6,5; szamlazas: nem",
                   "feladat_kod: T-220; ora: 9,0; szamlazas: nem",
                   "T-200 | Eseti tanácsadás | 14 000 Ft / óra",
                   "T-220 | Pályázati elszámolás | 15 000 Ft / óra"]
        result = arith_check.check("91 000 + 135 000 = 226 000 Ft", sources)
        self.assertEqual(result.bad, [])
        self.assertEqual(result.unchecked, ["91000", "135000"])
        # a figure no source decimal and rate give stays unsupported
        self.assertEqual(arith_check.check("92 000 + 135 000 = 227 000 Ft", sources).bad,
                         ["92000", "135000"])


class DerivedFigureTest(unittest.TestCase):
    """X13 (test 8): figures the sources give without writing them are proven; a figure
    they give no way stays unsupported."""

    FEE = ["terület 24 m2, időtartam 2026-06-01 – 2026-08-29, díj 450 Ft/m2/nap",
           "Befizetés: 864 000 Ft"]
    BUDGET = ["P-2026-04: keret 3 200 000 Ft, tényleges 3 870 000 Ft"]
    LOG = ["INC-301 kiesés 120 perc; INC-305 kiesés 73 perc", "Riport: 99,8% vállalás"]
    SHEET = ["Columns: Azonosító | Kiesés (perc)\nAzonosító: INC-301; Kiesés (perc): 120\n"
             "Azonosító: INC-305; Kiesés (perc): 73\nAzonosító: INC-310; Kiesés (perc): 180"]

    def test_the_days_of_a_date_range_are_a_source_figure(self):
        result = arith_check.check("24 m² × 90 nap × 450 Ft = 972 000 Ft; befizetve "
                                   "864 000 Ft, hiány 972 000 − 864 000 = 108 000 Ft", self.FEE)
        self.assertEqual((result.bad, result.unchecked), ([], []))
        self.assertTrue({"972000", "108000"} <= result.proven)

    def test_a_percentage_of_two_checked_figures_is_proven(self):
        for text in ("3 870 000 − 3 200 000 = 670 000 Ft, ez 20,9%",
                     "3 870 000 Ft a 3 200 000 Ft keret helyett: +21 %",
                     "3 870 000 − 3 200 000 = 670 000 Ft (20,93 százalék)"):
            result = arith_check.check(text, self.BUDGET)
            self.assertEqual(result.bad, [], text)
            self.assertTrue(result.proven & {"209", "21", "2093"}, text)
        # a percentage no two figures of its line give
        result = arith_check.check("3 870 000 − 3 200 000 = 670 000 Ft, ez 25,3%", self.BUDGET)
        self.assertNotIn("253", result.proven)

    def test_a_sum_of_a_source_column_and_a_named_time_constant_are_proven(self):
        text = "193 perc kiesés; a hónap 44 640 perc, (44 640 − 193) / 44 640 = 99,57%"
        for sources in (self.LOG, self.SHEET):
            result = arith_check.check(text, sources)
            self.assertEqual((result.bad, result.unchecked), ([], []))
            self.assertTrue({"193", "44640", "9957"} <= result.proven)
        # no subset of the column, and a sum in another unit, are not
        self.assertNotIn("250", arith_check.check("250 perc kiesés", self.LOG).proven)
        self.assertNotIn("193", arith_check.check("193 Ft", self.LOG).proven)

    def test_a_time_conversion_or_day_factor_no_source_gives_is_unchecked(self):
        result = arith_check.check("193 perc; (44 640 − 193) / 44 640 = 99,57%", self.LOG)
        self.assertEqual((result.bad, result.unchecked, result.unchecked_results),
                         ([], ["44640"], ["99,57"]))
        result = arith_check.check("24 m² × 90 nap × 450 Ft = 972 000 Ft",
                                   ["terület 24 m2, díj 450 Ft/m2/nap"])
        self.assertEqual((result.bad, result.unchecked), ([], ["90"]))
        # a factor named with another unit stays a fabrication
        self.assertEqual(arith_check.check("24 m² × 90 Ft × 450 Ft = 972 000 Ft",
                                           ["terület 24 m2, díj 450 Ft/m2/nap"]).bad, ["90"])

    def test_a_total_of_checked_figures_is_proven(self):
        sources = ["többletbizonylat 500 Ft/db; adatszolgáltatás 15 000 Ft; 85 bizonylat; 4 alkalom"]
        result = arith_check.check("85 × 500 = 42 500 Ft; 4 × 15 000 = 60 000 Ft; "
                                   "összesen 102 500 Ft", sources)
        self.assertIn("102500", result.proven)
        self.assertNotIn("110000", arith_check.check(
            "85 × 500 = 42 500 Ft; 4 × 15 000 = 60 000 Ft; összesen 110 000 Ft",
            sources).proven)

    def test_a_code_before_an_equation_does_not_hide_it(self):
        result = arith_check.check("A KRT-0450 árhatása 19 100 m² × (341 − 312) = 553 900 Ft",
                                   UncheckedCalculationTest.PRICES)
        self.assertEqual((result.proven, result.bad), ({"553900"}, []))

    def test_figures_worked_out_in_words_are_found(self):
        self.assertEqual(arith_check.implicit(
            "A díj 972 000 Ft (24 m², 90 nap, 450 Ft/m²/nap).", self.FEE, {"972000"}),
            [("972000", "972 000")])
        self.assertEqual(arith_check.implicit(
            "Összesen 302 500 Ft (42 500 + 60 000 + 200 000).", ["42 500; 60 000; 200 000"],
            {"302500"}), [("302500", "302 500")])


class PercentFactorTest(unittest.TestCase):
    """X48 (test 9): 1 ± a passage percent is a source figure, written as 0,92 or
    (1 − 0,08); an equation that does not hold is listed as wrong."""

    OFFER = ["listaár 38 900 Ft/db, 420 db", "legfeljebb 8% kedvezmény",
             "díj 450 Ft/m²/nap, terület 24 m², 90 nap"]

    def run_check(self, text):
        result = arith_check.check(text, self.OFFER + ["nettó 16 338 000 Ft"])
        return sorted(result.proven), sorted(result.bad), sorted(result.wrong)

    def test_a_passage_percent_factor_is_a_source_figure(self):
        for text in ("16 338 000 × 0,92 = 15 030 960 Ft",
                     "16 338 000 × (1 − 0,08) = 15 030 960 Ft",
                     "8% [#2]: 16 338 000 × (1 − 0,08) = 15 030 960 Ft"):
            proven, bad, wrong = self.run_check(text)
            self.assertIn("15030960", proven, text)
            self.assertEqual((bad, wrong), ([], []), text)
        self.assertEqual(self.run_check("16 338 000 × 1,08 = 17 645 040 Ft"),
                         (["17645040"], [], []))

    def test_an_invented_factor_or_a_false_result_stays_unsupported(self):
        self.assertEqual(self.run_check("16 338 000 × 0,85 = 13 887 300 Ft"),
                         ([], ["085"], []))
        self.assertEqual(self.run_check("420 × 38 900 = 16 000 000 Ft"),
                         ([], ["16000000"], ["16000000"]))
        self.assertEqual(self.run_check("- 420 × 38 900 = 16 000 000 Ft"),
                         ([], ["16000000"], ["16000000"]))

    def test_emphasis_compound_units_and_time_constants_are_read(self):
        for text, proven in (("**420** × 38 900 = **16 338 000** Ft", ["16338000"]),
                             ("24 m² × 90 nap × 450 Ft/m²/nap = 972 000 Ft", ["972000"])):
            self.assertEqual(self.run_check(text), (proven, [], []), text)
        result = arith_check.check("31 × 24 × 60 = 44 640 perc", self.OFFER)
        self.assertEqual((sorted(result.proven), result.bad, sorted(result.constants)),
                         (["31", "44640"], [], ["31"]))


class GroupingTest(unittest.TestCase):
    def test_a_broken_grouping_is_unsourced_unless_a_source_writes_it_so(self):
        self.assertEqual(arith_check.unsourced_malformed("Javaslat: 2 340 00 Ft", SOURCES),
                         ["2 340 00"])
        self.assertEqual(arith_check.unsourced_malformed("2 34 000 Ft", SOURCES), ["2 34 000"])
        self.assertEqual(arith_check.unsourced_malformed("2 340 00 Ft", ["Kód: 2 340 00"]), [])

    def test_well_grouped_figures_and_lists_are_not_broken(self):
        for text in ("2 340 000 Ft", "1 234,5 óra", "1 2 3", "Q3 2 340 000 Ft", "12 500"):
            self.assertEqual(arith_check.malformed(text), [], text)

    def test_a_figure_short_of_a_digit_is_fixed_when_one_reading_holds(self):
        # test 9 (X34, UC39 Q2): "T-200 + T-220 = 226 00 Ft"
        sources = ["T-200 többlet: 100 000 Ft", "T-220 többlet: 126 000 Ft"]
        for text, fixed in (
                ("Összesen 100 000 + 126 000 = 226 00 Ft.",
                 "Összesen 100 000 + 126 000 = 226 000 Ft."),
                ("T-200 (100 000 Ft) és T-220 (126 000 Ft), összesen 226 00 Ft.",
                 "T-200 (100 000 Ft) és T-220 (126 000 Ft), összesen 226 000 Ft."),
                ("A T-200 többlete 100 00 Ft.", "A T-200 többlete 100 000 Ft."),
                ("Ajánlat: 2 340 00 Ft.", "Ajánlat: 2 340 000 Ft."),
                # 35/4: the sum named only by its items' codes (two source figures)
                ("A többlet összesen 226 00 Ft.", "A többlet összesen 226 000 Ft."),
                ("T-200 + T-220 = **226 00** Ft [#1]", "T-200 + T-220 = **226 000** Ft [#1]"),
                ("Összesen 226 00,- Ft.", "Összesen 226 000,- Ft."),
                ("Összesen 226 00 forintot tesz ki.", "Összesen 226 000 forintot tesz ki."),
                ("Összesen 226 00 [#1][#2] Ft.", "Összesen 226 000 [#1][#2] Ft.")):
            out, fixes = arith_check.fix_grouping(text, sources + SOURCES)
            self.assertEqual(out, fixed, text)
            self.assertEqual(len(fixes), 1, text)
        # a column's total: three or more figures of the answer add up to it
        table = ("| Tétel | Összeg |\n|---|---|\n| A | 40 000 Ft |\n| B | 60 000 Ft |\n"
                 "| C | 126 000 Ft |\n| Összesen | 226 00 Ft |")
        self.assertEqual(arith_check.fix_grouping(table, [])[0],
                         table.replace("226 00 Ft", "226 000 Ft"))
        # no reading, a source that writes it so, a time, no currency, a longer figure
        for text in ("A többlet összesen 227 00 Ft.", "Ár: 55 00 Ft", "Kezdés 10 20, 09 12",
                     "Összesen 1 226 00 Ft", "Kód: 2 340 00 Ft", "Fizetés 10 20 forduló"):
            self.assertEqual(arith_check.fix_grouping(text, sources + ["Kód: 2 340 00"]),
                             (text, {}), text)

    def test_a_broken_figure_left_unfixed_is_named(self):
        sources = ["T-200 többlet: 100 000 Ft", "Kód: 2 340 00"]
        self.assertEqual(arith_check.broken_figures(
            "Összesen 227 00 Ft, kód 2 340 00, rendben 2 340 000 Ft, idő 10 20.", sources),
            ["227 00"])
        self.assertEqual(arith_check.broken_figures("226 000 Ft és 1 2 3, tel. 06 1 234 5678",
                                                    sources), [])

    def test_a_phone_number_is_no_broken_figure(self):
        # 50/10: "+36 70 588 1234" was noted as "wrongly grouped figure (36 70 588)"
        for text in ("Telefon: +36 70 588 1234", "Hívjon: 36 70 588 1234.", "tel. 36 70 588",
                     "06 70 588 123", "36 70 588 1234"):
            self.assertEqual(arith_check.malformed(text), [], text)
            self.assertEqual(arith_check.broken_figures(text, []), [], text)
        self.assertEqual([f for f, _, _ in arith_check.malformed("Összeg: 2 340 00 Ft")],
                         ["2 340 00"])


class WrongEquationsTest(unittest.TestCase):
    def test_a_label_figure_opening_the_chain_is_no_side(self):
        # 40/2 (AC2, .57 UC24, the real model): "Augusztus 31 nap = 31 × 24 × 60 = 44 640
        # perc" was read as 31 = 44 640 and the answer withheld
        text = "**Augusztus 31 nap = 31 × 24 × 60 = 44 640 perc**"
        result = arith_check.check(text, ["augusztus, 31 nap"])
        self.assertEqual(result.bad, [])
        self.assertEqual(result.wrong, [])
        self.assertIn("44640", result.proven)
        self.assertEqual(arith_check.wrong_equations(text), [])
        # a first figure that is no operand of the next side, or a chain wrong after it,
        # is still a wrong calculation
        for wrong in ("500 = 200 + 250 = 450", "31 nap = 31 × 24 × 60 = 44 000 perc"):
            self.assertTrue(arith_check.check(wrong, ["200, 250, 500, 31"]).wrong, wrong)

    def test_a_calculation_that_does_not_hold_gets_its_right_value(self):
        # X51 (UC24): the sum the answer wrote was one short
        text = ("Kiesés: 118 + 51 = 168 perc. 31 × 24 × 60 = 44 640 perc. "
                "(44 640 − 168) / 44 640 = 99,62%. 12 000 × 3 = 35 000 Ft; "
                "10 / 3 = 3,33; 10 / 3 = 3,38")
        self.assertEqual(arith_check.wrong_equations(text), [
            ("118 + 51 = 168 perc", "169"), ("12 000 × 3 = 35 000 Ft", "36 000"),
            ("10 / 3 = 3,38", "3,33")])
        self.assertEqual(arith_check.wrong_equations("Nincs számítás, 2026-11-05."), [])

    def test_a_signed_result_is_checked_too(self):
        # 34/4 (UC07, temperature 0.5): the sum's sign hid the wrong total from the check
        text = ("10 780 × 29 + 8 320 × 29 = 312 620 + 241 280 = **+306 650 Ft**. "
                "Változás: 341 − 312 = +29 Ft/m².")
        self.assertEqual([correct for _, correct in arith_check.wrong_equations(text)],
                         ["553 900"])


class LeadTest(unittest.TestCase):
    # 34/4 (UC07 Q2b, the real model): the opening's figure, then a calculation against it
    ANSWER = ("## KRT-0310\n\n**A KRT-0310 cikkszám árhatása októberre: 40 000 Ft (pozitív).**\n\n"
              "1. Októberi mennyiség: 7 390 m² + 9 110 m² = **16 500 m²**\n"
              "2. Árhatás: 16 500 × (201 − 198) = 16 500 × 3 = **49 500 Ft**\n\n"
              "Tehát az árhatás **49 500 Ft**.")

    def test_a_figure_stated_before_its_calculation_gets_the_calculated_one(self):
        self.assertEqual([c[2:] for c in arith_check.lead_clashes(self.ANSWER)],
                         [("40 000", "49 500")])
        text, fixed, left = arith_check.fix_lead(self.ANSWER)
        self.assertEqual((fixed, left), ([("40 000", "49 500")], []))
        self.assertIn("októberre: 49 500 Ft (pozitív)", text)
        self.assertEqual(arith_check.lead_clashes(text), [])

    def test_a_calculation_continued_line_by_line_counts(self):
        # 34/4 (UC07 Q2, temperature 0.5): "307 580 Ft" over a calculation of three lines
        text = ("**Az árhatás októberre 307 580 Ft** [#10].\n\n"
                "Árhatás = Σ mennyiség × (októberi ár − szeptemberi ár)\n"
                " = 19 100 × (341 − 312)\n = 19 100 × 29\n = **553 900 Ft**")
        self.assertEqual([c[2:] for c in arith_check.lead_clashes(text)],
                         [("307 580", "553 900")])

    def test_among_several_results_the_one_the_opening_names_is_taken(self):
        # 34/4 (UC07 Q2, B2 r3): a check paragraph's difference came last; the opening's
        # word ("árhatása") names the calculation it meant
        text = ("**A KRT-0450 árhatása októberben: 291 000 Ft.**\n\n"
                "Árhatás = októberi mennyiség × (októberi ár − szeptemberi ár)\n\n"
                "= (10 780 + 8 320) × (341 − 312)\n\n= 19 100 × 29\n\n= **553 900 Ft**\n\n"
                "Ellenőrzés: 3 675 980 + 2 837 120 = 6 513 100 Ft. "
                "A különbség 6 513 100 − 5 740 800 = 772 300 Ft.")
        self.assertEqual([c[2:] for c in arith_check.lead_clashes(text)],
                         [("291 000", "553 900")])
        # no word to tell them apart: the guess is not replaced, it is left to a note
        unclear = text.replace("árhatása októberben", "eredménye")
        self.assertEqual([c[2:] for c in arith_check.lead_clashes(unclear)],
                         [("291 000", None)])
        self.assertEqual(arith_check.fix_lead(unclear), (unclear, [], ["291 000"]))


class FixWrongTest(unittest.TestCase):
    # 34/4 decision (UC07 Q2b, B3): still wrong after the second call, then withheld
    SOURCES = ["HVK-2026-09-0231;KRT-0310;12260;m2;198;2427480;HUF",
               "HVK-2026-10-0378;KRT-0310;7390;m2;201;1485390;HUF",
               "HVK-2026-10-0381;KRT-0310;9110;m2;201;1831110;HUF"]
    ANSWER = ("**A KRT-0310 árhatása októberben: 44 340 Ft.**\n\n"
              "- Októberi mennyiség: 7 390 m² + 9 110 m² = **16 500 m²**\n"
              "- Árhatás: 16 500 × (201 − 198) = 16 500 × 3 = **44 340 Ft**\n"
              "- A két cikk együtt: 44 340 + 10 000 = 54 340 Ft\n\n"
              "Tehát az árhatás 44 340 Ft.")

    def test_a_wrong_result_and_what_builds_on_it_get_the_computed_values(self):
        sources = self.SOURCES + ["KRT-0450 árhatás: 10 000 Ft"]
        text, fixed = arith_check.fix_wrong(self.ANSWER, sources)
        self.assertEqual(fixed, [("44 340", "49 500"), ("54 340", "59 500")])
        self.assertNotIn("44 340", text)
        self.assertIn("októberben: 49 500 Ft", text)
        self.assertIn("= 16 500 × 3 = **49 500 Ft**", text)
        self.assertIn("49 500 + 10 000 = 59 500 Ft", text)
        self.assertEqual(arith_check.wrong_equations(text), [])
        self.assertEqual(arith_check.check(text, sources).bad, [])

    def test_an_unsourced_operand_or_disagreeing_sides_leave_it_withheld(self):
        # 10 000 is in no source: the sum cannot be set right, so nothing is
        self.assertEqual(arith_check.fix_wrong(self.ANSWER, self.SOURCES),
                         (self.ANSWER, []))
        unsourced = "Árhatás: 16 600 × 3 = 44 340 Ft."
        self.assertEqual(arith_check.fix_wrong(unsourced, self.SOURCES), (unsourced, []))
        # which side is wrong is not clear
        torn = "Árhatás: 16 500 × (201 − 198) = 16 500 × 4 = 44 340 Ft."
        self.assertEqual(arith_check.fix_wrong(torn, self.SOURCES), (torn, []))
        right = "Árhatás: 16 500 × (201 − 198) = 49 500 Ft."
        self.assertEqual(arith_check.fix_wrong(right, self.SOURCES), (right, []))

    def test_a_figure_of_the_sources_or_of_the_answer_stays(self):
        # the opening's own total, a figure the passage gives, or no unit to compare
        self.assertEqual(arith_check.lead_clashes(self.ANSWER, ["Keret: 40 000 Ft"]), [])
        self.assertEqual(arith_check.lead_clashes(
            self.ANSWER + " A keret 40 000 Ft."), [])
        self.assertEqual(arith_check.lead_clashes(
            "A szerződés díja 4 850 000 Ft havonta.\n\n12 × 4 850 000 Ft = 58 200 000 Ft"), [])
        self.assertEqual(arith_check.lead_clashes(
            "Az árhatás 40 000.\n\n16 500 × 3 = 49 500 Ft"), [])


if __name__ == "__main__":
    unittest.main()
