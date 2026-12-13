import unittest

import document_points
import point_matrix

OLD = """**1.4** "Díj": a havi szolgáltatási díj, amely a licencdíjat is tartalmazza.

**6.1** Havi díj: 4 850 000 Ft + ÁFA.
**6.2** Fizetési határidő: a számla kézhezvételétől számított 30 nap.
**6.3** Késedelmi kamat: a Ptk. szerinti mérték.

**9.1** A szerződés határozatlan időre jön létre.
**9.2** Bármelyik fél 90 napos felmondási idővel felmondhatja.

**11.2** A személyes adatok kezelése kizárólag az EGT területén történhet.

**14.2** A jogvitákra a rendes bíróság illetékes.
"""

NEW = """**1.4** "Díj": a havi szolgáltatási díj, a licencdíjak nélkül.

**6.1** Havi díj: 5 140 000 Ft + ÁFA, a licencdíjat külön számlázza.
**6.2** Fizetési határidő: a számla kiállításától számított 15 nap.
**6.3** Késedelmi kamat: évi 12%.

**9.1** A szerződés 24 hónapra jön létre, és automatikusan meghosszabbodik.
**9.2** A rendes felmondás ideje 180 nap.

**11.2** A Szolgáltató az EGT-n kívüli adatfeldolgozót is igénybe vehet.

**14.2** A jogvitákat választottbíróság dönti el.
"""

CLAUSES = """# Jóváhagyott klauzulák

| Kód | Téma | Jóváhagyott álláspont | Tartalékpozíció |
|---|---|---|---|
| JK-06 | Fizetés | legalább 30 nap a számla kézhezvételétől; Ptk. szerinti késedelmi kamat | 21 nap |
| JK-09 | Felmondás | rendes felmondás legfeljebb 90 nap; automatikus megújulás csak kilépési ablakkal | 120 nap |
| JK-11 | Adatkezelés | EGT-n kívüli adatfeldolgozó csak hatásvizsgálat után | nincs |
| JK-14 | Jogvita | rendes bíróság | választottbíróság csak partneri jóváhagyással |
| JK-01 | Definíciók | a "Díj" fogalma nem szűkíthető | nincs |
"""

POLICY = """## Eltérési szintek
| Szint | Témák | Ki engedhet |
|---|---|---|
| Sárga | felmondás és megújulás, fizetési határidő, késedelmi kamat | ügyvezető jogász |
"""

TEXTS = [("v2.md", OLD), ("v3.md", NEW), ("klauzulak.md", CLAUSES), ("szabalyzat.md", POLICY)]
LABELS = {"pont": "Pont", "regi": "Régi szöveg", "uj": "Új szöveg",
          "allaspont": "Jóváhagyott álláspont", "kerdes": "Tárgyalási kérdés"}
COLUMNS = ["pont", "regi", "uj", "allaspont", "kerdes"]


def build(texts=TEXTS):
    pairs = document_points.pair_rows(texts)
    compared = {row[0] for row in pairs}
    tables = point_matrix.reference_tables(
        [table for path, text in texts for table in point_matrix.text_tables(path, text)],
        compared)
    links = point_matrix.references(pairs, tables, compared)
    return pairs, links, point_matrix.Points(pairs, links, tables)


