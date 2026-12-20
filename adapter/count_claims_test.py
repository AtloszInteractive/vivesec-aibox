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

    def test_a_contract_comparison_counted_alike_in_every_language(self):
        # AK22 (.68 DE 08): "vier auf Stufe Rot" was held to the two levels and taken out,
        # "8 geänderte Ziffern" over nine points passed (a point number is no text)
        levels = ["Rot", "Gelb", "Gelb", "Gelb", "Rot", "Gelb", "Gelb", "Rot", "Rot"]
        points = ["1.4", "6.1", "6.2", "6.3", "7.1", "9.1", "9.2", "11.2", "14.2"]
        mentioned = ["Nein", "Ja", "Ja", "Ja", "Nein", "Nein", "Nein", "Nein", "Nein"]
        de = [{"name": "Abweichungsmatrix", "columns": ["Ziffer", "Stufe", "Erwähnt"],
               "rows": [list(row) for row in zip(points, levels, mentioned)]}]
        self.assertEqual(said("Neun geänderte Ziffern, davon vier auf Stufe Rot und fünf auf "
                              "Stufe Gelb.", de), [])
        self.assertEqual(said("Sechs geänderte Ziffern bleiben unerwähnt.", de), [])
        self.assertEqual(said("Die Matrix enthält 8 geänderte Ziffern.", de),
                         [("8", "Ziffern")])
        self.assertEqual(said("Davon drei auf Stufe Rot.", de), [("drei", "Stufe")])
        hu = [{"name": "Eltérésmátrix", "columns": ["Pont", "Szint"],
               "rows": [[p, {"Rot": "Piros", "Gelb": "Sárga"}[lv]]
                        for p, lv in zip(points, levels)]}]
        self.assertEqual(said("Kilenc pont változott, ebből négy piros szintű.", hu), [])
        # .68 HU letter: "sárga" names a column of the letter's own one-row table, "szintű"
        # the level the count is of
        letter = hu + [{"name": "Levél", "columns": ["Javasolt teendő – sárga szint"],
                        "rows": [["Az ügyvezető jogász dönt."]]}]
        self.assertEqual(said("Kilenc pont változott: négy piros, öt sárga szintű eltérés.",
                              letter), [])
        # a figure with its unit is no count (.68 HU letter: "rövidül" named "rövid leírása")
        short = hu + [{"name": "Hiányok", "columns": ["Pont", "Eltérés rövid leírása"],
                       "rows": [["6.2", "Fizetési határidő"], ["9.2", "Felmondás"]]}]
        self.assertEqual(said("A határidő 30 napról 15 napra rövidül.", short), [])
        self.assertEqual(said("A mátrix 8 pontot tartalmaz.", hu), [("8", "pontot")])
        # a count of the points the sentence itself lists (.68 HU letter wording)
        self.assertEqual(said("Nem említi az 1.4, 7.1, 9.1, 9.2, 11.2 és 14.2 pontot, noha mind "
                              "a hat pont érdemi.", hu), [])
        self.assertEqual(said("Die Matrix enthält 8 geänderte Ziffern: 1.4, 6.1, 6.2, 6.3, 7.1, "
                              "9.1, 9.2, 11.2 und 14.2.", de), [("8", "Ziffern")])
        en = [{"name": "Matrix", "columns": ["Point", "Level"],
               "rows": [[p, {"Rot": "Red", "Gelb": "Yellow"}[lv]]
                        for p, lv in zip(points, levels)]}]
        self.assertEqual(said("Nine points changed, four at level Red.", en), [])
        self.assertEqual(said("The matrix holds 8 changed points.", en), [("8", "points")])
        # amounts are no points, even in a column named so
        self.assertEqual(said("8 Punkte", [{"name": "T", "columns": ["Punkte"],
                                             "rows": [["1.234"], ["12.450,00"]]}]), [])

    def test_a_point_list_checks_its_identifiers_not_only_its_count(self):
        tables = [{"name": "Matrix", "columns": ["Clause"],
                   "rows": [["1.4"], ["7.1"], ["11.2"], ["14.2"]]}]
        bad = count_claims.wrong(
            "The clauses 1.4, 6.1, 11.2 and 14.2 violate the rule.", tables)
        self.assertEqual([(item["missing"], item["available"]) for item in bad],
                         [(["6.1"], ["1.4", "11.2", "14.2", "7.1"])])
        self.assertIn("6.1", count_claims.ask(bad))
        self.assertEqual(count_claims.wrong(
            "Die Ziffern 1.4, 7.1, 11.2 und 14.2 verstoßen.", tables), [])
        self.assertEqual(count_claims.wrong(
            "A 1.4, 7.1, 11.2 és 14.2 pontok sérülnek.", tables), [])
        self.assertEqual(count_claims.wrong(
            "The clause 6.1 violates the rule.", tables)[0]["missing"], ["6.1"])
        split = [
            {"name": "Matrix A", "columns": ["Clause"], "rows": [["1.4"], ["11.2"]]},
            {"name": "Matrix B", "columns": ["Point"], "rows": [["7.1"], ["14.2"]]},
        ]
        [finding] = count_claims.wrong(
            "The clauses 1.4, 7.1, 11.2 and 14.2 violate the rule.", split)
        self.assertEqual(finding["facts"][0][0], "Matrix A")
        self.assertEqual(finding["missing"], ["7.1", "14.2"])
        self.assertEqual(finding["available"], ["1.4", "11.2"])

    def test_a_count_with_a_word_between_or_a_value_after_it_is_held_too(self):
        # AL14 (.69 DE 08): "Fünf … Rot" over four red points passed: the count was written
        # "fünf der neun Ziffern", "davon sind fünf Rot", "fünf Änderungen sind kritisch (Rot)"
        levels = ["Rot", "Rot", "Rot", "Rot", "Gelb", "Gelb", "Grün", "Grün", "Grün"]
        points = ["1.4", "7.1", "11.2", "14.2", "6.2", "6.3", "2.1", "9.3", "13.1"]
        de = [{"name": "Ampel", "columns": ["Ziffer", "Ampelstufe"],
               "rows": [[point, level] for point, level in zip(points, levels)]}]
        for text in ["Fünf der neun Ziffern tragen die Ampelstufe Rot.",
                     "Von den neun Ziffern sind fünf Rot.", "Davon sind fünf Rot.",
                     "Fünf Änderungen sind kritisch (Rot)."]:
            [item] = count_claims.wrong(text, de)
            self.assertEqual((item["said"], item["fix"]), ("Fünf" if text[0] == "F" else
                                                           "fünf", 4), text)
        for text in ["Vier der neun Ziffern tragen die Ampelstufe Rot.",
                     "Davon sind vier Rot.", "Neun der neun Ziffern wurden geprüft.",
                     "Zwei Ziffern sind Gelb.", "Fünf Änderungen betreffen den Preis.",
                     "Sie erhalten zwei Rot-Hinweise pro Monat."]:
            self.assertEqual(said(text, de), [], text)

    def test_the_code_writes_the_one_count_the_tables_give(self):
        levels = ["Rot", "Rot", "Rot", "Rot", "Gelb", "Gelb", "Grün", "Grün", "Grün"]
        points = ["1.4", "7.1", "11.2", "14.2", "6.2", "6.3", "2.1", "9.3", "13.1"]
        de = [{"name": "Ampel", "columns": ["Ziffer", "Ampelstufe"],
               "rows": [[point, level] for point, level in zip(points, levels)]}]
        text = "Fünf Ziffern sind Rot: 1.4, 7.1, 11.2, 14.2. Neun der neun Ziffern sind geprüft."
        found = count_claims.wrong(text, de)
        self.assertEqual(count_claims.repair(text, found),
                         ("4 Ziffern sind Rot: 1.4, 7.1, 11.2, 14.2. Neun der neun Ziffern sind "
                          "geprüft.", 1))
        # two counts the tables give (the rows of the value, the points listed): none is written
        text = "Fünf Ziffern sind Rot: 1.4, 7.1."
        found = count_claims.wrong(text, de)
        self.assertEqual([item["fix"] for item in found], [None])
        self.assertEqual(count_claims.repair(text, found), (text, 0))

    def test_named_category_counts_are_repaired_from_the_table(self):
        tables = [{"name": "Return reasons", "columns": ["Category", "Count"], "rows": [
            ["Size / fit", 10], ["Manufacturing defect", 5], ["Colour differs", 4],
        ]}]
        text = "Manufacturing defect 4; Colour differs 3."
        wrong = count_claims.wrong(text, tables)
        self.assertEqual({item["noun"]: item["fix"] for item in wrong},
                         {"Manufacturing defect": 5, "Colour differs": 4})
        self.assertEqual(count_claims.repair(text, wrong)[0],
                         "Manufacturing defect 5; Colour differs 4.")

    def test_a_nullable_numeric_column_is_not_used_as_a_count_axis(self):
        tables = [{"name": "Categories", "columns": ["Category", "Return count"],
                   "rows": [["Defect", 5], ["Unknown", None]]}]
        self.assertEqual(count_claims.named_claims("Defect: 8 returns.", tables), [])

    def test_a_shared_count_claim_for_named_products_is_not_guessed(self):
        tables = [{"name": "Returns by product", "columns": ["Product", "Count"], "rows": [
            ["Gerecse softshell coat", 9], ["M\u00e1tra fleece", 4],
            ["Pilis hiking boot", 5],
        ]}]
        text = ("The Gerecse softshell coat, M\u00e1tra fleece and Pilis hiking boot each account "
                "for 4-4 items.")
        wrong = count_claims.wrong(text, tables)
        self.assertTrue(any(item["fix"] is None for item in wrong))
        self.assertTrue(any(item["noun"] == "Gerecse softshell coat" for item in wrong))

    def test_a_category_by_product_table_does_not_contradict_a_global_count(self):
        tables = [
            {"name": "Global reasons", "columns": ["Category", "Count"],
             "rows": [["Quality defect", 5], ["Sizing", 8]]},
            {"name": "Reasons by product", "columns": ["Product", "Category", "Count"],
             "rows": [["Coat", "Quality defect", 1], ["Boot", "Quality defect", 2]]},
        ]
        self.assertEqual(count_claims.wrong("Quality defect 5 returns.", tables), [])

    def test_a_calendar_year_is_not_a_named_count(self):
        tables = [{"name": "Returns", "columns": ["Category", "Return count"],
                   "rows": [["Size", 8], ["Defect", 5]]}]
        self.assertEqual(count_claims.wrong("Returns in November 2026.", tables), [])

    def test_generic_return_records_are_held_to_the_output_rows(self):
        tables = [{"name": "Returns", "columns": ["Product", "Reason", "Refund"],
                   "rows": [[str(i), "Small", 1] for i in range(10)]}]
        [found] = count_claims.wrong(
            "The table contains eight return records and their refund amounts.", tables)
        self.assertEqual((found["said"], found["noun"], found["fix"]),
                         ("eight", "records", 10))
        self.assertEqual(count_claims.repair(
            "The table contains eight return records and their refund amounts.", [found]),
            ("The table contains 10 return records and their refund amounts.", 1))

    def test_the_editor_is_told_the_tables_count(self):
        found = count_claims.wrong("Hat munkavállaló elszámolása.", TABLES)
        self.assertEqual(count_claims.ask(found),
                         "Your text gives counts the tables do not: \"Hat munkavállaló\" (the "
                         "table \"Ellenőrzés\" holds 7 different values of \"Munkavállaló\" in "
                         "28 rows). Never count rows yourself: write the count the table gives, "
                         "or leave the count out.")


if __name__ == "__main__":
    unittest.main()
