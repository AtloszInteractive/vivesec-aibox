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


# pdfminer's text of a calculation whose values stand in a right-aligned column (AF3):
# the labels come in a block, a column header and a table column, then the values
BLOCK_QUOTE = "\n".join([
    "BRAMAC Tetőkalkuláció",
    "Kalkuláció száma:", "", "BR\u00ad2021\u00ad0017", "",
    "Dátum:", "", "Vevő:", "", "Értékesítő:", "", "Megnevezés", "",
    "2021.04.27.", "", "Balaton Tető Kft.", "", "Seregi Albert", "",
    "Tetőléc 5x5 cm", "Bramac Max 7° alapcserép", "",
    "A szállítás díja a nettó anyagár 2%\u00ada.", "",
    "Mennyiség", "", "70 fm", "77 db", "", "Egységár", "", "563 Ft", "421 Ft", "",
    "Nettó összesen:", "", "ÁFA 27%:", "", "Fizetendő (bruttó):", "",
    "Nettó érték", "", "39 410 Ft", "32 417 Ft", "",
    "15 175 549 Ft", "", "4 097 398 Ft", "", "19 272 947 Ft", "", "\x0c",
])


class BlockTest(unittest.TestCase):
    def test_values_below_their_labels_after_a_table_column(self):
        found = doc_amounts.read(BLOCK_QUOTE)
        self.assertEqual((found["net"], found["vat"], found["gross"]),
                         (15175549, 4097398, 19272947))
        self.assertEqual((found["check"], found["gross_from"]),
                         (doc_amounts.CHECK_OK, doc_amounts.GROSS_DOCUMENT))
        self.assertEqual(found["quote"], "Fizetendő (bruttó): 19 272 947 Ft")
        ident = doc_amounts.identify(doc_amounts._read(BLOCK_QUOTE)[1], BLOCK_QUOTE)
        self.assertEqual((ident["number"], ident["customer"], ident["date"]),
                         ("BR-2021-0017", "Balaton Tető Kft.", "2021-04-27"))

    def test_the_first_values_of_a_block_when_no_amount_follows_them(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\n\nÁFA összege:\n\n"
                                 "Fizetendő összeg (bruttó):\n\n270 Ft\n\n1 270 Ft\n\n"
                                 "Köszönjük megrendelését.")
        self.assertEqual((found["net"], found["vat"], found["gross"]), (1000, 270, 1270))

    def test_a_column_header_is_no_label_of_the_amounts_below_it(self):
        found = doc_amounts.read("Nettó érték\n\n100 Ft\n200 Ft\n300 Ft\n\nÖsszesen 600 Ft")
        self.assertIsNone(found)

    def test_the_gross_line_without_a_vat_line(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 270 Ft")
        self.assertEqual((found["gross"], found["check"], found["gross_from"]),
                         (1270, None, doc_amounts.GROSS_DOCUMENT))

    def test_without_a_gross_line_it_is_computed_from_the_document_only(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nÁFA összege: 270 Ft")
        self.assertEqual((found["gross"], found["gross_from"]),
                         (1270, doc_amounts.GROSS_NET_VAT))
        found = doc_amounts.read("Az árak 27% ÁFA nélkül értendők.\nNettó összesen: 1 000 Ft")
        self.assertEqual((found["gross"], found["gross_from"]),
                         (1270, doc_amounts.GROSS_RATE))
        # no rate written: no gross, never an assumed one
        found = doc_amounts.read("Nettó összesen: 1 000 Ft")
        self.assertEqual((found["gross"], found["gross_from"]), (None, None))


def calculation(number, customer, date, net, gross):
    return "\n".join(["Kalkuláció száma: %s" % number, "Vevő: %s" % customer,
                      "Dátum: %s" % date, "Nettó összesen: %s Ft" % net,
                      "Fizetendő (bruttó): %s Ft" % gross])


class DuplicatesTest(unittest.TestCase):
    def test_a_copy_and_a_reissue_are_duplicates_and_left_out_of_the_unique_totals(self):
        found = doc_amounts.collect([
            ("a/k1 (1).pdf", calculation("BR\u00ad2021\u00ad0001", "Kiss Kft.", "2021.05.01.",
                                         "1 000", "1 270") + "\nmásolat", None),
            ("a/k1.pdf", calculation("BR-2021-0001", "Kiss Kft.", "2021.05.01.", "1 000",
                                     "1 270"), None),
            ("a/k2.pdf", calculation("BR-2021-0002", "Nagy Bt.", "2021.06.01.", "2 000",
                                     "2 540"), None),
            ("a/k9.pdf", calculation("BR-2021-0900", "Nagy Bt.", "2021. június 1.", "2 000",
                                     "2 540"), None),
            ("a/k3.pdf", calculation("BR-2021-0003", "Nagy Bt.", "2021.06.01.", "3 000",
                                     "3 810"), None),
        ])
        summary, _, listed = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual(summary["rows"], [["HUF", 5, 5, 0, 0, 9000, None, 11430, 0, 0, 2,
                                            6000, 7620]])
        self.assertEqual(listed["step"], "document_duplicates")
        self.assertEqual([(row[0], row[1], row[2], row[8]) for row in listed["rows"]], [
            (1, "a/k1.pdf", None, "első"),
            (1, "a/k1 (1).pdf", "azonos szám", "ismétlődés"),
            (2, "a/k2.pdf", None, "első"),
            (2, "a/k9.pdf", "azonos ügyfél, dátum és összeg", "ismétlődés")])

    def test_documents_that_cannot_be_told_apart_leave_the_duplicates_unknown(self):
        found = doc_amounts.collect([("a/%d.pdf" % i, "Nettó összesen: %d Ft" % (i * 100), None)
                                     for i in range(1, 4)])
        summary = doc_amounts.tables(found["rows"], "en")[0]
        self.assertEqual(summary["rows"][0][-3:], [None, None, None])
        self.assertEqual([t["step"] for t in doc_amounts.tables(found["rows"], "en")],
                         ["document_amount_totals", "document_amounts"])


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
        summary, detail, listed, missing = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual(summary["name"], "A dokumentumok darabszáma és összegei")
        self.assertEqual(summary["columns"][1], "Dokumentumok")
        # the two quotes share their number: the second is a duplicate
        self.assertEqual(summary["rows"], [["HUF", 4, 2, 1, 1, 10916296, 2947400,
                                            13863706, 1, 0, 1, 5458148, 6931848]])
        self.assertEqual([row[0] for row in detail["rows"]],
                         ["a/1.pdf", "a/2.pdf", "a/3.pdf", "a/4.pdf"])
        self.assertEqual(detail["rows"][0][1:4], ["AJ/2021/0007", None, None])
        # 44/2 measurement: a value's label shadowed the column's ("a dokumentum bruttó sora")
        self.assertEqual([detail["columns"][0], listed["columns"][1], missing["columns"][0]],
                         ["Dokumentum"] * 3)
        self.assertEqual(detail["rows"][0][7], "a dokumentum bruttó sora")
        self.assertEqual([row[1] for row in listed["rows"]], ["a/1.pdf", "a/2.pdf"])
        self.assertEqual(missing["name"], "Nem feldolgozható fájlok")
        self.assertEqual(missing["rows"], [["a/3.pdf", "nincs szöveg (szkennelt?)"],
                                           ["a/4.pdf", "nincs címkézett összeg"]])

    def test_too_few_amounts_are_not_worth_a_table(self):
        found = doc_amounts.collect([("a/%d.txt" % i, "jegyzet", None) for i in range(5)] +
                                    [("a/x.pdf", HU_QUOTE, None), ("a/y.pdf", HU_QUOTE, None)])
        self.assertFalse(doc_amounts.worth(found))


if __name__ == "__main__":
    unittest.main()
