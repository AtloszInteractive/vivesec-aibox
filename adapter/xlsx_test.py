import unittest

import xlsx


class SheetNameTest(unittest.TestCase):
    """50/3 (AI3): a sheet name over 31 characters is shortened where it reads well."""

    def test_a_long_name_loses_its_note_or_ends_at_a_word(self):
        self.assertEqual(xlsx.sheet_names([
            "Piros szintű eltérések (partneri engedély szükséges)",
            "Szabályzatba ütköző, de kísérőlevélben nem említett eltérések",
            "Sárga és zöld szintű eltérések"]), [
            "Piros szintű eltérések", "Szabályzatba ütköző\u2026",
            "Sárga és zöld szintű eltérések"])

    def test_shortened_names_stay_unique_and_valid(self):
        names = xlsx.sheet_names(["Szabályzatba ütköző, de kísérőlevélben nem említett eltérések",
                                  "Szabályzatba ütköző, de kísérőlevélben nem említett hibák",
                                  "A" * 40, "Költség: [2026/10]?"])
        self.assertEqual(names[:2], ["Szabályzatba ütköző\u2026",
                                     "Szabályzatba ütköző\u2026 (2)"])
        self.assertEqual(names[2], "A" * 30 + "\u2026")
        self.assertEqual(names[3], "Költség_ _2026_10__")
        self.assertTrue(all(len(name) <= xlsx.MAX_SHEET_NAME for name in names))


if __name__ == "__main__":
    unittest.main()
