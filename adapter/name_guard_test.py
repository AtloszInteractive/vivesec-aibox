import unittest

import name_guard as g


class InventedTest(unittest.TestCase):
    """Test 9 (X32, Matrix M5-4): the authority names an answer makes up."""

    SOURCE = ("A gyanús ügyletet a kijelölt vezető jelenti az illetékes hatóság felé. "
              "Adóügyben a Nemzeti Adó- és Vámhivatal, belső ügyben a Pénzügyi Iroda "
              "(vezetője Kiss Anna) jár el. Szállító: Pannon-Irodaszer Kft.")

    def invented(self, answer):
        return g.invented(answer, self.SOURCE)

    def test_names_no_source_writes_are_found_in_any_case(self):
        self.assertEqual(self.invented("A vezető a Szankciós Irodához jelent [#1]."),
                         ["Szankciós Irodához"])
        self.assertEqual(self.invented("Jelenteni a Nemzeti Bank Pénzügyi Nyomozati "
                                       "Irodának kell."),
                         ["Nemzeti Bank Pénzügyi Nyomozati Irodának"])
        self.assertEqual(self.invented("Report it to the Financial Intelligence Unit."),
                         ["Financial Intelligence Unit"])
        self.assertEqual(self.invented("Melden Sie es der Bundesanstalt für "
                                       "Finanzdienstleistungsaufsicht."),
                         ["Bundesanstalt für Finanzdienstleistungsaufsicht"])

    def test_a_name_the_sources_write_is_kept_in_another_case_or_spacing(self):
        for answer in ("A Nemzeti Adó- és Vámhivatalnak jelent.",
                       "A Nemzeti Adó és Vámhivatal felé.",
                       "Belső ügyben a Pénzügyi Irodához fordul [#1].",
                       "A Pannon-Irodaszer Kft. a szállító.",
                       "A Pannon Irodaszer Kft-nél rendelt."):
            self.assertEqual(self.invented(answer), [], answer)

    def test_descriptions_headings_and_labels_are_no_names(self):
        for answer in ("Az illetékes hatóság felé kell jelenteni.",
                       "Report it to the competent authority.",
                       "Hatóság: a források nem nevezik meg.",
                       "## Reporting Authority\nThe passages name none.",
                       "| Q1-Investmentkommission | 2027-01-15 |"):
            self.assertEqual(self.invented(answer), [], answer)

    def test_each_name_once_and_the_note_in_the_answer_language(self):
        answer = "A Szankciós Irodához, majd újra a Szankciós Irodához."
        found = self.invented(answer)
        self.assertEqual(found, ["Szankciós Irodához"])
        self.assertIn("„Szankciós Irodához”", g.note("Hungarian", found))
        self.assertIn("\u201cSzankciós Irodához\u201d", g.note("Klingon", found))
        self.assertIn("(Szankciós Irodához)", g.retry_rule(found))


if __name__ == "__main__":
    unittest.main()
