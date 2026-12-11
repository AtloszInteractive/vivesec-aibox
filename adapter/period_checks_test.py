import unittest

import period_checks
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


if __name__ == "__main__":
    unittest.main()
