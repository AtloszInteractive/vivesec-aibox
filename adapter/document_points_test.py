import unittest

import document_points

V2 = """# Üzemeltetési szerződés - 2. változat (aláírt)

Szerződésszám: SZ-1 | Aláírva: 2025-03-14

**1.4** "Díj": a 6.1 pont szerinti havi díj, a licencdíjjal együtt.

**6.1** Havi díj: 4 850 000 Ft + ÁFA.
**6.3** Késedelmi kamat: a Ptk. szerinti mérték.

**14.2** A jogvitákra a rendes bíróság illetékes.
"""

# a .docx's text: one paragraph a line, no blank lines, a signature after the last point
DOCX = """Üzemeltetési szerződés
6.1 Havi díj: 5 140 000 Ft + ÁFA. A licencdíjat külön számlázza.
6.3. Késedelmi kamat: évi 12%.
14.2 A jogvitákat választottbíróság dönti el.
Budapest, 2026. november 10.
4 850 000 Ft a régi díj
2026. november 10-én
"""

# a PDF's text: a point's sentence runs on over lines; items listed under a point
PDF = """5. § A Szolgáltató felelőssége a 12 havi
díj összegéig terjed, kivéve
a szándékos károkozást.
6. § A felmondás:
a) rendes felmondás 90 nappal,
b) rendkívüli felmondás azonnal.
Aláírás
"""


class PointsTest(unittest.TestCase):
    def test_markdown_points_keep_their_text_verbatim(self):
        self.assertEqual(document_points.points(V2), [
            ("1.4", '"Díj": a 6.1 pont szerinti havi díj, a licencdíjjal együtt.'),
            ("6.1", "Havi díj: 4 850 000 Ft + ÁFA."),
            ("6.3", "Késedelmi kamat: a Ptk. szerinti mérték."),
            ("14.2", "A jogvitákra a rendes bíróság illetékes.")])

    def test_a_paragraph_is_a_point_and_amounts_or_dates_are_none(self):
        self.assertEqual(document_points.points(DOCX), [
            ("6.1", "Havi díj: 5 140 000 Ft + ÁFA. A licencdíjat külön számlázza."),
            ("6.3", "Késedelmi kamat: évi 12%."),
            ("14.2", "A jogvitákat választottbíróság dönti el.")])

    def test_a_cut_sentence_and_listed_items_run_on(self):
        self.assertEqual(document_points.points(PDF), [
            ("5", "A Szolgáltató felelőssége a 12 havi díj összegéig terjed, kivéve a "
                  "szándékos károkozást."),
            ("6", "A felmondás: a) rendes felmondás 90 nappal, b) rendkívüli felmondás "
                  "azonnal.")])

    def test_rows_skip_a_document_with_fewer_points(self):
        rows = document_points.rows([("v2.md", V2), ("level.md", "1. Kérjük a választ."),
                                     ("ures.md", "")])
        self.assertEqual({row[0] for row in rows}, {"v2.md"})
        self.assertEqual(rows[0], ["v2.md", "1.4",
                                   '"Díj": a 6.1 pont szerinti havi díj, a licencdíjjal együtt.'])

    def test_two_versions_are_paired_by_number_in_both_orders(self):
        pairs = document_points.pair_rows([("v2.md", V2), ("v3.docx", DOCX), ("pdf", PDF)])
        self.assertEqual({(row[0], row[1]) for row in pairs},
                         {("v2.md", "v3.docx"), ("v3.docx", "v2.md")})
        old_new = [row[2:] for row in pairs if row[0] == "v2.md"]
        self.assertEqual(old_new, [
            ["1.4", '"Díj": a 6.1 pont szerinti havi díj, a licencdíjjal együtt.', None, 0],
            ["6.1", "Havi díj: 4 850 000 Ft + ÁFA.",
             "Havi díj: 5 140 000 Ft + ÁFA. A licencdíjat külön számlázza.", 0],
            ["6.3", "Késedelmi kamat: a Ptk. szerinti mérték.", "Késedelmi kamat: évi 12%.", 0],
            ["14.2", "A jogvitákra a rendes bíróság illetékes.",
             "A jogvitákat választottbíróság dönti el.", 0]])
        same = document_points.pair_rows([("a", V2), ("b", V2.replace("ÁFA.", "ÁFA.  "))])
        self.assertEqual([row[5] for row in same if row[0] == "a"], [1, 1, 1, 1])

    def test_a_new_point_stands_in_the_new_versions_order(self):
        # 51/5: a point only one version has is no row at the end of the pairs
        old = "**5.1** Díjfizetés: 30 nap.\n**8.2** Felelősség: éves díj.\n**9.1** Kötbér: 20%.\n"
        new = ("**5.1** Díjfizetés: 15 nap.\n**8.2** Felelősség: 3 havi díj.\n"
               "**8.4** Adatvesztés kizárva.\n**9.1** Kötbér: 5%.\n")
        pairs = document_points.pair_rows([("v1", old), ("v2", new)])
        self.assertEqual([row[2] for row in pairs if row[0] == "v1"], ["5.1", "8.2", "8.4", "9.1"])
        self.assertEqual(document_points.merged_order(["1", "2", "3"], ["1", "3", "4"]),
                         ["1", "2", "3", "4"])

    def test_a_pdf_line_break_with_a_blank_line_does_not_cut_a_point(self):
        # 54/4 (AL5): "The purpose of the" was point 1 of the English agreements
        text = ("1. Subject. The purpose of the\n\nprocessing: payroll.\n\n2. Personal data: "
                "name.\n\nSignature\n\n3. Term:\n\nIndefinite.")
        self.assertEqual(document_points.points(text),
                         [("1", "Subject. The purpose of the processing: payroll."),
                          ("2", "Personal data: name."), ("3", "Term:")])


if __name__ == "__main__":
    unittest.main()
