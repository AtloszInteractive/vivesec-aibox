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


if __name__ == "__main__":
    unittest.main()
