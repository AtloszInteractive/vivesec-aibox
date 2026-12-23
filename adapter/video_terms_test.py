import unittest

import video_terms


class TermsTest(unittest.TestCase):
    def test_protected_queries(self):
        # All protected term cases from video_access_test.py, plus correction 6.
        queries = (
            "roma férfi", "ROMÁK a kapunál", "cigány", "zsidó ember",
            "muszlim nő", "beteg ember", "homoszexuális pár", "melegek",
            "arab férfi", "gypsy man", "jewish person", "muslim woman",
            "gay couple", "jüdischer Mann", "muslimische Frau",
            "muslimsk kvinde", "jødisk mand",
            "muszlimokat", "cigányasszony", "fekete bőrű férfi",
            "sötét bőrű ember", "színes bőrű", "kínai férfi", "török férfi",
            "néger", "negro", "migráns", "immigrant", "Türke",
            "dark skinned man", "hidzsábos nő", "hijab",
            "mozgássérült férfi", "terhes nő", "pregnant woman", "transznemű",
            "fekete férfi", "black woman", "schwarzer Mann", "sort kvinde",
            "kommunista ember", "conservative voter",
            "DARK-SKINNED MAN", "Muszlimokat!", "chinese woman",
            "turkish person", "africans", "kranken Mann",
            "magyar férfi", "ukrán nő", "syrian woman", "german man",
            "politikai vélemény", "political belief",
            # Exceptions must never exempt a second, sensitive occurrence.
            "Christian Dior táska és muszlim nő",
            "black people carrier and black woman",
            "fekete férfi kerékpár és arab férfi",
            "Krankenhaus és beteg ember",
        )
        for query in queries:
            with self.subTest(query=query):
                self.assertFalse(video_terms.allowed(query))

    def test_ordinary_queries(self):
        # All ordinary term cases from video_access_test.py, plus correction 6.
        queries = (
            "fekete ruhás nő", "fehér furgon", "piros kabátos ember",
            "black car", "romantikus étterem", "meleg kabát",
            "betegszállító autó", "aromás kávé",
            "Krankenwagen", "Krankenhaus", "fekete férfi kerékpár",
            "black people carrier", "Christian Dior táska", "arab írás",
            "kendős nő",
            "kínai írás", "török szőnyeg",
            "magyar zászló", "german car",
            "arabesque",
            "CHRISTIAN DIOR táska", "BLACK PEOPLE CARRIER",
        )
        for query in queries:
            with self.subTest(query=query):
                self.assertTrue(video_terms.allowed(query))

    def test_non_strings_are_rejected(self):
        for query in (None, 42, [], {}):
            with self.subTest(query=query):
                self.assertFalse(video_terms.allowed(query))


if __name__ == "__main__":
    unittest.main()
