import unittest

import net_gross

OFFERS = [
    {"text": "Árajánlat 2021/014 – Villas Kft.\nNettó összesen: 1 250 000 Ft\n"
             "ÁFA (27%): 337 500 Ft\nBruttó összesen: 1 587 500 Ft"},
    {"text": "Árajánlat 2021/015\nNettó összesen: 480 000 Ft\nÁFA (27%): 129 600 Ft\n"
             "Bruttó összesen: 609 600 Ft"},
]

SWAPPED = """| Ajánlat | Nettó (Ft) | ÁFA | Bruttó (Ft) |
|---|---|---|---|
| 2021/014 | 1 587 500 | 27% | 1 250 000 |
| 2021/015 | 480 000 | 27% | 609 600 |

A forrásban a nettó és bruttó feliratok felcseréltnek tűnnek. Összesen két ajánlat."""


class FoundTest(unittest.TestCase):
    def test_a_net_above_its_gross_and_the_blame_are_found(self):
        items = net_gross.found(SWAPPED, OFFERS)
        self.assertEqual([(k, label) for k, label, *_ in items][:1], [("row", "2021/014")])
        self.assertEqual(items[0][2:4], (1587500.0, 1250000.0))
        self.assertEqual(items[1][0], "blame")
        self.assertIn("felcseréltnek", items[1][1])
        self.assertIn("2021/014", net_gross.rule(items))
        self.assertIn("labels are swapped", net_gross.rule(items))

    def test_a_right_answer_and_unaccented_labels(self):
        right = SWAPPED.replace("1 587 500 | 27% | 1 250 000", "1 250 000 | 27% | 1 587 500")
        self.assertEqual(net_gross.found(right.split("\n\n")[0], OFFERS), [])
        bare = right.split("\n\n")[0].replace("Nettó", "netto").replace("Bruttó", "brutto")
        self.assertEqual(net_gross.found(bare, OFFERS), [])
        self.assertEqual(len(net_gross.found(
            SWAPPED.split("\n\n")[0].replace("Nettó", "netto").replace("Bruttó", "brutto"),
            OFFERS)), 1)

    def test_a_gross_that_is_not_the_net_plus_its_vat(self):
        rows = "| Ajánlat | Nettó | ÁFA | Bruttó |\n|---|---|---|---|\n| A | 100 000 | 27% | 110 000 |"
        self.assertEqual(net_gross.found(rows)[0][4], 27.0)
        amount = "| Ajánlat | Net | VAT | Gross |\n|---|---|---|---|\n| A | 100 000 | 27 000 | 127 000 |"
        self.assertEqual(net_gross.found(amount), [])
        self.assertEqual(len(net_gross.found(amount.replace("127 000 |", "137 000 |"))), 1)

    def test_a_line_that_writes_both(self):
        self.assertEqual(len(net_gross.found(
            "A 2021/014 ajánlat nettó 1 587 500 Ft, bruttó 1 250 000 Ft.")), 1)
        self.assertEqual(net_gross.found(
            "A 2021/014 ajánlat nettó 1 250 000 Ft, bruttó 1 587 500 Ft (27% ÁFA)."), [])
        self.assertEqual(net_gross.found("Mennyi a nettó árrés? 2021-ben 15%."), [])
        # 42/6 measurement: a figure further on and a citation are not the labelled amounts
        self.assertEqual(net_gross.found(
            "A legmagasabb nettó értékű ajánlat az **AJ-2021/031** (7 304 100 Ft nettó / "
            "9 276 207 Ft bruttó) [#5], míg a legalacsonyabb az **AJ-2021/019** (385 800 Ft "
            "nettó / 489 966 Ft bruttó) [#3]."), [])

    def test_the_blame_stands_when_a_source_is_itself_inverted(self):
        inverted = [{"text": "Nettó: 900 000 Ft\nBruttó: 800 000 Ft"}]
        self.assertEqual([k for k, *_ in net_gross.found(
            "A forrás feliratai felcseréltnek tűnnek.", inverted)], [])
        self.assertEqual([k for k, *_ in net_gross.found(
            "A forrás feliratai felcseréltnek tűnnek.", OFFERS)], ["blame"])


class FixTest(unittest.TestCase):
    def test_the_swapped_row_is_set_back_and_the_blame_goes(self):
        fixed, swapped = net_gross.fix(SWAPPED, OFFERS)
        self.assertEqual(swapped, ["2021/014"])
        self.assertIn("| 2021/014 | 1 250 000 | 27% | 1 587 500 |", fixed)
        self.assertNotIn("felcserélt", fixed)
        self.assertIn("Összesen két ajánlat.", fixed)
        self.assertEqual(net_gross.found(fixed, OFFERS), [])
        self.assertIn("„2021/014”", net_gross.fixed_note(swapped, "Hungarian"))

    def test_figures_not_in_the_sources_stay_and_are_noted(self):
        fixed, swapped = net_gross.fix(SWAPPED, [])
        self.assertEqual(swapped, [])
        self.assertIn("| 2021/014 | 1 587 500 | 27% | 1 250 000 |", fixed)
        note = net_gross.note(net_gross.found(fixed, []), "Hungarian")
        self.assertIn("„2021/014” soránál a nettó (1 587 500)", note)


if __name__ == "__main__":
    unittest.main()
