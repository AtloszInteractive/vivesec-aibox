"""R-K11: the keyword search by word stems, asked for by the Office chat
(`lexical_stems`): an inflected question word finds the document's other forms
("titkosítással" -> "titkosítást", "vivesecboxon" -> "ViVeSecBox"). Without the
option the search is unchanged. The same in the JSON and the SQLite store.

    VIVESEC_BACKEND=fallback python -m unittest lexical_stems_test
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import retrieval  # noqa: E402
import store  # noqa: E402

CORPUS = "pack-1111"
ROOT = "/storage/drives/pack"
FAQ = "Milyen titkosítást használ a ViVeSecBox? A fájlokat AES-SIV titkosítja."
OTHER = "A szabadságot a HR-rendszerben kell kérni, legalább öt munkanappal előre."


class StemTest(unittest.TestCase):
    def test_longer_words_search_by_their_stem(self):
        self.assertEqual(retrieval.stem("titkositassal"), ("titkosita", True))
        self.assertEqual(retrieval.stem("vivesecboxon"), ("vivesecb", True))
        self.assertEqual(retrieval.stem("jelszot"), ("jelsz", True))
        self.assertEqual(retrieval.stem("box"), ("box", False))
        self.assertEqual(retrieval.stems("Jelszót? jelszót!"), [("jelsz", True)])
        words = set(retrieval.terms(FAQ, limit=None))
        self.assertTrue(retrieval.stem_matches(retrieval.stem("titkositassal"), words))
        self.assertTrue(retrieval.stem_matches(retrieval.stem("vivesecboxon"), words))
        self.assertFalse(retrieval.stem_matches(("box", False), words))


class JsonStoreTest(unittest.TestCase):
    def make_store(self):
        return store.RagStore()

    def setUp(self):
        self.store = self.make_store()
        for name, text in (("gyik.txt", FAQ), ("hr.txt", OTHER)):
            self.store._index_document(
                corpus_id=CORPUS, tenant_id="default", source_path=ROOT + "/" + name,
                title=name, pages=[(1, "root", text)], mtime=None, size=None, acl=None)

    def search(self, **options):
        return self.store.search_context(CORPUS, "titkosítással vivesecboxon", top_k=2,
                                         **options)

    def test_an_inflected_question_finds_the_passage_by_its_stems(self):
        _, plain = self.search()
        self.assertEqual(plain["lexical_candidates"], 0)
        contexts, stemmed = self.search(lexical_stems=True)
        self.assertEqual(stemmed["lexical_candidates"], 1)
        self.assertEqual(contexts[0]["source_path"], ROOT + "/gyik.txt")
        self.assertEqual(contexts[0]["text"], FAQ)
        self.assertEqual(contexts[0]["score_breakdown"]["keyword"], 1.0)

    def test_a_one_letter_typo_finds_the_corpus_word(self):
        # 42/6 (AE12): "Vilas" for the sheet "Villas" found no passage.
        self.store._index_document(
            corpus_id=CORPUS, tenant_id="default", source_path=ROOT + "/forgalmak.xlsx",
            title="forgalmak.xlsx", pages=[(1, "Villas", "Sheet: Villas\nÜgyfél | Nettó")],
            mtime=None, size=None, acl=None)
        for stems in (False, True):
            contexts, debug = self.store.search_context(CORPUS, "Vilas", top_k=2,
                                                        lexical_stems=stems)
            self.assertEqual(debug["lexical_candidates"], 1)
            self.assertEqual(contexts[0]["source_path"], ROOT + "/forgalmak.xlsx")

    def test_repaired_terms_add_only_the_typo_reading(self):
        self.assertEqual(retrieval.repaired_terms("arajanlatok Vilas", ["árajánlatok Villas"]),
                         ["villas"])
        self.assertEqual(retrieval.lexical_terms("a Vilas", ["a Villas"]),
                         ["vilas", "villas"])


class SqliteStoreTest(JsonStoreTest):
    def make_store(self):
        import sqlite_store
        result = sqlite_store.SqliteVecStore()
        self.addCleanup(result._conn.close)
        return result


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
            "http://127.0.0.1:%d/rag/search_context" % self.server.server_port,
            data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.loads(response.read())

    def test_the_option_reaches_the_store_only_when_asked(self):
        seen = []

        def search_context(scope, question, top_k, max_tokens, **options):
            seen.append(options)
            return [], {}

        with patch.object(self.service.STORE, "search_context", search_context):
            self.post({"corpus_id": CORPUS, "question": "titkosítás", "lexical_stems": True})
            self.post({"corpus_id": CORPUS, "question": "titkosítás"})
        self.assertTrue(seen[0].get("lexical_stems"))
        self.assertNotIn("lexical_stems", seen[1])

    def test_the_alternates_reach_the_store_only_when_given(self):
        # AJ16 (alternates_test): the question in the corpus's language.
        seen = []

        def search_context(scope, question, top_k, max_tokens, **options):
            seen.append(options)
            return [], {}

        with patch.object(self.service.STORE, "search_context", search_context):
            self.post({"corpus_id": CORPUS, "question": "proxy", "alternates": ["proxi"]})
            self.post({"corpus_id": CORPUS, "question": "proxy", "alternates": [" "]})
            for bad in ("text", [1], ["a", "b", "c"]):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    self.post({"corpus_id": CORPUS, "question": "proxy", "alternates": bad})
                self.assertEqual(caught.exception.code, 400)
        self.assertEqual(seen[0].get("alternates"), ["proxi"])
        self.assertNotIn("alternates", seen[1])
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
