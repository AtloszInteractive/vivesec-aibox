import unittest

import count_claims

NAMES = ["Kovács Anna", "Nagy Péter", "Szabó Eszter", "Tóth Gábor", "Horváth Lilla",
         "Varga Bence", "Kiss Dóra"]
# seven employees, two items each, every row twice (AJ2)
ROWS = [[name, item, 6000, 0 if name in ("Kovács Anna", "Horváth Lilla") else 500]
        for name in NAMES for item in ("Napidíj", "Szállás")] * 2
TABLES = [{"name": "Ellenőrzés", "columns": ["Munkavállaló", "Tétel", "Igényelt", "Eltérés"],
           "rows": ROWS}]


def said(text, tables=TABLES, request=""):
    return [(item["said"], item["noun"]) for item in count_claims.wrong(text, tables, request)]


class WrongTest(unittest.TestCase):
    def test_a_total_other_than_the_tables_count(self):
        self.assertEqual(said("A szabályzat alapján hat munkavállaló elszámolását "
                              "ellenőriztem."), [("hat", "munkavállaló")])
        self.assertEqual(said("6 munkavallalo elszamolasat neztem at"),
                         [("6", "munkavallalo")])
        self.assertEqual(said("Hét munkavállaló elszámolását ellenőriztem."), [])

    def test_a_part_the_tables_give_and_a_row_count(self):
        # five have a difference; 28 rows; "öt ... -nál" counts a part
        self.assertEqual(said("Hét munkavállaló elszámolását ellenőriztem, öt "
                              "munkavállalónál találtam eltérést."), [])
        self.assertEqual(said("Összesen 28 tétel szerepel."), [])
        self.assertEqual(said("Négy munkavállalónál találtam eltérést."),
                         [("Négy", "munkavállalónál")])
        # live runs: true of a part (five without a difference), and of the whole
        self.assertEqual(said("A beadási határidőt öt munkavállaló tartotta be."), [])
        self.assertEqual(said("Az ellenőrzés szerint öt munkavállaló tartotta be a "
                              "határidőt."), [])
        self.assertEqual(said("A táblázat 28 tételt tartalmaz öt munkavállalótól."),
                         [("öt", "munkavállalótól")])

    def test_no_column_no_text_column_or_the_requests_number_is_no_claim(self):
        self.assertEqual(said("12 óra felett 6 000 Ft jár, két napidíjjal."), [])
        self.assertEqual(said("6 munkavállaló", [{"name": "T", "columns": ["Munkavállaló"],
                                                  "rows": [[1], [2], [3]]}]), [])
        self.assertEqual(said("Hat munkavállaló elszámolását ellenőriztem.",
                              request="Ellenőrizd a 6 munkavállaló elszámolását."), [])

    def test_the_editor_is_told_the_tables_count(self):
        found = count_claims.wrong("Hat munkavállaló elszámolása.", TABLES)
        self.assertEqual(count_claims.ask(found),
                         "Your text gives counts the tables do not: \"Hat munkavállaló\" (the "
                         "table \"Ellenőrzés\" holds 7 different values of \"Munkavállaló\" in "
                         "28 rows). Never count rows yourself: write the count the table gives, "
                         "or leave the count out.")


if __name__ == "__main__":
    unittest.main()