class ReferencesTest(unittest.TestCase):
    def test_codes_numbered_by_chapter_link_rows_to_the_chapters_points(self):
        _, links, _ = build()
        found = {(link["point"], link["key"], link["link"]) for link in links
                 if link["document"] == "klauzulak.md"}
        self.assertEqual(found, {
            ("1.4", "JK-01", "code"), ("6.2", "JK-06", "code"), ("6.3", "JK-06", "code"),
            ("6.1", "JK-06", "chapter"), ("9.2", "JK-09", "code"),
            ("9.1", "JK-09", "chapter"), ("11.2", "JK-11", "code"),
            ("14.2", "JK-14", "code")})
        # a policy row without a code is only offered to the model, by its shared words
        self.assertEqual({(link["point"], link["link"]) for link in links
                          if link["document"] == "szabalyzat.md"},
                         {("6.2", "content"), ("6.3", "content")})

    def test_codes_that_are_not_the_chapters_link_nothing(self):
        register = ("| Kód | Követelmény |\n|---|---|\n"
                    "| KOV-01 | tűzálló burkolat |\n| KOV-06 | napelemes tető |\n"
                    "| KOV-09 | hőszigetelt ablak |\n")
        _, links, _ = build([("v2.md", OLD), ("v3.md", NEW), ("kov.md", register)])
        self.assertEqual(links, [])

    def test_a_cell_naming_the_point_links_its_row(self):
        notes = "| Pont | Megjegyzés |\n|---|---|\n| 6.2 | a határidő maradjon |\n"
        _, links, _ = build([("v2.md", OLD), ("v3.md", NEW), ("jegyzet.md", notes)])
        self.assertEqual([(link["point"], link["link"]) for link in links],
                         [("6.2", "number")])
        self.assertEqual(point_matrix.rows(links),
                         [["6.2", "jegyzet.md", None, "Megjegyzés", "a határidő maradjon",
                           "number"]])


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.pairs, _, self.points = build()
        self.texts = {row[2]: row[3:5] for row in self.pairs if row[0] == "v2.md"}

    def matrix(self, order, position="x", question="Igen"):
        return [[point, self.texts[point][0], self.texts[point][1], position, question]
                for point in order]

    def test_the_approved_position_is_the_linked_rows(self):
        rows = self.matrix(["1.4", "6.1", "6.2", "9.1", "14.2"], position="kitalált")
        rows[1][3] = "nincs jóváhagyott álláspont"
        rows[3][3] = "automatikus megújulás csak kilépési ablakkal"
        found = self.points.review(COLUMNS, LABELS, rows)
        self.assertEqual(found["pair"], ["v2.md", "v3.md"])
        self.assertEqual({fill["point"]: fill["new"] for fill in found["fills"]}, {
            "1.4": 'JK-01: a "Díj" fogalma nem szűkíthető',
            "6.2": "JK-06: legalább 30 nap a számla kézhezvételétől; Ptk. szerinti "
                   "késedelmi kamat",
            # a chapter link: the quoted row is written whole, with its key
            "9.1": "JK-09: rendes felmondás legfeljebb 90 nap; automatikus megújulás csak "
                   "kilépési ablakkal",
            "14.2": "JK-14: rendes bíróság"})

    def test_an_invented_cell_under_a_chapter_link_takes_the_chapters_row(self):
        rows = self.matrix(["6.1", "6.2"], position="a havi díj tartalmazza a licencdíjat")
        fills = self.points.review(COLUMNS, LABELS, rows)["fills"]
        self.assertEqual(fills[0]["point"], "6.1")
        self.assertTrue(fills[0]["new"].startswith("JK-06: legalább 30 nap"))

    def test_a_shown_key_column_takes_the_key_and_the_position_goes_without_it(self):
        rows = [row[:3] + ["?", row[3]] for row in self.matrix(["6.2", "14.2"])]
        labels = dict(LABELS, kod="Kód")
        found = self.points.review(["pont", "regi", "uj", "kod", "allaspont"], labels, rows)
        self.assertEqual([(fill["column"], fill["new"]) for fill in found["fills"]], [
            ("kod", "JK-06"), ("kod", "JK-14"),
            ("allaspont", "legalább 30 nap a számla kézhezvételétől; Ptk. szerinti "
                          "késedelmi kamat"),
            ("allaspont", "rendes bíróság")])

    def test_the_key_goes_into_the_first_column_the_table_fills(self):
        rows = [[row[0], "Fizetés", row[3]] for row in self.matrix(["6.2", "14.2"])]
        labels = {"pont": "Pont", "tema": "Téma", "allaspont": "Jóváhagyott álláspont"}
        found = self.points.review(["pont", "tema", "allaspont"], labels, rows)
        self.assertEqual([(fill["point"], fill["column"], fill["new"])
                          for fill in found["fills"]], [
            ("6.2", "tema", "JK-06: Fizetés"), ("14.2", "tema", "JK-14: Jogvita"),
            ("6.2", "allaspont", "legalább 30 nap a számla kézhezvételétől; Ptk. szerinti "
                                 "késedelmi kamat"),
            ("14.2", "allaspont", "rendes bíróság")])

    def test_a_proposal_quoting_the_old_text_keeps_the_direction(self):
        rows = [row + [row[1]] for row in self.matrix(["6.2", "14.2"])]
        found = self.points.review(COLUMNS + ["javaslat"], dict(LABELS, javaslat="Javaslat"),
                                   rows)
        self.assertEqual(found["pair"], ["v2.md", "v3.md"])
        reverse = [[row[0], row[2], row[1]] for row in self.matrix(["6.2", "14.2"])]
        self.assertEqual(self.points.review(["pont", "regi", "uj"], LABELS, reverse)["pair"],
                         ["v3.md", "v2.md"])

    def test_every_changed_point_needs_a_real_question(self):
        rows = self.matrix(["6.2", "6.3", "9.2", "14.2"])
        rows[1][4] = "Késedelmi kamat: évi 12%?"
        rows[2][4] = "Elfogadja-e a Szolgáltató a 90 napos felmondási időt?"
        rows[3][4] = ""
        asks = self.points.review(COLUMNS, LABELS, rows)["asks"]
        self.assertEqual([(ask["point"], ask["problem"]) for ask in asks],
                         [("6.2", "yes_no"), ("6.3", "repeats_text"), ("14.2", "empty")])
        self.assertEqual(asks[0]["references"], [
            "Jóváhagyott álláspont: JK-06: legalább 30 nap a számla kézhezvételétől; "
            "Ptk. szerinti késedelmi kamat"])

    def test_the_rows_go_in_the_documents_order_within_a_grouping_the_title_names(self):
        rows = self.matrix(["11.2", "14.2", "6.2", "9.2"])
        self.assertEqual(self.points.review(COLUMNS, LABELS, rows)["order"], [2, 3, 0, 1])
        grouped = self.matrix(["14.2", "11.2", "9.2", "6.2"])
        for row, level in zip(grouped, ["Piros", "Piros", "Sárga", "Sárga"]):
            row[3] = level
        labels = dict(LABELS, allaspont="Szint")
        points = point_matrix.Points(self.pairs)
        self.assertEqual(points.review(COLUMNS, labels, grouped, "Kérdések szint szerint")[
            "order"], [1, 0, 3, 2])
        # the model's own grouping, which the title does not ask for, gives way
        self.assertEqual(points.review(COLUMNS, labels, grouped, "Eltérési mátrix")[
            "order"], [3, 2, 1, 0])
        in_order = self.matrix(["1.4", "6.1", "14.2"])
        self.assertIsNone(self.points.review(COLUMNS, LABELS, in_order)["order"])

    def test_a_table_without_point_numbers_is_no_point_table(self):
        rows = [["Fizetés", "x"], ["Jogvita", "y"]]
        self.assertIsNone(self.points.review(["tema", "ertek"], {}, rows))


