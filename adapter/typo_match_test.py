"""Unit tests for typo_match (42/6, AE12, AE13)."""
import unittest

import typo_match


class TypoMatchTest(unittest.TestCase):
    def test_one_letter_left_out_doubled_or_swapped(self):
        self.assertTrue(typo_match.typo_pair("vilas", "villas"))
        self.assertTrue(typo_match.typo_pair("villlas", "villas"))
        self.assertTrue(typo_match.typo_pair("arajanaltok", "arajanlatok"))
        self.assertTrue(typo_match.typo_pair("bruttoo", "brutto"))

    def test_a_mistyped_letter_only_in_longer_words(self):
        self.assertTrue(typo_match.typo_pair("bramsc", "bramac"))
        self.assertFalse(typo_match.typo_pair("kocsa", "kocka"))

    def test_first_and_last_letter_and_transliterations_stay(self):
        self.assertFalse(typo_match.typo_pair("wilas", "villas"))
        self.assertFalse(typo_match.typo_pair("ajanlata", "ajanlat"))
        self.assertFalse(typo_match.typo_pair("kelte", "kelet"))
        self.assertFalse(typo_match.typo_pair("godtgoerelse", "godtgorelse"))
        self.assertFalse(typo_match.typo_pair("ad2021", "ad2O21"))

    def test_reads_with_an_ending(self):
        self.assertTrue(typo_match.reads("vilasnal", "villas"))
        self.assertFalse(typo_match.reads("vilasnal", "villas", ending=False))
        self.assertFalse(typo_match.reads("villasnal", "villas"))

    def test_fold(self):
        self.assertEqual(typo_match.fold("Árajánlatok Øre"), "arajanlatok ore")


if __name__ == "__main__":
    unittest.main()
