import unittest

import period_columns


class ClassifyTest(unittest.TestCase):
    def test_the_headers_of_a_sales_export_name_their_period(self):
        cases = {
            "2022 évérték": (2022, None, None),
            "2022 azonos időszak": (2022, None, "same"),
            "Nettó árbevétel tárgyév (2023.01.01-2023.12.03)": (2023, "current", "part"),
            "Előző év teljes (2022)": (2022, "previous", "full"),
            "Előző év azonos időszak (2022.01.01-2022.12.03)": (2022, "previous", "same"),
            "Umsatz Vorjahreszeitraum 2022": (2022, "previous", "same"),
        }
        for header, (year, relative, scope) in cases.items():
            kind = period_columns.classify(header)
            self.assertEqual((kind["year"], kind["relative"], kind["scope"]),
                             (year, relative, scope), header)

    def test_a_ratio_a_plain_amount_or_two_years_are_no_period_column(self):
        for header in ("2023/2022 évérték arány", "Változás %", "Nettó összeg",
                       "2022-2023 összesen"):
            self.assertIsNone(period_columns.classify(header), header)


class DescribeTest(unittest.TestCase):
    def test_the_planner_compares_the_part_year_with_the_same_period(self):
        lines = period_columns.describe(
            [("c_2022_evertek", "2022 évérték"), ("c_2022_azonos", "2022 azonos időszak"),
             ("c_2023_evertek", "2023 évérték")],
            ["Forgalmak 20231203.xlsx"])
        self.assertEqual(lines, [
            "  period columns: c_2022_evertek = 2022, full year; c_2022_azonos = 2022, the "
            "same period to 12-03; c_2023_evertek = 2023 to 12-03 (the current part year)",
            "  compare the same periods: a change of c_2023_evertek against an earlier year "
            "uses c_2022_azonos as the base, never the full year (c_2022_evertek); name the "
            "period in the result (e.g. 01-01 to 12-03)"])

    def test_relative_headers_take_their_years_from_the_dates(self):
        found, end = period_columns.resolve(
            [("t", "Tárgyév (2023.01.01-2023.12.03)"), ("f", "Előző év teljes"),
             ("s", "Előző év azonos időszak")])
        self.assertEqual([(name, kind["year"], kind["role"]) for name, kind in found],
                         [("t", 2023, "current"), ("f", 2022, "full"), ("s", 2022, "same")])
        self.assertEqual(end, (2023, 12, 3))

    def test_no_note_without_a_same_period_column(self):
        self.assertEqual(period_columns.describe([("a", "2022"), ("b", "2023")]), [])
        self.assertEqual(period_columns.resolve([("a", "2022 azonos időszak")]), ([], None))

    def test_an_earlier_years_range_of_dates_is_its_same_period(self):
        # 45/2 (AG2): the measure over the years, "Nettó árbevétel 2022.01.01-2022.12.03"
        found, end = period_columns.resolve(
            [("a", "Nettó árbevétel 2022"), ("b", "Nettó árbevétel 2022.01.01-2022.12.03"),
             ("c", "Nettó árbevétel 2023")])
        self.assertEqual([(name, kind["year"], kind["role"]) for name, kind in found],
                         [("a", 2022, "full"), ("b", 2022, "same"), ("c", 2023, "current")])
        self.assertEqual(end, (2023, 12, 3))


class RelativeYearTest(unittest.TestCase):
    # 50/2 (AI2): an SAP report writes VJ (Vorjahr) and LJ (laufendes Jahr), no year
    COLUMNS = [("q_vj", "Menny. VJ."), ("q_lj", "Menny. LJ."),
               ("a_vj", "Mod. Száml Ért, VJ HUF"), ("a_lj", "Mod. Szaml. Ért. LJ. HUF")]

    def test_abbreviations_name_the_previous_or_current_year(self):
        cases = {"Mod. Száml Ért, VJ HUF": "previous", "Umsatz LJ": "current",
                 "Revenue PY": "previous", "Sales CY (EUR)": "current"}
        for header, relative in cases.items():
            kind = period_columns.classify(header)
            self.assertEqual((kind["year"], kind["relative"], kind["scope"]),
                             (None, relative, None), header)
        for header in ("Diff. VJ/LJ HUF", "Diff. Abs. HUF", "Vajda Kft."):
            self.assertIsNone(period_columns.classify(header), header)

    def test_the_sheets_name_or_the_files_date_gives_the_year(self):
        for context, names, end in ((["Forgalom 20231203.xlsx"], ["Termék 2023"], (2023, 12, 3)),
                                    ((), ["Termék 2023"], None),
                                    (["Forgalom 20231203.xlsx"], ["Termék"], (2023, 12, 3))):
            found, got = period_columns.resolve(self.COLUMNS, context, names)
            self.assertEqual([(name, kind["year"], kind["role"]) for name, kind in found],
                             [("q_vj", 2022, "same"), ("q_lj", 2023, "current"),
                              ("a_vj", 2022, "same"), ("a_lj", 2023, "current")], names)
            self.assertTrue(found[0][1]["assumed"])
            self.assertEqual(got, end)
        lines = period_columns.describe(self.COLUMNS, ["Forgalom 20231203.xlsx"], ["Termék"])
        self.assertIn("a_vj = 2022, the same period to 12-03 (its header says previous year, "
                      "the same months as the current one)", lines[0])

    def test_no_year_or_two_years_leave_the_columns_unresolved(self):
        for context, names in (((), ["Termék"]), (["f.xlsx"], ["Termék 2022", "Forgalom 2023"])):
            self.assertEqual(period_columns.resolve(self.COLUMNS, context, names), ([], None))
            self.assertEqual(period_columns.unresolved(self.COLUMNS, context, names),
                             ["q_vj", "q_lj", "a_vj", "a_lj"])
            self.assertIn("cannot be told", period_columns.describe(
                self.COLUMNS, context, names)[0])
        self.assertEqual(period_columns.unresolved(self.COLUMNS, (), ["Termék 2023"]), [])

    def test_a_full_year_beside_them_is_no_same_period(self):
        self.assertEqual(period_columns.resolve(
            [("f", "Előző év teljes"), ("t", "Tárgyév")], (), ["2023"]), ([], None))

    def test_the_measure_of_a_column_leaves_out_its_period(self):
        self.assertEqual(period_columns.measure("Mod. Száml Ért, VJ HUF"),
                         period_columns.measure("Mod. Szaml. Ért. LJ. HUF"))
        self.assertEqual(period_columns.measure("MNTE 20220101 - 20221203 HUF"), "mnte huf")
        self.assertEqual(period_columns.measure("2022 Évérték"),
                         period_columns.measure("2022 azonos időszak"))
        self.assertNotEqual(period_columns.measure("1/1 20220101 - 20221203 M2"),
                            period_columns.measure("MNTE 20220101 - 20221203 HUF"))


if __name__ == "__main__":
    unittest.main()
