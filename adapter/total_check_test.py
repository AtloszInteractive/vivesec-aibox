"""A stated total held to the items an answer lists above it (53/2, AK10).

  Push-Location adapter; python -m unittest total_check_test; Pop-Location
"""
import unittest

import total_check

ORDERS = ("Orders of Acme Ltd:\n"
          "- PO-1001 (2026-03-02): USD 2,472\n"
          "- PO-1002 (2026-03-09): USD 4,917\n"
          "- PO-1003 (2026-03-12): USD 1,556\n"
          "- PO-1004 (2026-03-20): USD 5,056\n\n"
          "**Total net amount: USD 13,999**")
TABLE = ("| Order | Date | Net (USD) |\n|---|---|---|\n"
         "| PO-1001 | 2026-03-02 | 2,472 |\n| PO-1002 | 2026-03-09 | 4,917 |\n"
         "| PO-1003 | 2026-03-12 | 1,556 |\n| PO-1004 | 2026-03-20 | 5,056 |\n\n"
         "Total net amount: USD 13,999")


class TotalCheckTest(unittest.TestCase):
    def test_the_demo_box_total_of_four_orders_is_set_to_their_sum(self):
        for text in (ORDERS, TABLE):
            self.assertEqual([("13,999", "14,001")],
                             [w[:2] for w in total_check.found(text)], text)
            fixed, set_right = total_check.fix(text)
            self.assertIn("USD 14,001", fixed)
            self.assertEqual([("13,999", "14,001")], set_right)
            self.assertEqual([], total_check.found(fixed))

    def test_a_total_row_of_a_table_and_other_number_writings(self):
        row = ("| Order | Qty | Net |\n|---|---|---|\n| PO-1 | 3 | 2 472 USD |\n"
               "| PO-2 | 5 | 4 917 USD |\n| **Összesen** | 8 | **7 398 USD** |")
        self.assertEqual([("7 398", "7 389")], [w[:2] for w in total_check.found(row)])
        german = "- Auftrag 1: 1.250,50 EUR\n- Auftrag 2: 2.000,00 EUR\nGesamtsumme: 3.200,50 EUR"
        self.assertEqual([("3.200,50", "3.250,50")],
                         [w[:2] for w in total_check.found(german)])

    def test_totals_that_hold_or_cover_more_are_left_alone(self):
        for text in (
                "- R-1: 2 472 Ft\n- R-2: 4 917 Ft\nÖsszesen: 7 389 Ft",
                # an item's own amount is no total
                "- R-1, nettó összeg: 1 000 Ft\n- R-2, nettó összeg: 2 000 Ft\n"
                "- R-3, nettó összeg: 5 000 Ft",
                # a subtotal above, a cancelled item left out as said, a count
                "A:\n- x: 100 USD\n- y: 200 USD\nSubtotal A: 300 USD\nB:\n- z: 50 USD\n"
                "- w: 50 USD\nTotal: 400 USD",
                "- PO-1: USD 100\n- PO-2 (cancelled): USD 50\n- PO-3: USD 25\n"
                "Total without the cancelled order: USD 125",
                "- PO-1: USD 100\n- PO-2: USD 50\nTotal: 2 orders",
                # a calculation written out is arith_check's
                "- PO-1: USD 100\n- PO-2: USD 50\nTotal: 100 + 50 = 160 USD",
                # source markers are no figures (live run: [#1]..[#4] read as four totals)
                "| Order | Date | Net Amount (USD) |\n|---|---|---|\n"
                "| PO-1001 [#1] | 2026-03-10 | 2,472.00 |\n| PO-1002 [#2] | 2026-04-11 | "
                "4,917.00 |\n\nTotal net amount: 7,389.00 USD [#1][#2]"):
            self.assertEqual([], total_check.found(text), text)
        # a total the sources write (the register's own sum over more orders)
        self.assertEqual([], total_check.found(ORDERS, ["Net total of Acme: 13,999 USD"]))


if __name__ == "__main__":
    unittest.main()
