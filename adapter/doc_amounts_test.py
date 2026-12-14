import unittest

import doc_amounts
import vat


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
        # AI1: the VAT it does not write is its gross − net, a VAT of 27%
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 270 Ft")
        self.assertEqual((found["gross"], found["vat"], found["vat_from"], found["check"],
                          found["gross_from"]),
                         (1270, 270, doc_amounts.VAT_DERIVED, doc_amounts.CHECK_OK,
                          doc_amounts.GROSS_DOCUMENT))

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


# AG1: pdfminer's text of other calculation layouts (x451, the real one is not available)
HEAD = ["BRAMAC Tetőkalkuláció",
        "BMI Bramac Kft. · 8200 Veszprém · Adószám: 10530417\xad2\xad19", ""]


def pdf(*lines):
    return "\n".join(HEAD + list(lines) + ["", "\x0c"])


class LayoutTest(unittest.TestCase):
    def amounts(self, text):
        found = doc_amounts.read(text)
        return (found["net"], found["vat"], found["gross"], found["gross_from"])

    def test_a_gross_label_over_two_lines_and_a_soft_hyphen_after_the_amount(self):
        text = pdf("Nettó összesen:", "", "ÁFA összege:", "", "Fizetendő", "(bruttó):", "",
                   "8 095 614,\xad Ft", "", "2 185 816,\xad Ft", "", "10 281 430,\xad Ft")
        self.assertEqual(self.amounts(text),
                         (8095614, 2185816, 10281430, doc_amounts.GROSS_DOCUMENT))
        self.assertEqual(doc_amounts.read(text)["quote"],
                         "Fizetendő (bruttó): 10 281 430,\xad Ft")

    def test_labels_without_a_colon_then_their_values(self):
        text = pdf("Nettó érték", "", "423 150 Ft", "2 081 502 Ft", "",
                   "Nettó összesen", "", "ÁFA (27%)", "", "Fizetendő (bruttó)", "",
                   "2 504 652 Ft", "", "676 256 Ft", "", "3 180 908 Ft")
        self.assertEqual(self.amounts(text),
                         (2504652, 676256, 3180908, doc_amounts.GROSS_DOCUMENT))
        text = pdf("Nettó ár összesen", "", "ÁFA tartalom", "", "Bruttó ár összesen", "",
                   "76\xa0912\xa0845\xa0HUF", "", "20\xa0766\xa0468\xa0HUF", "",
                   "97\xa0679\xa0313\xa0HUF")
        self.assertEqual(self.amounts(text)[:3], (76912845, 20766468, 97679313))

    def test_a_table_column_and_a_column_of_currencies_around_the_totals(self):
        text = pdf("Nettó összesen:", "", "ÁFA összege:", "", "Fizetendő (bruttó):", "",
                   "423 150 Ft", "2 081 502 Ft", "461 104 Ft", "", "2 965 756", "",
                   "800 754", "", "3 766 510", "", "Ft", "", "Ft", "", "Ft")
        self.assertEqual(self.amounts(text),
                         (2965756, 800754, 3766510, doc_amounts.GROSS_DOCUMENT))

    def test_a_net_vat_gross_table_whose_labels_are_column_headers(self):
        # the seller's tax number is the document's largest number but no amount
        text = pdf("Összesen:", "", "Minden összeg forintban értendő.", "", "Nettó", "",
                   "185 296", "301 860", "", "ÁFA", "", "50 030", "81 502", "", "Bruttó", "",
                   "235 326", "383 362", "", "487 156", "", "131 532", "", "618 688")
        found = doc_amounts.read(text)
        self.assertEqual(self.amounts(text),
                         (487156, 131532, 618688, doc_amounts.GROSS_MATCHED))
        self.assertEqual((found["quote"], found["currency"], found["check"]),
                         ("618 688", "HUF", doc_amounts.CHECK_OK))
        # item rows alone, no amount label anywhere: nothing is made up
        self.assertIsNone(doc_amounts.read(pdf("Tétel", "100", "27", "127")))

    def test_the_gross_far_from_its_label(self):
        # "Fizetendő (bruttó)" in a box at the top; the net and VAT at the bottom
        text = pdf("Kalkuláció száma:", "", "Fizetendő (bruttó):", "", "BR\xad2021\xad0047",
                   "", "1 524 000 Ft", "", "Megnevezés", "", "Nettó összesen:", "",
                   "ÁFA 27%:", "", "1 200 000 Ft", "", "324 000 Ft")
        self.assertEqual(self.amounts(text)[:3], (1200000, 324000, 1524000))
        # the gross line's value comes before its label: net + 27% of it
        text = pdf("Nettó összesen: 1 000 000 Ft", "", "1 270 000 Ft", "",
                   "Fizetendő (bruttó)")
        self.assertEqual(self.amounts(text),
                         (1000000, 270000, 1270000, doc_amounts.GROSS_MATCHED))

    def test_a_wrong_pairing_gives_way_to_the_written_amounts_that_agree(self):
        text = pdf("Nettó összesen:", "", "ÁFA összege:", "", "Fizetendő (bruttó):", "",
                   "100 000 Ft", "", "27 000 Ft", "", "127 000 Ft", "", "Szállítás: 15 000 Ft")
        self.assertEqual(self.amounts(text)[:3], (100000, 27000, 127000))


