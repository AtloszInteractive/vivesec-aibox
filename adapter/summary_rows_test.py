import unittest

import summary_rows as sr
from summary_rows import DATA, GROUP, SUBTOTAL, TOTAL


class LabelTest(unittest.TestCase):
    def test_label_kinds(self):
        self.assertEqual(sr.label_kind("Összeredmény")[:2], ("strong", True))
        self.assertEqual(sr.label_kind("Végösszeg:")[:2], ("strong", True))
        self.assertEqual(sr.label_kind("Grand Total")[:2], ("strong", True))
        self.assertEqual(sr.label_kind("Gesamtergebnis")[:2], ("strong", True))
        self.assertEqual(sr.label_kind("Hovedtotal")[:2], ("strong", True))
        self.assertEqual(sr.label_kind("Részösszeg")[:2], ("strong", False))
        self.assertEqual(sr.label_kind("I alt")[:2], ("strong", False))
        self.assertEqual(sr.label_kind("Bramac Összeg"), ("named", False, "bramac"))
        self.assertEqual(sr.label_kind("Total Bramac"), ("named", False, "bramac"))
        self.assertEqual(sr.label_kind("Villas Ergebnis"), ("named", False, "villas"))
        self.assertEqual(sr.label_kind("Total")[0], "weak")
        self.assertEqual(sr.label_kind("**")[0], "weak")
        self.assertEqual(sr.label_kind("Total Kft."), ("named", False, "kft."))
        self.assertIsNone(sr.label_kind("Bramac Kft.")[0])
        self.assertIsNone(sr.label_kind("Összegző Bt.")[0])


