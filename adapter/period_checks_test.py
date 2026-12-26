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

    def test_wrong_bramac_row_sums_are_replaced_from_its_total_row(self):
        columns = ["Lap", "2022 azonos id\u0151szak", "2023", "V\u00e1ltoz\u00e1s %"]
        result = self.store.query(
            "SELECT 'Bramac' AS \"Lap\", 10804993960.2 AS \"2022 azonos id\u0151szak\", "
            "5608205086.72 AS \"2023\", -48.1 AS \"V\u00e1ltoz\u00e1s %\"", "lapok")
        output = {"name": "Lapok", "table": result["name"], "columns": columns,
                  "keys": result["columns"], "rows": result["rows"]}
        fixed = period_checks.mend(self.store, [output])
        self.assertEqual({item["column"] for item in fixed}, set(columns[1:]))
        self.assertAlmostEqual(output["rows"][0][1], 10875529883.0, places=2)
        self.assertAlmostEqual(output["rows"][0][2], 5608497733.0, places=2)
        self.assertAlmostEqual(output["rows"][0][3], -48.4, places=1)
        self.assertEqual(period_checks.findings(self.store, [output]), [])

    def test_a_quantity_column_is_not_replaced_with_the_sheet_money_total(self):
        output = {"name": "Bramac models", "table": None,
                  "columns": ["Lap", "2023 M2", "2022 M2"],
                  "rows": [["Bramac", 3413.46, 3974.94]]}
        self.assertEqual(period_checks.repairs(self.store, [output]), [])
        self.assertEqual(period_checks.findings(self.store, [output]), [])

    def test_prose_percentage_conflicting_with_its_table_is_found(self):
        tables = [{"name": "Lapok", "columns": ["Lap", "V\u00e1ltoz\u00e1s %"],
                   "rows": [["Bramac", -48.1]]}]
        found = period_checks.prose_table_percent_claims(
            "A Bramac forgalma 48,4%-kal cs\u00f6kkent.", self.store, tables)
        self.assertEqual([(item["said"], item["name"], item["values"]) for item in found],
                         [("48,4%", "Bramac", [48.1])])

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


# 50/2 (AI2): a quantity before the amount on every sheet; one sheet names its years only
# as VJ / LJ (previous / current year), its name and the file's date give them
PATH = "/d/Forgalom 20231203.xlsx"
HEADER_DATES = ["Körzet", "Vevő", "M2 20220101 - 20221231", "M2 20220101 - 20221203",
                "M2 20230101 - 20231203", "Nettó 20220101 - 20221231 HUF",
                "Nettó 20220101 - 20221203 HUF", "Nettó 20230101 - 20231203 HUF"]
HEADER_VJ = ["Körzet", "Vevő", "Menny. VJ.", "Menny. LJ.", "Diff. Abs.",
             "Számla érték VJ HUF", "Számla érték LJ HUF", "Diff. Abs. HUF"]


def _workbook(store, beta_sheet="Beta 2023", path=PATH):
    store.load("alfa", HEADER_DATES,
               [["KELET", "V1", 900, 870, 400, 6000000, 5800000, 3000000],
                ["NYUGAT", "V2", 100, 90, 60, 4000000, 3700000, 2000000],
                ["Összeredmény", None, 1000, 960, 460, 10000000, 9500000, 5000000]],
               summaries=True, source={"file": path.rsplit("/", 1)[-1], "path": path,
                                       "sheet": "Alfa 2023"})
    store.load("beta", HEADER_VJ,
               [["KELET", "V3", 30, 10, -20, 1500000, 800000, -700000],
                ["NYUGAT", "V4", 20, 20, 0, 1500000, 1200000, -300000],
                ["Összeredmény", None, 50, 30, -20, 3000000, 2000000, -1000000]],
               summaries=True, source={"file": path.rsplit("/", 1)[-1], "path": path,
                                       "sheet": beta_sheet})


class RelativeYearSheetTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        _workbook(self.store)

    def test_the_sheets_amounts_and_the_files_total_over_the_same_periods(self):
        found = {sheet["sheet"]: sheet["figures"]
                 for sheet in period_checks.sheet_totals(self.store)}
        self.assertEqual(found["Alfa 2023"], {("full", 2022): 10000000, ("same", 2022): 9500000,
                                              ("current", 2023): 5000000})
        self.assertEqual(found["Beta 2023"], {("same", 2022): 3000000,
                                              ("current", 2023): 2000000})
        [total] = period_checks.file_totals(self.store)
        self.assertEqual(total["figures"], {("same", 2022): 12500000,
                                            ("current", 2023): 7000000})
        self.assertEqual(total["end"], (2023, 12, 3))

    def test_swapped_years_and_a_total_with_them_are_found(self):
        found = period_checks.findings(self.store, [{
            "name": "Lapok", "columns": ["Lap", "2022 azonos időszak", "2023"],
            "rows": [["Alfa 2023", 9500000, 5000000], ["Beta 2023", 2000000, 3000000],
                     ["Összesen", 11500000, 8000000]]}])
        self.assertEqual([item["kind"] for item in found], ["total"])
        self.assertEqual(found[0]["items"], [
            "Beta 2023, 2022 azonos időszak: 2 000 000 (the total row: 3 000 000)",
            "Beta 2023, 2023: 3 000 000 (the total row: 2 000 000)",
            "total, 2022 azonos időszak: 11 500 000 (the total row: 12 500 000)",
            "total, 2023: 8 000 000 (the total row: 7 000 000)"])
        self.assertEqual(period_checks.findings(self.store, [{
            "name": "Lapok", "columns": ["Lap", "2022 azonos időszak", "2023", "Mennyiség 2023"],
            "rows": [["Alfa 2023", 9500000, 5000000, 460], ["Beta 2023", 3000000, 2000000, 30],
                     ["Összesen", 12500000, 7000000, 490]]}]), [])

    def test_a_sentence_giving_a_year_the_other_years_figure_is_found(self):
        refs = period_checks.text_refs(self.store)
        text = ("A Beta 2023-ban 3 000 000 Ft forgalmat ért el, ami növekedés a 2022. évi "
                "2 000 000 Ft-hoz képest.")
        found = period_checks.claims(text, refs, tr._written_groups)
        self.assertEqual([(item["kind"], item["name"], item["year"], item["said"], item["want"])
                          for item in found],
                         [("year", "Beta 2023", 2023, "3 000 000", "2 000 000")])
        self.assertEqual(period_checks.claims(
            "A Beta 2023-ban 2 000 000 Ft forgalmat ért el, ami 1 000 000 Ft-tal kevesebb, "
            "mint 2022-ben (3 000 000 Ft).", refs, tr._written_groups), [])

    def test_a_sheet_whose_year_cannot_be_told_is_not_done(self):
        store = TableStore()
        self.addCleanup(store.close)
        _workbook(store, beta_sheet="Beta", path="/d/forgalom.xlsx")
        self.assertEqual(period_checks.file_totals(store), [])
        found = period_checks.findings(store, [{
            "name": "Lapok", "columns": ["Lap", "2023"], "rows": [["Beta", 2000000]]}])
        self.assertEqual([item["kind"] for item in found], ["ambiguous"])
        self.assertEqual(found[0]["items"], [
            "Beta: Menny. VJ., Menny. LJ., Számla érték VJ HUF, Számla érték LJ HUF"])

    def test_a_year_given_to_a_sheet_without_period_columns_is_not_done(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("gamma", ["Körzet", "Forgalom A", "Forgalom B"],
                   [["KELET", 600000, 500000], ["NYUGAT", 400000, 300000],
                    ["Összeredmény", 1000000, 800000]], summaries=True,
                   source={"file": "g.xlsx", "path": "/d/g.xlsx", "sheet": "Gamma"})
        found = period_checks.findings(store, [{
            "name": "Lapok", "columns": ["Lap", "2023"], "rows": [["Gamma", 1000000]]}])
        self.assertEqual([(item["kind"], item["items"]) for item in found], [
            ("ambiguous", ["Gamma: no column of its total row names its year"])])
        self.assertEqual(period_checks.findings(store, [{
            "name": "Lapok", "columns": ["Lap", "Forgalom A"], "rows": [["Gamma", 1000000]]}]),
            [])


if __name__ == "__main__":
    unittest.main()