class FallbackTest(unittest.TestCase):
    def test_the_rate_every_other_document_agrees_on_is_the_last_resort(self):
        rows = doc_amounts.collect(
            [("a/%d.pdf" % i, "Nettó összesen: %d Ft\nFizetendő (bruttó): %d Ft" % (n, g), None)
             for i, (n, g) in enumerate([(1000, 1270), (2000, 2540), (3000, 3810)])] +
            [("a/x.pdf", "Nettó összesen: 5 000 Ft", None)])["rows"]
        self.assertEqual(doc_amounts.common_rate(rows), 27.0)
        summary, detail = doc_amounts.tables(rows, "hu")[:2]
        self.assertEqual(detail["rows"][3][6:8],
                         [6350, "nettó × a többi dokumentum közös ÁFA-kulcsa"])
        self.assertEqual(dict(zip(summary["keys"], summary["rows"][0]))["gross_total"], 13970)
        # two rates: none is assumed
        rows[1] = list(rows[1])
        rows[1][3] = 2100
        self.assertIsNone(doc_amounts.common_rate(rows))

    def test_a_document_without_a_currency_counts_in_the_one_the_others_write(self):
        rows = doc_amounts.collect([("a/1.pdf", "Nettó összesen: 1 000 Ft", None),
                                    ("a/2.pdf", "Nettó összesen: 2 000", None)])["rows"]
        summary = doc_amounts.tables(rows, "en")[0]
        self.assertEqual([row[:3] + row[5:6] for row in summary["rows"]],
                         [["HUF", 2, 2, 3000]])


