import unittest

import doc_amounts


HU_QUOTE = "\n".join([
    "Árajánlat – ajánlat száma: AJ/2021/0007",
    "Tétel | Mennyiség | Egységár | Összeg",
    "Cserép | 120 m2 | 4\u00a0500 Ft | 540\u00a0000 Ft",
    "Nettó\u00a0összesen:\u00a05\u00a0458\u00a0148\u00a0Ft",
    "ÁFA\u00a0(27%):\u00a01\u00a0473\u00a0700\u00a0Ft",
    "Bruttó\u00a0összesen:\u00a06\u00a0931\u00a0848\u00a0Ft",
    "Szállítás a helyszínre a nettó ár 2%-a.",
])


class ReadTest(unittest.TestCase):
    def test_hungarian_totals_with_no_break_spaces_and_a_vat_rate(self):
        found = doc_amounts.read(HU_QUOTE)
        self.assertEqual((found["net"], found["vat"], found["gross"]),
                         (5458148, 1473700, 6931848))
        self.assertEqual(found["currency"], "HUF")
        self.assertEqual(found["check"], doc_amounts.CHECK_OK)
        self.assertIn("6\u00a0931\u00a0848", found["quote"])

    def test_english_and_german_number_formats(self):
        found = doc_amounts.read("Subtotal: 1,234.50 EUR\nVAT 25%: 308.63 EUR\n"
                                 "Total incl. VAT: 1,543.13 EUR")
        self.assertEqual((found["net"], found["vat"], found["gross"]),
                         (1234.5, 308.63, 1543.13))
        self.assertEqual(found["currency"], "EUR")
        found = doc_amounts.read("Nettobetrag 10.000,00 €\nMwSt. 19 % 1.900,00 €\n"
                                 "Gesamtbetrag brutto 11.900,00 €")
        self.assertEqual((found["net"], found["vat"], found["gross"]), (10000, 1900, 11900))

    def test_the_total_line_wins_over_an_item_line_and_a_mismatch_is_marked(self):
        found = doc_amounts.read("Bruttó egységár: 1 000 Ft\nNettó összesen: 800 Ft\n"
                                 "ÁFA: 216 Ft\nBruttó összesen: 1 100 Ft")
        self.assertEqual(found["gross"], 1100)
        self.assertEqual(found["check"], doc_amounts.CHECK_OFF)

    def test_no_labelled_amount(self):
        self.assertIsNone(doc_amounts.read("A nettó ár 2%-a a szállítás.\nKelt: 2021.05.05."))
        self.assertIsNone(doc_amounts.read(""))


class TablesTest(unittest.TestCase):
    def found(self):
        return doc_amounts.collect([
            ("a/1.pdf", HU_QUOTE, None),
            ("a/2.pdf", HU_QUOTE.replace("6\u00a0931\u00a0848", "6\u00a0931\u00a0858"), None),
            ("a/3.pdf", "", "No text layer (scanned)"),
            ("a/4.pdf", "Kísérőlevél, összeg nélkül.", None),
            ("a/list.xlsx", "Bruttó: 5", None),
        ])

    def test_every_document_counted_and_the_totals_computed_by_the_code(self):
        found = self.found()
        self.assertEqual((found["documents"], found["amounts"]), (4, 2))
        self.assertTrue(doc_amounts.worth(found))
        summary, detail, missing = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual(summary["name"], "A dokumentumok darabszáma és összegei")
        self.assertEqual(summary["rows"], [["HUF", 4, 2, 1, 1, 10916296, 2947400,
                                            13863706, 1]])
        self.assertEqual([row[0] for row in detail["rows"]],
                         ["a/1.pdf", "a/2.pdf", "a/3.pdf", "a/4.pdf"])
        self.assertEqual(missing["rows"], [["a/3.pdf", "nincs szöveg (szkennelt?)"],
                                           ["a/4.pdf", "nincs címkézett összeg"]])

    def test_too_few_amounts_are_not_worth_a_table(self):
        found = doc_amounts.collect([("a/%d.txt" % i, "jegyzet", None) for i in range(5)] +
                                    [("a/x.pdf", HU_QUOTE, None), ("a/y.pdf", HU_QUOTE, None)])
        self.assertFalse(doc_amounts.worth(found))


if __name__ == "__main__":
    unittest.main()
