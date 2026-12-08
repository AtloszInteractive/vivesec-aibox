"""POST /spell (tests 6-7, V4): the words a dictionary rejects, with suggestions; never an
error without hunspell. The Hunspell tests run where hunspell and its dictionaries are
installed (the rag image) and are skipped elsewhere.

    python -m unittest spell_test
    docker run --rm -v "${PWD}:/src:ro" -w /src/rag_service vivesec-rag python -m unittest spell_test
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import spell


class FakeChecker:
    def __init__(self, rejected):
        self.rejected = rejected
        self.seen = []

    def check(self, words, timeout=None):
        self.seen.append(list(words))
        return {word: ["x"] for word in words if word in self.rejected}


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {"RAG_STORE_BACKEND": "json",
                                     "RAG_INDEX_PATH": os.path.join(cls.temp.name, "index.json"),
                                     "RAG_API_KEY": ""}):
            import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, body):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/spell" % self.server.server_port,
            data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_without_hunspell_the_check_is_unavailable_not_an_error(self):
        with patch.object(spell, "_binary", lambda: None), patch.dict(spell._CHECKERS, {},
                                                                      clear=True):
            status, body = self.post({"lang": "hu", "words": ["ellenőrizzi"]})
            self.assertEqual((status, body["available"]), (200, False))
            self.assertFalse(any(spell.status().values()))

    def test_bad_requests(self):
        for body in ({"lang": "xx", "words": ["szó"]}, {"lang": "hu", "words": "szó"},
                     {"lang": "hu", "words": ["két szó"]}, {"lang": "hu", "words": ["^cmd"]},
                     {"lang": "hu", "words": ["sz\u00f3\n"]}, {"lang": "hu", "words": ["a1"]},
                     {"lang": "hu", "words": ["a" * 65]},
                     {"lang": "hu", "words": ["szó"] * (spell.MAX_WORDS + 1)},
                     {"lang": "hu", "words": ["szó"], "accept": ["xx"]}):
            with self.subTest(body=str(body)[:60]):
                self.assertEqual(self.post(body)[0], 400)

    def test_a_word_the_other_dictionary_takes_is_not_unknown(self):
        hu = FakeChecker({"premises", "ellenőrizzi", "fájlat", "suchen", "details"})
        en = FakeChecker({"ellenőrizzi", "fájlat", "suchen"})
        de = FakeChecker({"ellenőrizzi", "fájlat"})
        with patch.dict(spell._CHECKERS, {"hu": hu, "en": en, "de": de}, clear=True):
            status, body = self.post({"lang": "hu", "words": ["premises", "ellenőrizzi",
                                                              "fájlat", "rendben", "fájlat",
                                                              "suchen", "details"],
                                      "accept": ["en", "de"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["unknown"], {"ellenőrizzi": ["x"], "fájlat": ["x"]})
        # X6: which dictionary took a word the answer's language rejects
        self.assertEqual(body["foreign"], {"premises": "en", "suchen": "de", "details": "en"})
        self.assertEqual(hu.seen, [["premises", "ellenőrizzi", "fájlat", "rendben", "suchen",
                                    "details"]])

    def test_the_hyphen_splits_of_a_long_compound_come_on_request(self):
        # 35/4: the 6-3 rule ("börtön-kapcsolattartó")
        words = {"börtön", "kapcsolat", "tartó", "kapcsolattartó", "börtönkapcsolat"}
        hu = FakeChecker({"börtönkapcsolattartó"})
        rejected = lambda lang, parts: {p for p in parts if p not in words}  # noqa: E731
        with patch.dict(spell._CHECKERS, {"hu": hu}, clear=True), \
                patch.object(spell, "_rejected", rejected):
            _, plain = self.post({"lang": "hu", "words": ["börtönkapcsolattartó"]})
            status, body = self.post({"lang": "hu", "words": ["börtönkapcsolattartó", "rendben"],
                                      "hyphen": True})
        self.assertNotIn("hyphen", plain)
        self.assertEqual(status, 200)
        self.assertEqual(body["hyphen"], {"börtönkapcsolattartó": [
            "börtön-kapcsolattartó", "börtönkapcsolat-tartó"]})


@unittest.skipUnless(spell.status().get("hu"), "hunspell with hu_HU is not installed")
class HunspellTest(unittest.TestCase):
    def test_misspellings_suggestions_and_the_own_word_list(self):
        found = spell.unknown_words("hu", ["költséexport", "mennyiségcökkenés", "ellenőrzi",
                                           "pótszámlák", "selejtarányok", "premises"],
                                    accept=["en"])
        self.assertEqual(sorted(found), ["költséexport", "mennyiségcökkenés"])
        self.assertIn("mennyiségcsökkenés", found["mennyiségcökkenés"])
        # the process stays and answers again
        self.assertEqual(spell.unknown_words("hu", ["számla"]), {})

    def test_english_and_german_words_of_a_hungarian_text(self):
        unknown, foreign = spell.classify("hu", ["available", "details", "suchen", "számla",
                                                 "megerítenek"], accept=["en", "de"])
        self.assertEqual(foreign, {"available": "en", "details": "en", "suchen": "de"})
        self.assertEqual(list(unknown), ["megerítenek"])

    def test_the_6_3_rule_splits_a_long_compound_but_not_an_adjective_and_a_noun(self):
        # 35/4: hu_HU rejects these without a hyphen and suggests none or a wrong one
        found = spell.hyphen_splits("hu", ["börtönkapcsolattartóval", "tűzvédelmiszakértő",
                                           "adatvédelmiincidens", "költségvetéstervezés",
                                           "mennyiségcökkenés"])
        self.assertIn("börtön-kapcsolattartóval", found["börtönkapcsolattartóval"])
        self.assertEqual(sorted(found["költségvetéstervezés"]),
                         ["költség-vetéstervezés", "költségvetés-tervezés"])
        self.assertEqual(sorted(found), ["börtönkapcsolattartóval", "költségvetéstervezés"])
        self.assertEqual(spell.unknown_words("hu", ["börtön-kapcsolattartóval"]), {})

    def test_a_stopped_process_is_started_again(self):
        checker = spell.checker("hu")
        spell.unknown_words("hu", ["számla"])
        checker.proc.kill()
        checker.proc.wait()
        self.assertIn("fájlat", spell.unknown_words("hu", ["fájlat"]))


if __name__ == "__main__":
    unittest.main()