class VatTest(unittest.TestCase):
    """AI1: the VAT a document does not write, and the amounts that disagree."""

    def test_a_gross_minus_net_that_is_no_vat_disagrees_and_empties_the_vat_total(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 500 Ft")
        self.assertEqual((found["vat"], found["vat_from"], found["check"]),
                         (None, None, doc_amounts.CHECK_OFF))
        rows = doc_amounts.collect([
            ("a/1.pdf", "Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 500 Ft", None),
            ("a/2.pdf", "Nettó összesen: 2 000 Ft\nÁFA 27%: 540 Ft\nFizetendő (bruttó): "
                        "2 540 Ft", None)])["rows"]
        summary = doc_amounts.tables(rows, "en")[0]
        totals = dict(zip(summary["keys"], summary["rows"][0]))
        # never the VAT of a part of the documents
        self.assertEqual((totals["net_total"], totals["vat_total"], totals["gross_total"],
                          totals["checks_off"]), (3000, None, 4040, 1))

    def test_several_rates_written_the_vat_lies_between_them(self):
        found = doc_amounts.read("Tételek 5% ÁFA-val és 27% ÁFA-val\nNettó összesen: 1 000 Ft\n"
                                 "Fizetendő (bruttó): 1 200 Ft")
        self.assertEqual((found["vat"], found["check"]), (200, doc_amounts.CHECK_OK))
        found = doc_amounts.read("Az ÁFA 27%.\nNettó összesen: 1 000 Ft\n"
                                 "Fizetendő (bruttó): 1 200 Ft")
        self.assertEqual(found["check"], doc_amounts.CHECK_OFF)

    def test_the_vat_column_of_every_document_adds_up_to_its_total(self):
        rows = doc_amounts.collect([
            ("a/%d.pdf" % i, "Nettó összesen: %d Ft\nFizetendő (bruttó): %d Ft" % (n, g), None)
            for i, (n, g) in enumerate([(1000, 1270), (2000, 2540)])])["rows"]
        summary, detail = doc_amounts.tables(rows, "hu")[:2]
        totals = dict(zip(summary["keys"], summary["rows"][0]))
        self.assertEqual((totals["net_total"], totals["vat_total"], totals["gross_total"]),
                         (3000, 810, 3810))
        vat_from = detail["keys"].index("vat_from")
        self.assertEqual([row[vat_from] for row in detail["rows"]], ["bruttó − nettó"] * 2)


class AdminRatesTest(unittest.TestCase):
    """The administrator's VAT rates (vat.py): check, fill, nothing without a table."""

    def setUp(self):
        self.table = vat.RateTable(vat.clean({"home": "HU", "rates": [
            {"country": "HU", "rate": 27}, {"country": "HU", "rate": 5, "category": "reduced"},
            {"country": "SK", "rate": 20, "valid_to": "2024-12-31"},
            {"country": "SK", "rate": 23, "valid_from": "2025-01-01"}]}))

    def collect(self, *texts):
        return doc_amounts.collect([("a/%d.pdf" % i, text, None)
                                    for i, text in enumerate(texts)], rates=self.table)

    def test_the_rate_is_checked_for_the_country_and_date(self):
        rows = self.collect(
            "Nettó összesen: 1 000 Ft\nÁFA 27%: 270 Ft\nFizetendő (bruttó): 1 270 Ft",
            "IČ DPH: SK2020123456\nDátum: 2025.03.01\nNet: 1 000 EUR\nVAT: 200 EUR\n"
            "Gross: 1 200 EUR",
            "IČ DPH: SK2020123456\nDátum: 2024.03.01\nNet: 1 000 EUR\nVAT: 200 EUR\n"
            "Gross: 1 200 EUR",
            "Nettó összesen: 1 000 Ft\nÁFA 18%: 180 Ft\nFizetendő (bruttó): 1 180 Ft")["rows"]
        self.assertEqual([doc_amounts._field_of(r, "rate_check") for r in rows],
                         [vat.RATE_OK, vat.RATE_OFF, vat.RATE_OK, vat.RATE_OFF])
        self.assertEqual([r[1:4] for r in rows][1], [1000, 200, 1200])
        summary, detail = doc_amounts.tables(rows, "en")[:2]
        self.assertEqual(dict(zip(summary["keys"], summary["rows"][0]))["rates_off"], 1)
        line = dict(zip(detail["keys"], detail["rows"][3]))
        self.assertEqual((line["vat_rate"], line["rate_check"]), ("18", "not listed"))

    def test_a_missing_net_or_gross_is_filled_from_the_single_standard_rate(self):
        rows = self.collect("Nettó összesen: 1 000 Ft", "Fizetendő (bruttó): 2 540 Ft",
                            "Nettó összesen: 1 000 Ft\nIČ DPH: SK2020123456, HU12345678")["rows"]
        detail = doc_amounts.tables(rows, "en")[1]
        lines = [dict(zip(detail["keys"], row)) for row in detail["rows"]]
        self.assertEqual([(l["net"], l["vat"], l["gross"]) for l in lines],
                         [(1000, 270, 1270), (2000, 540, 2540), (1000, None, None)])
        admin = doc_amounts.label(doc_amounts.FROM_ADMIN, "en")
        self.assertEqual((lines[0]["gross_from"], lines[1]["net_from"], lines[1]["vat_from"]),
                         (admin, admin, admin))

    def test_without_a_table_nothing_changes(self):
        texts = [("a/1.pdf", "Nettó összesen: 1 000 Ft", None),
                 ("a/2.pdf", "Nettó összesen: 1 000 Ft\nÁFA 18%: 180 Ft\n"
                             "Fizetendő (bruttó): 1 180 Ft", None)]
        plain = doc_amounts.tables(doc_amounts.collect(texts)["rows"], "en")
        empty = doc_amounts.tables(doc_amounts.collect(texts, rates=vat.RateTable())["rows"],
                                   "en")
        self.assertEqual(plain, empty)
        self.assertNotIn("rate_check", plain[1]["keys"])
        self.assertIsNone(dict(zip(plain[1]["keys"], plain[1]["rows"][0]))["gross"])


# AI1: an offer whose product is priced and whose installation is written "from"
# (pdfminer: the labels in a block, then the values; a value column with "-tól")
OFFER = "\n".join([
    "Árajánlat napelem szettre", "Nettó ár:", "", "27% ÁFA:", "", "Bruttó ár:", "",
    "Megnevezés", "Panel", "1 000 000 Ft", "", "270 000 Ft", "", "1 270 000 Ft", "",
    "TELEPÍTÉSI KÖLTSÉG",
    "Szerelés díja, tájékoztató jellegű, a helyszíni felmérés alapján pontosítjuk.",
    "NETTÓ ÖSSZESEN", "", "27% ÁFA:", "", "ÁTLAGOS BRUTTÓ KTSG", "",
    "50 000 Ft", "", "150 000 Ft     -tól", "", "200 000 Ft     -tól", "",
    "54 000 Ft     -tól", "", "254 000 Ft     -tól", "",
    "Hatályos: 2021. május 1-től", "min. 1 db/szarufaköz"])


class MinimumTest(unittest.TestCase):
    def test_a_second_block_written_from_is_added_at_its_minimum(self):
        found = doc_amounts.read(OFFER)
        self.assertEqual((found["net"], found["vat"], found["gross"], found["minimum"],
                          found["check"]), (1200000, 324000, 1524000, 254000,
                                            doc_amounts.CHECK_OK))

    def test_from_on_the_line_of_its_label_in_any_language(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nBruttó összesen: 1 270 Ft\n"
                                 "Szerelés nettó: 200 Ft-tól\nSzerelés bruttó: 254 Ft-tól")
        self.assertEqual((found["net"], found["gross"], found["minimum"]), (1200, 1524, 254))
        found = doc_amounts.read("Net total: 1,000.00 EUR\nVAT 25%: 250.00 EUR\n"
                                 "Total incl. VAT: 1,250.00 EUR\n"
                                 "Installation, net: from 400.00 EUR\n"
                                 "Installation incl. VAT: from 500.00 EUR")
        self.assertEqual((found["net"], found["vat"], found["gross"], found["minimum"]),
                         (1400, 350, 1750, 500))
        found = doc_amounts.read("Nettobetrag: 1.000,00 €\nGesamtbetrag brutto: 1.190,00 €\n"
                                 "Montage netto: ab 100,00 €\nMontage brutto: ab 119,00 €")
        self.assertEqual((found["gross"], found["minimum"]), (1309, 119))

    def test_minimum_amounts_that_disagree_leave_the_total_unknown(self):
        found = doc_amounts.read("Nettó összesen: 1 000 Ft\nBruttó összesen: 1 270 Ft\n"
                                 "Szerelés nettó: 200 Ft-tól\nSzerelés bruttó: 900 Ft-tól")
        self.assertEqual((found["gross"], found["minimum"], found["check"]),
                         (1270, None, doc_amounts.CHECK_OFF))

    def test_a_date_or_a_quantity_from_is_no_minimum_amount(self):
        found = doc_amounts.read("Érvényes 2021. május 1-től.\nmin. 1 db/szarufaköz\n"
                                 "Szállítás 50 000 Ft-tól ingyenes.\n"
                                 "Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 270 Ft")
        self.assertEqual((found["gross"], found["minimum"]), (1270, None))

    def test_the_documents_with_a_minimum_are_counted_and_marked(self):
        rows = doc_amounts.collect([("a/1.pdf", OFFER, None), ("a/2.pdf", HU_QUOTE, None)])["rows"]
        summary, detail = doc_amounts.tables(rows, "hu")[:2]
        totals = dict(zip(summary["keys"], summary["rows"][0]))
        self.assertEqual((totals["gross_total"], totals["open_totals"], totals["checks_off"]),
                         (1524000 + 6931848, 1, 0))
        minimum = detail["keys"].index("minimum")
        self.assertEqual([row[minimum] for row in detail["rows"]], [254000, None])
        self.assertEqual(detail["columns"][minimum], "Ebből legalább (\u201e-tól\u201d összegek)")


def calculation(number, customer, date, net, gross):
    return "\n".join(["Kalkuláció száma: %s" % number, "Vevő: %s" % customer,
                      "Dátum: %s" % date, "Nettó összesen: %s Ft" % net,
                      "Fizetendő (bruttó): %s Ft" % gross])


class DuplicatesTest(unittest.TestCase):
    def test_a_copy_is_a_duplicate_a_reissue_under_a_number_of_its_own_is_similar(self):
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
        summary, _, listed, alike = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual(summary["rows"], [["HUF", 5, 5, 0, 0, 9000, 2430, 11430, 0, 0, 0, 1,
                                            8000, 10160]])
        self.assertEqual(listed["step"], "document_duplicates")
        self.assertEqual([(row[0], row[1], row[2], row[8]) for row in listed["rows"]], [
            (1, "a/k1.pdf", None, "első"),
            (1, "a/k1 (1).pdf", "azonos szám", "ismétlődés")])
        self.assertEqual(alike["step"], "document_similar")
        self.assertEqual(alike["name"], "Hasonló dokumentumok (nem ismétlődések, beszámítva)")
        self.assertEqual([(row[0], row[1], row[2]) for row in alike["rows"]], [
            (1, "a/k2.pdf", None), (1, "a/k9.pdf", "azonos tartalom, saját számmal")])

    def test_a_calculation_issued_again_on_another_day_repeats_it(self):
        found = doc_amounts.collect([
            ("a/k1.pdf", calculation("BR-2021-0001", "Kiss Kft.", "2021.05.01.", "1 000 000",
                                     "1 270 000"), None),
            ("a/k7.pdf", calculation("BR-2021-0001", "Kiss Kft.", "2021.05.03.", "1 000 000",
                                     "1 270 000"), None),
            # the same amounts for another customer are another calculation
            ("a/k8.pdf", calculation("BR-2021-0008", "Nagy Bt.", "2021.05.03.", "1 000 000",
                                     "1 270 000"), None)])
        summary, _, listed = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual([(row[1], row[2]) for row in listed["rows"]],
                         [("a/k1.pdf", None), ("a/k7.pdf", "azonos szám")])
        self.assertEqual(summary["rows"][0][-3:], [1, 2000000, 2540000])

    def offer(self, colour, prices="BRUTTÓ LISTAÁR", day="május 3.", extra=()):
        return "\n".join(["Előzetes árkalkuláció", "2021/4711/2", "2021. %s" % day,
                          "Fém ereszcsatorna %s" % colour, prices,
                          "Fém ereszcsatorna NA150 4m %s" % colour.lower(),
                          "Fém lefolyócső NA100 3m %s" % colour.lower(), "3 db",
                          "Nettó összesen", "Fizetendő (bruttó)", "100 000 Ft", "127 000 Ft"]
                         + list(extra))

    def test_saying_the_same_is_a_duplicate_another_colour_with_the_same_amounts_is_not(self):
        found = doc_amounts.collect([
            ("a/antracit.pdf", self.offer("Antracit"), None),
            # issued again a week later, the prices listed net, with a retailer's block
            ("a/antracit_0510.pdf", self.offer("Antracit", "NETTÓ LISTAÁR", "május 10.",
                                               ["KERESKEDŐ", "Tető Kft.", "06 1 234 5678"]),
             None),
            # another colour of the same offer, by chance the same amounts
            ("a/voros.pdf", self.offer("Vörös"), None)])
        summary, _, listed, alike = doc_amounts.tables(found["rows"], "en")
        self.assertEqual([(row[1], row[2]) for row in listed["rows"]],
                         [("a/antracit.pdf", None),
                          ("a/antracit_0510.pdf", "same net and gross, same wording")])
        self.assertEqual([(row[1], row[2]) for row in alike["rows"]],
                         [("a/antracit.pdf", None),
                          ("a/voros.pdf", "same amounts, other content")])
        self.assertEqual(summary["rows"][0][-3:], [1, 200000, 254000])

    def test_a_document_saying_more_than_another_on_both_sides_is_not_its_duplicate(self):
        found = doc_amounts.collect([
            ("a/1.pdf", self.offer("Antracit", extra=["Szállítással"]), None),
            ("a/2.pdf", self.offer("Antracit", extra=["Helyszíni átvétellel"]), None)])
        tables = doc_amounts.tables(found["rows"], "en")
        self.assertEqual(tables[0]["rows"][0][-3:], [0, 200000, 254000])
        self.assertEqual([t["step"] for t in tables],
                         ["document_amount_totals", "document_amounts", "document_similar"])

    def test_documents_without_a_number_are_compared_on_their_amounts(self):
        found = doc_amounts.collect([("a/%d.pdf" % i, "Nettó összesen: %d Ft" % (i * 1000), None)
                                     for i in range(1, 4)])
        summary = doc_amounts.tables(found["rows"], "en")[0]
        self.assertEqual(summary["rows"][0][-3:], [0, 6000, None])
        self.assertEqual([t["step"] for t in doc_amounts.tables(found["rows"], "en")],
                         ["document_amount_totals", "document_amounts"])
        # asked about, the duplicates' table says there is none
        listed = doc_amounts.tables(found["rows"], "hu", duplicates_asked=True)[2]
        self.assertEqual(listed["step"], "document_duplicates")
        self.assertEqual(listed["rows"][0][:2], [None, doc_amounts.label("no_duplicates", "hu")])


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
        summary, detail, alike, missing = doc_amounts.tables(found["rows"], "hu")
        self.assertEqual(summary["name"], "A dokumentumok darabszáma és összegei")
        self.assertEqual(summary["columns"][1], "Dokumentumok")
        # AI20: the two quotes share their number, not their gross: each is counted
        self.assertEqual(summary["rows"], [["HUF", 4, 2, 1, 1, 10916296, 2947400,
                                            13863706, 1, 0, 0, 0, 10916296, 13863706]])
        self.assertEqual([row[0] for row in detail["rows"]],
                         ["a/1.pdf", "a/2.pdf", "a/3.pdf", "a/4.pdf"])
        self.assertEqual(detail["rows"][0][1:4], ["AJ/2021/0007", None, None])
        # 44/2 measurement: a value's label shadowed the column's ("a dokumentum bruttó sora")
        self.assertEqual([detail["columns"][0], alike["columns"][1], missing["columns"][0]],
                         ["Dokumentum"] * 3)
        self.assertEqual(detail["rows"][0][7], "a dokumentum bruttó sora")
        self.assertEqual([(row[1], row[2]) for row in alike["rows"]],
                         [("a/1.pdf", None), ("a/2.pdf", "azonos szám, eltérő összeg")])
        self.assertEqual(missing["name"], "Nem feldolgozható fájlok")
        self.assertEqual(missing["rows"], [["a/3.pdf", "nincs szöveg (szkennelt?)"],
                                           ["a/4.pdf", "nincs címkézett összeg"]])

    def test_too_few_amounts_are_not_worth_a_table(self):
        found = doc_amounts.collect([("a/%d.txt" % i, "jegyzet", None) for i in range(5)] +
                                    [("a/x.pdf", HU_QUOTE, None), ("a/y.pdf", HU_QUOTE, None)])
        self.assertFalse(doc_amounts.worth(found))


if __name__ == "__main__":
    unittest.main()