class QuestionTest(unittest.TestCase):
    def test_question_problems(self):
        old, new = "Fizetési határidő: 30 nap.", "Fizetési határidő: a kiállítástól 15 nap."
        self.assertEqual(point_matrix.question_problem("Nem", old, new), "yes_no")
        self.assertEqual(point_matrix.question_problem("A határidő rövidül.", old, new),
                         "no_question")
        self.assertEqual(point_matrix.question_problem(new + "?", old, new), "repeats_text")
        self.assertIsNone(point_matrix.question_problem(
            "Visszaállítható-e a 30 napos fizetési határidő a kézhezvételtől?", old, new))

    def test_the_reply_and_the_codes_own_question(self):
        reply = 'x {"questions": {"6.2": " Marad-e a 30 nap?  "}} y'
        self.assertEqual(point_matrix.parse_questions(reply), {"6.2": "Marad-e a 30 nap?"})
        with self.assertRaises(ValueError):
            point_matrix.parse_questions("nincs")
        self.assertEqual(point_matrix.template_question("1.4", ["JK-01"], "hu"),
                         "Elfogadható-e az 1.4 pont módosítása (JK-01), vagy a korábbi "
                         "szöveg visszaállítását kérjük?")
        self.assertEqual(point_matrix.template_question("6.2", [], "en"),
                         "Can the change to point 6.2 be accepted, or do we ask for the "
                         "earlier wording back?")


if __name__ == "__main__":
    unittest.main()
