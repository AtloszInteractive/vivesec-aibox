import unittest

from tablestore import TableStore
import returns_checks


class ReturnCategoriesTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        rows = [
            ["A", "Kisebb, mint a szok\u00e1sos m\u00e9ret.", 100],
            ["B", "A f\u0171z\u0151karika kiszakadt az els\u0151 visel\u00e9skor.", 110],
            ["C", "A sz\u00edn nem olyan, mint a weboldalon.", 120],
            ["D", "Meggondoltam magam, m\u00e1gsem kell.", 130],
            ["E", "K\u00e9sve \u00e9rkezett, a t\u00far\u00e1ra m\u00e1r nem volt j\u00f3.", 140],
            ["F", "Nagy, l\u00f3ty\u00f6g benne a l\u00e1bam.", 150],
            ["G", "A v\u00e1lln\u00e1l sz\u0171k, nem tudom mozgatni a karom.", 160],
        ]
        self.store.load("returns_source", ["Term\u00e9k", "Visszak\u00fcld\u00e9s oka", "Visszat\u00e9r\u00edtett \u00f6sszeg (Ft)"], rows)
        self.store.query(
            "SELECT CASE WHEN termek IN ('A', 'G') THEN 'M\u00e9ret' "
            "WHEN termek = 'C' THEN 'Sz\u00edn elt\u00e9r' ELSE 'Egy\u00e9b' END AS category, "
            "count(*) AS count, sum(visszateritett_osszeg_ft) AS amount FROM returns_source GROUP BY category",
            name="reason_summary")
        self.store.query(
            "SELECT termek AS product, count(*) AS count FROM returns_source GROUP BY termek",
            name="product_summary")

    def test_wrong_free_text_categories_are_rebuilt_from_source_rows(self):
        outputs = [{"title": "Visszak\u00fcld\u00e9si okok", "table": "reason_summary"},
                   {"title": "Term\u00e9kek", "table": "product_summary"}]
        [wrong] = returns_checks.summaries(self.store, outputs, "Hungarian")
        self.assertEqual(wrong["expected"], {
            "size_small": 2, "defect": 1, "colour": 1,
            "changed_mind": 1, "late": 1, "size_large": 1,
        })
        self.assertEqual([item["table"] for item in returns_checks.mend(self.store, [wrong])],
                         ["reason_summary"])
        table = self.store.table("reason_summary")
        self.assertEqual(table["columns"], ["category", "count", "amount"])
        self.assertEqual(dict((row[0], row[1]) for row in table["rows"]), {
            "Kicsi / sz\u0171k m\u00e9ret": 2, "Gy\u00e1rt\u00e1si hiba": 1,
            "Sz\u00edn elt\u00e9r": 1, "Meggondolta mag\u00e1t": 1,
            "K\u00e9s\u0151n \u00e9rkezett": 1, "T\u00fal nagy / b\u0151": 1,
        })
        self.assertNotIn("Egy\u00e9b", [row[0] for row in table["rows"]])

    def test_consistent_return_categories_are_left_untouched(self):
        outputs = [{"title": "Visszak\u00fcld\u00e9si okok", "table": "reason_summary"}]
        [wrong] = returns_checks.summaries(self.store, outputs, "Hungarian")
        returns_checks.mend(self.store, [wrong])
        self.assertEqual(returns_checks.summaries(self.store, outputs, "Hungarian"), [])

    def test_a_category_summary_may_keep_descriptive_text_columns(self):
        self.store.query(
            "SELECT 'M\u00e9ret' AS okcsoport, 2 AS darabszam, min(termek) AS pelda "
            "FROM returns_source", name="reason_examples")
        outputs = [{"title": "Okok", "table": "reason_examples"}]
        [wrong] = returns_checks.summaries(self.store, outputs, "Hungarian")
        self.assertEqual(wrong["expected"]["defect"], 1)

    def test_a_product_category_breakdown_is_not_relabelled_as_categories(self):
        self.store.query(
            "SELECT termek AS product, 'Gyártási hiba' AS category, count(*) AS count "
            "FROM returns_source GROUP BY termek", name="product_categories")
        outputs = [{"title": "Termékenkénti okok", "table": "product_categories"}]
        self.assertEqual(returns_checks.summaries(self.store, outputs, "Hungarian"), [])
        self.assertTrue(all(row[0] not in (None, "")
                            for row in self.store.table("product_categories")["rows"]))


if __name__ == "__main__":
    unittest.main()
