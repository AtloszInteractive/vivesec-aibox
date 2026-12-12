import unittest

import period_checks
import task_report as tr
from tablestore import TableStore

HEADER_A = ["Vevőkörzet", "Megrendelő", "2022 évérték", "2022 azonos időszak", "2023 évérték",
            "2023/2022 évérték arány"]
HEADER_COM = ["Vevőkörzet", "Megrendelő", "Tárgyév (2023.01.01-2023.12.03)",
              "Előző év teljes (2022)", "Előző év azonos időszak (2022.01.01-2022.12.03)"]


class FindingsTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("bramac", HEADER_A,
                        [["BUDAPEST", "M1", 100, 90, 60, 66.7], ["PEST", "M2", 200, 180, 150, 83.3],
                         ["Összeredmény", None, 300, 270, 210, 77.8]], summaries=True,
                        source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "Bramac"})
        self.store.load("com", HEADER_COM,
                        [["BUDAPEST", "M3", 40, 50, 45], ["PEST", "M4", 20, 30, 25],
                         ["Összeredmény", None, 60, 80, 75]], summaries=True,
                        source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "COM"})

    def check(self, columns, rows):
        return period_checks.findings(self.store, [{"name": "Lapok", "columns": columns,
                                                    "rows": rows}])

    def test_the_sheets_total_rows_hold_their_periods(self):
        found = {sheet["sheet"]: sheet["figures"]
                 for sheet in period_checks.sheet_totals(self.store)}
        self.assertEqual(found["COM"], {("current", 2023): 60, ("full", 2022): 80,
                                        ("same", 2022): 75})
        self.assertEqual(found["Bramac"][("same", 2022)], 270)

    def test_right_rows_and_rows_of_a_region_pass(self):
        self.assertEqual(self.check(
            ["Lap", "2022 azonos időszak", "2023", "Változás %"],
            [["Bramac", 270, 210, -22.22], ["COM", 75, 60, -20.0],
             ["Összesen", 345, 270, -21.74]]), [])
        self.assertEqual(self.check(["Lap", "Vevőkörzet", "2023", "Változás %"],
                                    [["Bramac", "BUDAPEST", 60, -40.0]]), [])

    def test_a_change_against_the_full_year_is_found(self):
        found = self.check(["Lap", "2023", "2022 évérték", "Változás %"],
                           [["Bramac", 210, 300, -0.3], ["COM", 60, 80, -25.0]])
        self.assertEqual([item["kind"] for item in found], ["base"])
        self.assertEqual(found[0]["items"], [
            "Bramac, Változás %: -0.3 against the full year 2022 (against its same period: "
            "-0.2222)",
            "COM, Változás %: -25 against the full year 2022 (against its same period: -20)"])

    def test_figures_the_total_row_does_not_hold_are_found(self):
        # .60: COM 2022 = 2023 = 979 523 008
        found = self.check(["Lap", "2022 azonos időszak", "2023"],
                           [["COM", 55, 55], ["Összesen", 345, 333]])
        self.assertEqual([item["kind"] for item in found], ["total"])
        self.assertEqual(found[0]["items"], [
            "COM, 2022 azonos időszak: 55 (the total row: 75)", "COM, 2023: 55 (the total "
            "row: 60)", "total, 2023: 333 (the total row: 270)"])


# 45/2 (AG2): the tester's figures; the rows of Bramac add up to less than its total row
BRAMAC = (11245465864, 10875529883, 5608497733)
COM = (1920000000, 1777818298, 1023609668)


