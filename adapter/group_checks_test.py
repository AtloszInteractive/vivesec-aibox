import unittest

import group_checks
from tablestore import TableStore

# tickets of a production line: lots L1 (Hanság) and L2 (Rába); four tickets have no lot
# and the suppliers of those four differ
TICKETS = [
    ["J01", "Hanság", "L1", 10, "2026-10-01"], ["J02", "Rába", "L2", 20, "2026-10-02"],
    ["J03", "Hanság", None, 30, "2026-10-03"], ["J04", "Hanság", "L1", 40, "2026-10-04"],
    ["J05", "Rába", "L2", 50, "2026-10-05"], ["J06", "Rába", "", 60, "2026-10-06"],
    ["J07", "Hanság", "L1", 70, "2026-10-07"], ["J08", "Rába", "L2", 80, "2026-10-08"],
    ["J09", "Kisalföld", None, 90, "2026-10-09"], ["J10", "Hanság", "L1", 100, "2026-10-10"],
    ["J11", "Rába", "L2", 110, "2026-10-11"], ["J12", "Hanság", None, 120, "2026-10-12"],
]


class GroupChecksTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("jegyek", ["Jegy", "Beszállító", "Lot", "Állásidő perc", "Dátum"],
                        TICKETS, source={"path": "/storage/drives/d/hibajegyek.csv"})

    def groups(self, sql, title="Lotok"):
        self.store.query(sql, name="t")
        return group_checks.groups(self.store, [{"title": title, "table": "t"}])

    def test_the_rows_with_no_lot_as_a_group_with_another_lots_supplier(self):
        # AJ3 (.64, 13:09): the 18 tickets with no lot were a third "lot", Hanság's
        found = self.groups(
            "SELECT lot, MAX(beszallito) AS beszallito, COUNT(*) AS db, "
            "SUM(allasido_perc) AS perc, MAX(datum) AS utolso FROM jegyek GROUP BY lot "
            "ORDER BY perc DESC")
        self.assertEqual(len(found), 1)
        group = found[0]
        self.assertEqual((group["column"], group["source_label"], group["blank"],
                          group["file"], group["unmarked"], group["marked"]),
                         ("lot", "Lot", 4, "hibajegyek.csv", [0], []))
        # the supplier is the lot's attribute; the last date is a figure of the group's rows
        self.assertEqual(group["inherited"], [{"row": 0, "column": "beszallito",
                                               "value": "Rába", "label": "Beszállító"}])

        changed = group_checks.mend(self.store, found, "hu")
        self.assertEqual(sorted((column, new) for _, column, _, _, new in changed),
                         [("beszallito", None), ("lot", "(nincs megadva)")])
        self.assertEqual(self.store.table("t")["rows"][0][:4], ["(nincs megadva)", None, 4, 300])
        again = group_checks.groups(self.store, [{"title": "Lotok", "table": "t"}])
        self.assertEqual((again[0]["unmarked"], again[0]["marked"], again[0]["inherited"]),
                         ([], [0], []))
        self.assertEqual(group_checks.note(again[0], "hu"),
                         "A(z) \u201eLot\u201d oszlop 4 sorban üres (hibajegyek.csv): ezek a "
                         "sorok egyik csoporthoz sem tartoznak; a(z) \u201eLotok\u201d tábla "
                         "külön, \u201e(nincs megadva)\u201d sorként mutatja őket.")

    def test_the_rows_with_no_lot_left_out_are_counted_in_the_note(self):
        found = self.groups(
            "SELECT lot AS \"Lot\", beszallito AS \"Beszállító\", SUM(allasido_perc) AS perc "
            "FROM jegyek WHERE lot IS NOT NULL AND trim(lot) <> '' GROUP BY 1, 2")
        self.assertEqual([(g["unmarked"], g["marked"], g["inherited"]) for g in found],
                         [([], [], [])])
        self.assertEqual(group_checks.note(found[0], "en"),
                         "The column \u201cLot\u201d is empty in 4 rows of hibajegyek.csv: they "
                         "belong to no group of their own and are not counted in the table "
                         "\u201cLotok\u201d.")

    def test_a_group_that_says_it_has_no_lot_is_marked(self):
        found = self.groups(
            "SELECT COALESCE(NULLIF(lot, ''), 'No lot') AS lot, COUNT(*) AS db FROM jegyek "
            "GROUP BY 1")
        self.assertEqual((found[0]["unmarked"], found[0]["marked"], found[0]["inherited"]),
                         ([], [2], []))
        self.assertIn("\u201cNo lot\u201d", group_checks.note(found[0], "en"))

    def test_a_listing_or_a_grouping_by_another_column_is_not_judged(self):
        self.assertEqual(self.groups("SELECT jegy, lot, allasido_perc FROM jegyek"), [])
        self.assertEqual(self.groups(
            "SELECT beszallito, SUM(allasido_perc) AS perc FROM jegyek GROUP BY beszallito"), [])
        # the tickets of each lot, listed: a key repeats, no breakdown by it
        self.assertEqual(self.groups(
            "SELECT lot, jegy, MAX(allasido_perc) AS perc FROM jegyek GROUP BY lot, jegy"), [])


if __name__ == "__main__":
    unittest.main()
