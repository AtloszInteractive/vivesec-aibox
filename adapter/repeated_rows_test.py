import unittest

import repeated_rows
from tablestore import TableStore

ITEMS = ["Tétel", "Dátum", "Bizonylatszám", "Összeg (Ft)"]
# a claim that holds one voucher twice (the trap): the files hold that row twice
ANNA = [["Napidíj", "2026-10-06", "-", 6000], ["Szállás", "2026-10-06", "SZ-2026/0412", 23500],
        ["Szállás", "2026-10-06", "SZ-2026/0412", 23500]]
PETER = [["Napidíj", "2026-10-08", "-", 6000], ["Parkolás", "2026-10-08", "PK-90117", 1200]]
BOTH = ("SELECT 'Kovács Anna' AS nev, tetel, datum, bizonylatszam, osszeg_ft FROM anna "
        "UNION ALL SELECT 'Nagy Péter', tetel, datum, bizonylatszam, osszeg_ft FROM peter")


class FindTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("anna", ITEMS, ANNA, source={"file": "anna.docx"})
        self.store.load("peter", ITEMS, PETER, source={"file": "peter.docx"})

    def find(self, sql, texts=()):
        result = self.store.query(sql)
        return result, repeated_rows.find(
            result["rows"], repeated_rows.base_tables(self.store, result["sources"]), texts)

    def test_a_list_read_twice_loses_its_copies_but_not_the_voucher_claimed_twice(self):
        result, found = self.find(BOTH + " UNION ALL " + BOTH)
        self.assertEqual(len(result["rows"]), 10)
        kept = [row for index, row in enumerate(result["rows"])
                if index not in found["surplus"]]
        self.assertEqual(sorted(map(tuple, kept)),
                         sorted(map(tuple, self.store.query(BOTH)["rows"])))
        self.assertEqual([(group["row"][2], group["copies"], group["kept"], group["why"])
                          for group in found["groups"]],
                         [("2026-10-06", 2, 1, "base"), ("2026-10-06", 4, 2, "base"),
                          ("2026-10-08", 2, 1, "base"), ("2026-10-08", 2, 1, "base")])

    def test_the_rows_the_files_hold_twice_and_a_projection_stay(self):
        self.assertEqual(self.find(BOTH)[1]["surplus"], [])
        # "Napidíj, 6000" twice: once in each claim, nothing repeated
        self.assertEqual(self.find("SELECT tetel, osszeg_ft FROM anna UNION ALL "
                                   "SELECT tetel, osszeg_ft FROM peter")[1]["surplus"], [])

    def test_an_earlier_result_is_followed_back_to_the_files(self):
        self.store.query(BOTH, name="tetelek")
        result, found = self.find("SELECT * FROM tetelek UNION ALL SELECT * FROM tetelek")
        self.assertEqual(len(result["rows"]) - len(found["surplus"]), 5)

    def test_a_join_matching_two_rules_of_an_item_is_reported_not_removed(self):
        self.store.query(BOTH, name="tetelek")
        self.store.query("SELECT 'Napidíj' AS tetel, 3000 AS limit_ft UNION ALL "
                         "SELECT 'Napidíj', 6000 UNION ALL SELECT 'Szállás', 25000", name="lim")
        result, found = self.find("SELECT t.nev, t.tetel, t.datum, t.osszeg_ft, l.limit_ft "
                                  "FROM tetelek t JOIN lim l ON l.tetel = t.tetel")
        self.assertEqual(found["surplus"], [])
        self.assertEqual([(item["row"][:3], item["copies"], item["held"])
                          for item in found["joined"]],
                         [(["Kovács Anna", "Napidíj", "2026-10-06"], 2, 1),
                          (["Nagy Péter", "Napidíj", "2026-10-08"], 2, 1)])

    def test_the_same_item_in_two_files_is_reported_not_removed(self):
        self.store.load("osszesito", ["Munkavállaló"] + ITEMS,
                        [["Kovács Anna"] + row for row in ANNA[:2]],
                        source={"file": "osszesito.xlsx"})
        result, found = self.find("SELECT tetel, datum, osszeg_ft FROM anna WHERE _row = 2 "
                                  "UNION ALL SELECT tetel, datum, osszeg_ft FROM osszesito "
                                  "WHERE _row = 2")
        self.assertEqual(found["surplus"], [])
        self.assertEqual(found["files"], [{"row": ["Napidíj", "2026-10-06", 6000],
                                           "copies": 2,
                                           "files": ["anna.docx", "osszesito.xlsx"]}])

    def test_a_list_written_from_the_text_twice(self):
        texts = [("szeged.pdf", "Szállás SZ-2026/1187 19 900\nSzállás SZ-2026/1187 19 900\n"
                                "Napidíj 6 000\nParkolás PK-1 1 200")]
        rows = [("Lilla", "Szállás", "SZ-2026/1187", 19900), ("Lilla", "Napidíj", "-", 6000),
                ("Lilla", "Parkolás", "PK-1", 1200)]
        literal = "SELECT * FROM (VALUES %s)" % ", ".join("('%s', '%s', '%s', %d)" % row
                                                         for row in rows + rows + rows[:1] * 2)
        result, found = self.find(literal, texts)
        # every row twice (the voucher of the trap four times, the text writes it twice)
        self.assertEqual([(group["row"][1], group["copies"], group["kept"], group["why"])
                          for group in found["groups"]],
                         [("Szállás", 4, 2, "text"), ("Napidíj", 2, 1, "uniform"),
                          ("Parkolás", 2, 1, "text")])
        # written once each, nothing else repeated: the trap's two rows stay
        _, found = self.find("SELECT * FROM (VALUES %s)" % ", ".join(
            "('%s', '%s', '%s', %d)" % row for row in rows + rows[:1]), texts)
        self.assertEqual(found["surplus"], [])


if __name__ == "__main__":
    unittest.main()