def _sheet(store, name, header, figures, rows_short=(0, 0, 0)):
    first = [round(value * 0.6) for value in figures]
    second = [value - one - short for value, one, short in zip(figures, first, rows_short)]
    store.load(name.lower(), header,
               [["BUDAPEST", "M1"] + first, ["PEST", "M2"] + second,
                ["Összeredmény", None] + list(figures)], summaries=True,
               source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": name})


class SheetFiguresTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        _sheet(self.store, "Bramac", ["Vevőkörzet", "Megrendelő", "2022 Évérték",
                                      "2022 Azonos időszak", "2023 Évérték"], BRAMAC,
               (77697007, 70535923, 292647))
        _sheet(self.store, "COM", ["Vevőkörzet", "Megrendelő", "2022 Évérték",
                                   "2022 Azonos időszak", "2023 Évérték"], COM)

    def test_a_figure_close_to_the_total_row_but_not_it_is_found(self):
        found = period_checks.findings(self.store, [{
            "name": "Lapok", "columns": ["Lap", "Forgalom", "2022 azonos időszak"],
            "rows": [["Bramac", 5608205086, 10875529883], ["COM", 1023609668, 1777818298]]}])
        self.assertEqual([item["kind"] for item in found], ["total"])
        self.assertEqual(found[0]["items"],
                         ["Bramac, Forgalom: 5 608 205 086 (the total row: 5 608 497 733)"])

    def test_a_sheet_whose_columns_name_no_year_is_not_checked_and_says_so(self):
        store = TableStore()
        self.addCleanup(store.close)
        _sheet(store, "Bramac", ["Vevőkörzet", "Megrendelő", "Évérték", "Azonos időszak",
                                 "Évérték"], BRAMAC, (77697007, 70535923, 292647))
        self.assertEqual(period_checks.sheet_totals(store), [])
        found = period_checks.findings(store, [{
            "name": "Lapok", "columns": ["Lap", "2023"], "rows": [["Bramac", 5608205086]]}])
        self.assertEqual([item["kind"] for item in found], ["total", "ambiguous"])
        self.assertEqual(found[1]["items"], ["Bramac: Évérték"])
        self.assertEqual(period_checks.findings(store, [{
            "name": "Régiók", "columns": ["Vevőkörzet", "2023"],
            "rows": [["BUDAPEST", 3365098640]]}]), [])

    def test_sentences_measuring_against_the_full_year_or_off_the_total_row(self):
        refs = period_checks.text_refs(self.store)
        self.assertEqual(sorted(ref["sheet"] for ref in refs), ["", "Bramac", "COM"])
        text = ("A Bramac forgalma 50,1%-kal csökkent tavalyhoz képest. A COM 2023-ban "
                "1 023 609 668 Ft-ot ért el, ami 42,4%-os visszaesés. A Bramac 2023-as "
                "forgalma 5 608 205 086 Ft volt. Összesen 40,4%-os volt a csökkenés.")
        found = period_checks.claims(text, refs, tr._written_groups)
        self.assertEqual([(item["kind"], item["name"], item["said"], item["want"])
                          for item in found],
                         [("base", "Bramac", "50,1%", "-48.4%"),
                          ("amount", "Bramac", "5 608 205 086", "5 608 497 733")])
        self.assertEqual(text[found[0]["start"]:found[0]["end"]],
                         "A Bramac forgalma 50,1%-kal csökkent tavalyhoz képest.")
        self.assertEqual(period_checks.claims(
            "A Bramac a 2022-es teljes évhez képest 48,4%-kal maradt el, a legnagyobb "
            "körzete 3 365 098 640 Ft.", refs, tr._written_groups), [])
        # the change of the rows' sums, and the rows' total in a sentence naming no sheet
        found = period_checks.claims(
            "A Bramac forgalma 48,1%-kal csökkent az azonos időszakhoz képest. A 2023-as "
            "forgalom 6 631 814 754 Ft volt.", refs, tr._written_groups)
        self.assertEqual([(item["kind"], item["name"], item["said"], item["want"])
                          for item in found],
                         [("rows", "Bramac", "48,1%", "-48.4%"),
                          ("amount", "", "6 631 814 754", "6 632 107 401")])
        # the change of a sheet's figures is close to its current year, but no figure
        self.assertEqual(period_checks.claims(
            "Budapest vezet: a Bramacnál 1 050 000 000, a COM-nál 102 030 822 Ft.", refs,
            tr._written_groups), [])
        self.assertEqual(period_checks.claims(
            "A Bramac 2023-as évértéke 5 608 497 733 Ft, 10 875 529 883 Ft-hoz képest "
            "5 267 032 150 Ft csökkenés.", refs, tr._written_groups), [])


if __name__ == "__main__":
    unittest.main()
