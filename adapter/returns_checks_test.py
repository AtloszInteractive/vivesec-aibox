import unittest

from tablestore import TableStore
import returns_checks
import office_agent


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
            "SELECT CASE WHEN termek IN ('A', 'G') THEN 'Kicsi / sz\u0171k m\u00e9ret' "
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

    def test_mending_a_rollup_withdraws_only_outputs_using_its_stale_classification(self):
        self.store.query(
            "SELECT termek, visszateritett_osszeg_ft AS amount, "
            "CASE WHEN termek IN ('A', 'B', 'G') THEN 'Sizing' ELSE 'Other' END AS category "
            "FROM returns_source", name="classified")
        self.store.query("SELECT category, count(*) AS count FROM classified GROUP BY category",
                         name="ranked")
        self.store.query("SELECT termek FROM classified WHERE category = 'Sizing'", name="detail")
        self.store.query(
            "SELECT (SELECT count(*) FROM detail) AS top_count, sum(amount) FROM classified",
            name="overview")
        self.store.query("SELECT sum(amount) FROM classified", name="amount")
        self.store.query("SELECT max(count) AS highest FROM ranked", name="peak")
        steps = [{"name": name, "title": name, "status": office_agent.STEP_DONE,
                  "table": name, "output": name != "classified"}
                 for name in ("classified", "ranked", "detail", "overview", "amount", "peak")]
        agent = type("Agent", (), {"store": self.store, "lang": "English",
                                   "_grouped_outputs": office_agent.Task._grouped_outputs})()
        office_agent.Task._mend_return_categories(agent, steps)
        self.assertEqual([step["name"] for step in steps if step["status"] == "failed"],
                         ["detail", "overview", "peak"])
        self.assertEqual(steps[1]["settled_categories"]["size_small"], ("Too small / tight", 2))
        self.assertEqual(self.store.table("amount")["rows"], [[910]])

    def test_count_claims_distinguish_adjacent_categories_and_subtotals(self):
        facts = {"size_small": ("Too small / tight", 8), "defect": ("Manufacturing defect", 5),
                 "colour": ("Colour differs", 4)}
        for text in ("There are two sizing subcategories.",
                     "Sizing has two subcategories (too small and too large).",
                     "Of 9 jackets, 7 were returned for size issues.",
                     "There were 17 returns overall and size was the reason in 8 cases.",
                     "8 sizing problems and 5 manufacturing defects.",
                     "Size, colour and quality: 8, 4 and 5 respectively."):
            with self.subTest(text=text):
                self.assertEqual(returns_checks.prose_claims(text, facts, "en"), [])
        self.assertEqual(returns_checks.prose_claims(
            "A napl\u00f3 17 t\u00e9tele alapj\u00e1n a m\u00e9retprobl\u00e9m\u00e1k domin\u00e1lnak.", facts, "hu"), [])
        for text in ("The leading reason was size, affecting 11 returns.",
                     "Size issues: 11 of 17 returns.",
                     "Size, colour and quality: 11, 4 and 5 respectively."):
            with self.subTest(text=text):
                [claim] = returns_checks.prose_claims(text, facts, "en")
                self.assertEqual((claim["said"], claim["fix"]), ("11", 8))
        [claim] = returns_checks.prose_claims(
            "12 m\u00e9retprobl\u00e9ma miatt k\u00fcldt\u00e9k vissza a term\u00e9ket.", facts, "hu")
        self.assertEqual((claim["said"], claim["fix"]), ("12", 8))

    def test_category_counts_do_not_rewrite_reference_figures(self):
        facts = {"size_small": ("Kicsi / sz\u0171k m\u00e9ret", 8), "defect": ("Gy\u00e1rt\u00e1si hiba", 5),
                 "colour": ("Sz\u00ednelt\u00e9r\u00e9s", 4)}
        for lang, text in (
                ("en", "Seven of those are sizing-related, with no aggregate breakdown."),
                ("en", "Sizing is the #1 return cause."),
                ("en", "Two suppliers each show 1 return attributed to manufacturing defect."),
                ("hu", "A 17 visszak\u00fcld\u00e9s k\u00f6z\u00fcl a m\u00e9retprobl\u00e9ma a leggyakoribb ok."),
                ("hu", "A h\u00e1rom ok-kateg\u00f3ria k\u00f6z\u00fcl a m\u00e9ret volt az els\u0151."),
                ("hu", "Az M m\u00e9ret ott 96\u2013100 cm mellb\u0151s\u00e9gnek felel meg.")):
            with self.subTest(text=text):
                self.assertFalse(returns_checks.prose_claims(text, facts, lang, 17))

    def test_wrong_verbal_share_uses_exact_case_share_in_four_languages(self):
        facts = {"colour": ("Colour differs", 4), "defect": ("Manufacturing defect", 12),
                 "late": ("Arrived late", 8)}
        for lang, text, written in (
                ("en", "Colour accounts for a quarter of returns.", "16.7% (4 cases)"),
                ("hu", "A sz\u00ednelt\u00e9r\u00e9s a vissz\u00e1ruk negyed\u00e9t teszi ki.", "16,7%-\u00e1t (4 eset)"),
                ("de", "Die Farbe macht ein Viertel der R\u00fccksendungen aus.", "16,7% (4 F\u00e4lle)"),
                ("da", "Farven udg\u00f8r en fjerdedel af alle returneringer.", "16,7% (4 tilf\u00e6lde)")):
            with self.subTest(lang=lang):
                [claim] = returns_checks.prose_claims(text, facts, lang, 24)
                self.assertEqual(claim["fix"], written)
        for text in ("Defects account for half of returns.", "Colour accounts for a quarter of refund value.",
                     "Colour was recorded in the first quarter.", "Defects are more than a third of returns."):
            with self.subTest(text=text):
                self.assertEqual(returns_checks.prose_claims(text, facts, "en", 24), [])

    def test_a_combined_share_counts_each_coordinated_category_once(self):
        facts = {"defect": ("Manufacturing defect", 5), "colour": ("Colour differs", 4),
                 "late": ("Arrived late", 15)}
        for lang, text, expected in (
                ("en", "Manufacturing defects and colour account for half of returns.", "37.5% (9 cases)"),
                ("hu", "A gy\u00e1rt\u00e1si hiba \u00e9s a sz\u00ednelt\u00e9r\u00e9s egy\u00fctt fele a vissz\u00e1ruknak.", "37,5%-a (9 eset)")):
            with self.subTest(lang=lang):
                [claim] = returns_checks.prose_claims(text, facts, lang, 24)
                self.assertEqual(claim["fix"], expected)

    def test_symbolically_coordinated_claim_verifies_both_count_and_share(self):
        facts = {"defect": ("Manufacturing defect", 5), "colour": ("Colour differs", 4),
                 "late": ("Arrived late", 15)}
        [count, share] = returns_checks.prose_claims(
            "Defect + colour combined: 5 cases, accounting for 20.8% (5 cases).", facts, "en", 24)
        self.assertEqual((count["fix"], share["fix"]), (9, "37.5% (9 cases)"))
        self.assertFalse(returns_checks.prose_claims(
            "Defect: 5 cases and colour: 4 cases.", facts, "en", 24))

    def test_aliases_and_approximation_do_not_split_a_combined_claim(self):
        facts = {"defect": ("Gy\u00e1rt\u00e1si hiba / varr\u00e1si ok", 5),
                 "colour": ("Sz\u00ednelt\u00e9r\u00e9s", 4), "late": ("K\u00e9s\u00e9s", 15)}
        prefix = "A hiba / varr\u00e1si \u00e9s sz\u00ednelt\u00e9r\u00e9s egy\u00fctt a vissz\u00e1ruk "
        for written in ("mintegy fel\u00e9t", "16,7%-\u00e1t (4 eset)"):
            with self.subTest(written=written):
                [claim] = returns_checks.prose_claims(prefix + written + " adja.", facts, "hu", 24)
                self.assertEqual(claim["fix"], "37,5%-\u00e1t (9 eset)")
        self.assertFalse(returns_checks.prose_claims(prefix + "37,5%-\u00e1t (9 eset) adja.", facts, "hu", 24))
        self.assertFalse(returns_checks.prose_claims(prefix + "negyede felett van.", facts, "hu", 24))
        [claim] = returns_checks.prose_claims(prefix + "fele felett van.", facts, "hu", 24)
        self.assertEqual((claim["said"], claim["fix"]), ("fele felett", "37,5%-a (9 eset)"))
        self.assertFalse(returns_checks.prose_claims(
            "A hiba/varrsi 5 db \u00e9s sz\u00ednelt\u00e9r\u00e9s 4 db egy\u00fctt a vissz\u00e1ruk t\u00f6bb mint harmad\u00e1t adja.",
            facts, "hu", 24))
        self.assertFalse(returns_checks.prose_claims(
            "Slides: (1) overview, (2) colour analysis, (3) defect analysis.", facts, "en", 24))

    def test_consistent_return_categories_are_left_untouched(self):
        outputs = [{"title": "Visszak\u00fcld\u00e9si okok", "table": "reason_summary"}]
        [wrong] = returns_checks.summaries(self.store, outputs, "Hungarian")
        returns_checks.mend(self.store, [wrong])
        self.assertEqual(returns_checks.summaries(self.store, outputs, "Hungarian"), [])

    def test_unclassified_source_rows_are_kept_as_other_and_total(self):
        self.store.load("partly_known", ["Visszaküldés oka", "Visszatérített összeg (Ft)"], [
            ["Kisebb, mint a szokásos", 100],
            ["A cipzár nem működik", 200],
            ["Csomagolás nem tetszett", 300],
            ["A kísérőlevél hiányzott", 400],
        ])
        self.store.query(
            "SELECT CASE WHEN visszakuldes_oka LIKE 'Kisebb%' THEN 'Kicsi / szűk méret' "
            "ELSE 'Egyéb' END AS category, count(*) AS count, "
            "sum(visszateritett_osszeg_ft) AS amount FROM partly_known GROUP BY category",
            name="partly_summary")
        [finding] = returns_checks.summaries(self.store, [{
            "title": "Részleges okok", "table": "partly_summary"}], "Hungarian")
        self.assertEqual(finding["expected"], {"size_small": 1, "defect": 1, "other": 2})
        self.assertEqual(finding["unclassified"], 2)
        returns_checks.mend(self.store, [finding])
        rows = self.store.table("partly_summary")["rows"]
        self.assertEqual({row[0]: (row[1], row[2]) for row in rows}, {
            "Kicsi / szűk méret": (1, 100), "Gyártási hiba": (1, 200), "Egyéb": (2, 700),
        })
        self.assertEqual(sum(row[1] for row in rows), 4)
        self.assertEqual(sum(row[2] for row in rows), 1000)

    def test_total_rows_are_ignored_and_the_category_rows_are_mended(self):
        self.store.append_rows("reason_summary", [["TOTAL", 7, 910]])
        before = self.store.table("reason_summary")["rows"]
        [finding] = returns_checks.summaries(self.store, [{
            "title": "Okok", "table": "reason_summary"}], "Hungarian")
        self.assertTrue(finding["repairable"])
        returns_checks.mend(self.store, [finding])
        rows = self.store.table("reason_summary")["rows"]
        self.assertNotEqual(rows, before)
        self.assertNotIn("TOTAL", [row[0] for row in rows])
        self.assertEqual(sum(row[1] for row in rows), 7)

    def test_missing_model_label_can_be_replaced_with_a_verified_supplement(self):
        self.store.append_rows("reason_summary", [[None, 1, 100]])
        [finding] = returns_checks.summaries(self.store, [{"table": "reason_summary"}])
        self.assertFalse(finding["repairable"])
        added = returns_checks.supplemental(self.store, finding, "verified")
        self.assertEqual(sum(row[1] for row in added["rows"]), 7)

    def test_custom_model_categories_are_flagged_but_not_overwritten(self):
        self.store.query(
            "SELECT CASE WHEN termek IN ('A', 'G') THEN 'Fulfilment policy' "
            "WHEN termek IN ('B', 'C', 'F') THEN 'Packaging design' "
            "ELSE 'Operational exception' END AS category, "
            "count(*) AS count, sum(visszateritett_osszeg_ft) AS amount "
            "FROM returns_source GROUP BY category", name="custom_summary")
        outputs = [{"title": "Custom reasons", "table": "custom_summary"}]
        [finding] = returns_checks.summaries(self.store, outputs, "English")
        self.assertFalse(finding["repairable"])
        self.assertIn("Fulfilment policy", finding["unmapped"])
        before = self.store.table("custom_summary")["rows"]
        self.assertEqual(returns_checks.mend(self.store, [finding]), [])
        self.assertEqual(self.store.table("custom_summary")["rows"], before)
        added = returns_checks.supplemental(self.store, finding, "return_check")
        self.assertEqual(added["row_count"], 6)
        self.assertEqual(dict((row[0], row[1]) for row in added["rows"]), {
            "Too small / tight": 2, "Manufacturing defect": 1, "Colour differs": 1,
            "Changed mind": 1, "Arrived late": 1, "Too large / loose": 1,
        })

    def test_model_label_vocabulary_maps_common_groups_and_compounds(self):
        labels = [
            ("MÉRETPROBLÉMA", "size_small"), ("MINŐSÉGI HIBA", "defect"),
            ("SZÍNELTÉRÉS", "colour"), ("SZÁNDÉKOS ELÁLLÁS", "changed_mind"),
            ("KISZÁLLÍTÁS/ÁTVÉTEL", "late"), ("EGYÉB", "other"),
            ("Sizing / fit", "size_small"), ("Quality / defect", "defect"),
            ("Colour / appearance mismatch", "colour"),
            ("Changed mind / no longer needed", "changed_mind"),
            ("Delivery timing", "late"), ("Too large / loose", "size_large"),
            ("Zu groß / weit", "size_large"), ("For stor / løs", "size_large"),
        ]
        for label, expected in labels:
            with self.subTest(label=label):
                self.assertEqual(returns_checks.existing_category(label), expected)

    def test_tight_multilingual_vocabulary_rejects_neutral_words_and_sets_priority(self):
        cases = [
            ("A csomag nagy volt, de minden rendben", None),
            ("A fotó éles volt, a csomagolás sértetlen", None),
            ("A megrendelés egy ajándék volt", None),
            ("The package was large, but everything was fine", None),
            ("The photo was printed on the box", None),
            ("The delivery-delay tolerance is two days", None),
            ("I gave a review, not the product, back", None),
            ("Bought it as a gift for my son, too small", "size_small"),
            ("I gave it back because the seam opened", "defect"),
            ("Die Länge passt", None),
            ("Die Menge ist korrekt", None),
            ("Das strenge Giftstoffetikett ist unbeschädigt", None),
            ("Die Naht ist gerade", None),
            ("Das Bild ist scharf", None),
            ("Det var som forventet", None),
            ("Den kom i gavepapir", None),
            ("The admin delay code is documented", None),
            ("The product is too wide", "size_large"),
            ("Más színt vártam a fotó alapján, élőben sokkal sötétebb.", "colour"),
            ("Nem tetszik a színe élőben.", "colour"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(returns_checks.category(text), expected)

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
        [fallback] = returns_checks.summaries(self.store, outputs, "Hungarian")
        self.assertTrue(fallback["supplement_only"])
        self.assertFalse(fallback["repairable"])
        self.assertEqual(fallback["expected"], {
            "size_small": 2, "defect": 1, "colour": 1,
            "changed_mind": 1, "late": 1, "size_large": 1,
        })
        self.assertTrue(all(row[0] not in (None, "")
                            for row in self.store.table("product_categories")["rows"]))


if __name__ == "__main__":
    unittest.main()