class DetectTest(unittest.TestCase):
    def test_excel_subtotals_and_grand_total(self):
        rows = [["Bramac", "Cserép", 100], ["Bramac", "Kúp", 50.5],
                ["Bramac Összeg", None, 150.5],
                ["Villas", "Lemez", 30], ["Villas", "Szalag", 20],
                ["Villas Összeg", None, 50],
                ["Végösszeg", None, 200.5]]
        found = sr.detect(["Partner", "Termék", "Nettó"], rows)
        self.assertEqual(found.kinds, [DATA, DATA, SUBTOTAL, DATA, DATA, SUBTOTAL, TOTAL])
        self.assertEqual(found.verified, [False, False, True, False, False, True, True])
        self.assertEqual(found.filled, {})

    def test_a_ratio_column_is_left_out_of_the_sums(self):
        rows = [["Bramac", 200, 100, 50.0], ["Villas", 100, 80, 80.0],
                ["Összeredmény", 300, 180, 60.0]]
        found = sr.detect(["Lap", "2022 azonos időszak", "2023 évérték",
                           "2023/2022 évérték arány"], rows)
        self.assertEqual(found.kinds, [DATA, DATA, TOTAL])
        self.assertEqual(found.verified, [False, False, True])
        self.assertEqual((found.figures, found.ratios), ([1, 2], [3]))
        rows = [[2023, "Bramac", 100], [None, "Villas", 50], ["2023 Összeg", None, 150],
                [2024, "Bramac", 70], [None, "(üres)", 5], ["2024 Összeg", None, 75],
                ["Végösszeg", None, 225]]
        found = sr.detect(["Év", "Partner", "Forgalom"], rows)
        self.assertEqual(found.kinds, [DATA, DATA, SUBTOTAL, DATA, DATA, SUBTOTAL, TOTAL])
        data = [row for row, kind in zip(found.rows, found.kinds) if kind == DATA]
        self.assertEqual(data, [[2023, "Bramac", 100], [2023, "Villas", 50],
                                [2024, "Bramac", 70], [2024, None, 5]])
        self.assertEqual(found.filled, {0: 2})
        self.assertEqual(found.blanks, 1)

    def test_bex_result_rows_on_top_and_inside(self):
        rows = [["Összeredmény", None, 300, 120],
                ["Észak", "Bramac", 100, 40], ["Észak", "Villas", 50, 20],
                ["Észak", "Eredmény", 150, 60],
                ["Dél", "Bramac", 150, 60], ["Dél", "Eredmény", 150, 60]]
        found = sr.detect(["Régió", "Partner", "2022", "2023"], rows)
        self.assertEqual(found.kinds, [TOTAL, DATA, DATA, SUBTOTAL, DATA, SUBTOTAL])
        self.assertTrue(all(found.verified[i] for i in (0, 3, 5)))

    def test_partners_named_total_stay_data(self):
        rows = [["Alfa Kft.", 100], ["Total Kft.", 250], ["Béta Kft.", 50], ["Total", 80],
                ["Gamma Zrt.", 20]]
        found = sr.detect(["Partner", "Forgalom"], rows)
        self.assertEqual(found.kinds, [DATA] * 5)
        rows.append(["Összesen", 500])
        found = sr.detect(["Partner", "Forgalom"], rows)
        self.assertEqual(found.kinds, [DATA] * 5 + [TOTAL])
        self.assertTrue(found.verified[5])

    def test_a_partner_named_total_is_kept_when_the_numbers_do_not_add_up_even_last(self):
        found = sr.detect(["Partner", "Forgalom"], [["Alfa", 100], ["Béta", 50],
                                                    ["Total", 120]])
        self.assertEqual(found.kinds, [DATA, DATA, DATA])
        found = sr.detect(["Partner", "Forgalom"], [["Alfa", 100], ["Béta", 50],
                                                    ["Total", 150]])
        self.assertEqual(found.kinds, [DATA, DATA, TOTAL])

    def test_sap_star_rows_and_an_unlabelled_sum(self):
        rows = [["100200", "Bramac", 10, None], ["100201", "Bramac", 15, None],
                [None, None, 25, "*"],
                ["100300", "Villas", 5, None], ["100301", "Villas", -1, None],
                [None, None, 4, "*"],
                [None, None, 29, "**"]]
        found = sr.detect(["Bizonylat", "Partner", "Összeg", "Jel"], rows)
        self.assertEqual(found.kinds, [DATA, DATA, SUBTOTAL, DATA, DATA, SUBTOTAL, TOTAL])
        rows = [["Alfa", 10], ["Béta", 20], [None, 30]]
        self.assertEqual(sr.detect(["Partner", "Összeg"], rows).kinds, [DATA, DATA, TOTAL])
        rows = [["Alfa", 10], [None, 20], ["Béta", 5]]
        self.assertEqual(sr.detect(["Partner", "Összeg"], rows).kinds, [DATA] * 3)

    def test_indented_hierarchy_nodes(self):
        rows = [["Építőanyag", 180], ["Tető", 150], ["Cserép", 100], ["Kúp", 50],
                ["Szigetelés", 30], ["Fólia", 30]]
        levels = [0, 1, 2, 2, 1, 2]
        found = sr.detect(["Csomópont", "Forgalom"], rows, levels)
        self.assertEqual(found.kinds, [TOTAL, SUBTOTAL, DATA, DATA, SUBTOTAL, DATA])
        # a parent whose figure is not the sum of its children is data
        rows[1][1] = 140
        rows[0][1] = 170
        found = sr.detect(["Csomópont", "Forgalom"], rows, levels)
        self.assertEqual(found.kinds[1], DATA)

    def test_outline_group_headings_fill_their_rows(self):
        rows = [["Bramac", None, None], [None, "Cserép", 100], [None, "Kúp", 50],
                ["Villas", None, None], [None, "Lemez", 30],
                ["Végösszeg", None, 180]]
        found = sr.detect(["Partner", "Termék", "Forgalom"], rows)
        self.assertEqual(found.kinds, [GROUP, DATA, DATA, GROUP, DATA, TOTAL])
        self.assertEqual([row[0] for row, kind in zip(found.rows, found.kinds) if kind == DATA],
                         ["Bramac", "Bramac", "Villas"])

    def test_sap_export_with_a_numeric_customer_key_and_year_rows(self):
        # 42/5 (AE10): the key (a number on 80% of its cells) and the year are labels,
        # not figures; the "Eredmény" in the key and the year column closes a region and
        # a customer, and the key shown on a customer's first row only is filled down
        header = ["Vevőkörzet", "Megrendelő", None, "Naptári év", "Nettó érték"]
        rows, data, grand = [], [], 0
        for region, base in (("BARANYA", 1000100), ("ZALA", 1000200)):
            region_sum = 0
            for k in range(4):
                key, name = base + k, "Partner %d" % (base + k)
                years = ((2022, 10 + k), (2023, 20 + k)) if k != 2 else ((2023, 7),)
                for n, (year, value) in enumerate(years):
                    rows.append([region if not region_sum and not n else None,
                                 key if not n else None, name if not n else None, year, value])
                    data.append([region, key, name, year, value])
                    region_sum += value
                rows.append([None, None, None, "Eredmény", sum(v for _, v in years)])
            rows.append([None, "Eredmény", None, None, region_sum])
            grand += region_sum
        rows.append(["Összeredmény", None, None, None, grand])
        found = sr.detect(header, rows)
        self.assertEqual([row for row, kind in zip(found.rows, found.kinds) if kind == DATA],
                         data)
        self.assertEqual((found.count(SUBTOTAL), found.count(TOTAL)), (10, 1))
        self.assertTrue(all(ok for ok, kind in zip(found.verified, found.kinds)
                            if kind != DATA))
        self.assertEqual(found.figures, [4])

    def test_sap_export_without_result_rows_for_single_records_and_named_regions(self):
        header = ["Vevőkörzet", "Megrendelő", None, "Naptári év", "Nettó érték", "Mennyiség"]
        rows = [["BARANYA", 1000101, "Alfa Kft.", 2022, 100, 1],
                [None, None, None, 2023, 50, 2], [None, None, None, "Eredmény", 150, 3],
                [None, 1000107, "Béta Bt.", 2023, 30, 4],
                [None, 1000109, "Delta Kft.", 2022, 5, 1],
                [None, None, None, 2023, 6, 1], [None, None, None, "Eredmény", 11, 2],
                ["BARANYA Eredmény", None, None, None, 191, 9],
                ["ZALA", 1000200, "Gamma Zrt.", 2022, 70, 1],
                ["ZALA Eredmény", None, None, None, 70, 1],
                ["Összeredmény", None, None, None, 261, 10]]
        found = sr.detect(header, rows)
        self.assertEqual(found.kinds, [DATA, DATA, SUBTOTAL, DATA, DATA, DATA, SUBTOTAL,
                                       SUBTOTAL, DATA, SUBTOTAL, TOTAL])
        self.assertTrue(all(ok for ok, kind in zip(found.verified, found.kinds)
                            if kind != DATA))
        self.assertEqual([row[1] for row, kind in zip(found.rows, found.kinds) if kind == DATA],
                         [1000101, 1000101, 1000107, 1000109, 1000109, 1000200])

    def test_a_summary_word_right_of_the_figures_needs_the_figures(self):
        header = ["Partner", "Nettó", "Megjegyzés"]
        rows = [["Alfa", 100, None], ["Béta", 50, None], ["Gamma", 150, "Eredmény"],
                ["Delta", 999, "Eredmény"]]
        found = sr.detect(header, rows)
        self.assertEqual(found.kinds, [DATA, DATA, SUBTOTAL, DATA])
        self.assertEqual(found.suspects, [3])
        found = sr.detect(header, [["Alfa", 100, None], ["Béta", 50, "Összesen"]])
        self.assertEqual(found.kinds, [DATA, DATA])
        self.assertEqual(found.suspects, [1])
        self.assertTrue(found.found)

    def test_plain_tables_are_left_alone(self):
        rows = [["Alfa", "megjegyzés", 10], [None, None, 20], ["Béta", None, 5]]
        found = sr.detect(["Partner", "Megjegyzés", "Összeg"], rows)
        self.assertFalse(found.found)
        self.assertEqual(found.rows, rows)
        self.assertFalse(sr.detect(["A"], [[1], [2]]).found)
        self.assertFalse(sr.detect(["A", "B"], [["x", "y"], ["z", "w"]]).found)

    def test_large_table_is_quick(self):
        import time
        rows = []
        for group in range(2000):
            rows += [["P%d" % group, "a", 1.5], ["P%d" % group, "b", 2.25],
                     ["P%d Összeg" % group, None, 3.75]]
        rows.append(["Végösszeg", None, 7500.0])
        started = time.monotonic()
        found = sr.detect(["Partner", "Cikk", "Érték"], rows)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(found.count(SUBTOTAL), 2000)
        self.assertEqual(found.count(TOTAL), 1)


if __name__ == "__main__":
    unittest.main()
