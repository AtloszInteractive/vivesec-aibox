import unittest

import rank_claims

TABLE = {"name": "Régiók", "columns": ["Vevőkörzet", "2023", "Változás"],
         "rows": [["BUDAPEST", 500, -638.0], ["BÁCS-KISKUN ÉSZAK", 800, -719.1],
                  ["BÁCS-KISKUN DÉL", 300, -120.5], ["HEVES", 250, -451.0],
                  ["BÉKÉS", 200, -282.8]]}


def figures(text):
    import re
    return [(float(match.replace(",", ".")), 0.05)
            for match in re.findall(r"\d+(?:,\d)?", text)]


class MisrankedTest(unittest.TestCase):
    def test_the_tables_own_order_passes(self):
        text = "A legnagyobb csökkenés: BÁCS-KISKUN ÉSZAK (−719,1 M), BUDAPEST (−638,0 M) és " \
               "HEVES (−451,0 M). A többi régió kisebb."
        self.assertEqual(rank_claims.misranked(text, [TABLE], figures), [])

    def test_a_row_further_down_in_place_of_one_of_the_first_is_found(self):
        # .60: BÁCS-KISKUN DÉL instead of the table's second, BÁCS-KISKUN ÉSZAK
        text = "Bevezető. A legnagyobb abszolút csökkenés: BUDAPEST (−638,0 M), HEVES " \
               "(−451,0 M), BÁCS-KISKUN DÉL (−120,5 M)."
        found = rank_claims.misranked(text, [TABLE], figures)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["column"], found[0]["largest_first"], found[0]["expected"]),
                         ("Változás", False, ["BÁCS-KISKUN ÉSZAK", "BUDAPEST", "HEVES"]))
        self.assertEqual(text[found[0]["start"]:found[0]["end"]].split(":")[0],
                         "A legnagyobb abszolút csökkenés")

    def test_a_bullet_list_after_a_colon_belongs_to_its_sentence(self):
        text = "A legnagyobb csökkenések:\n- BUDAPEST (−638,0 M)\n- HEVES (−451,0 M)\n" \
               "- BÉKÉS (−282,8 M)\nVége."
        found = rank_claims.misranked(text, [TABLE], figures)
        self.assertEqual(found[0]["named"], ["BUDAPEST", "HEVES", "BÉKÉS"])
        self.assertEqual(text[found[0]["start"]:found[0]["end"]].rstrip(),
                         "A legnagyobb csökkenések:\n- BUDAPEST (−638,0 M)\n- HEVES (−451,0 M)"
                         "\n- BÉKÉS (−282,8 M)")

    def test_no_superlative_or_rows_far_from_the_top_are_left_alone(self):
        self.assertEqual(rank_claims.misranked(
            "BUDAPEST, HEVES és BÉKÉS csökkent.", [TABLE], figures), [])
        self.assertEqual(rank_claims.misranked(
            "A legkisebb csökkenés BÉKÉS és BÁCS-KISKUN DÉL régióban volt.", [TABLE], figures),
            [])


if __name__ == "__main__":
    unittest.main()
