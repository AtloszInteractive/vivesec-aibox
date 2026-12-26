"""AJ16: the question in the corpus's language (`alternates`), sent by the adapter for
an English question on a Hungarian knowledge pack. The keyword search cannot match
across languages; the alternate's words find the passage, and without one the search
is unchanged. The same in the JSON and the SQLite store. The embedding is the fallback
(hashed words), not bge-m3: these tests show what reaches the ranking, not how well a
multilingual model ranks it.

    VIVESEC_BACKEND=fallback python -m unittest alternates_test
"""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("VIVESEC_BACKEND", "fallback")
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import retrieval  # noqa: E402
import store  # noqa: E402

CORPUS = "pack-2222"
ROOT = "/storage/drives/pack"
FAQ = ("Proxy beállítása: az adminfelületen a Beállítások, Hálózat, Proxy menüben adja meg "
       "a címet és a portot.")
OTHER = "A szabadságot a HR-rendszerben kell kérni, legalább öt munkanappal előre."
QUESTION = "Where do I configure it on the admin page?"
TRANSLATED = "Hol állíthatom be az adminfelületen?"


class AlternatesOfTest(unittest.TestCase):
    def test_only_nonempty_texts_and_at_most_the_limit(self):
        self.assertEqual(retrieval.alternates_of(None), [])
        self.assertEqual(retrieval.alternates_of(["", "  ", 3, " a ", "a", "b", "c"]),
                         ["a", "b"])
        self.assertEqual(len(retrieval.alternates_of(["x" * 5000])[0]),
                         retrieval.ALTERNATE_CHARS)

    def test_the_alternate_s_words_join_the_keyword_search(self):
        self.assertEqual(retrieval.lexical_terms("proxy settings", alternates=["proxy beállítás"]),
                         ["proxy", "settings", "beallitas"])
        self.assertEqual(retrieval.lexical_terms("proxy settings", (), True, ["proxybeállítása"]),
                         [("proxy", False), ("setti", True), ("proxybealli", True)])

    def test_large_context_makes_room_for_a_close_second_document(self):
        pool = [{"source_path": "a", "chunk_id": "a%d" % i, "score": score}
                for i, score in enumerate((0.90, 0.89, 0.88))]
        pool += [{"source_path": name, "chunk_id": name, "score": score}
                 for name, score in zip("bcdef", (0.87, 0.86, 0.85, 0.84, 0.83))]
        pool += [{"source_path": "g", "chunk_id": "g", "score": 0.84},
                 {"source_path": "h", "chunk_id": "h", "score": 0.83}]
        chosen = retrieval.spread(pool, 8, 0.08)
        self.assertEqual(sum(item["source_path"] == "a" for item in chosen[:8]), 1)
        self.assertIn("g", [item["source_path"] for item in chosen[:8]])


class JsonStoreTest(unittest.TestCase):
    def make_store(self):
        return store.RagStore()

    def setUp(self):
        self.store = self.make_store()
        for name, text in (("gyik.txt", FAQ), ("hr.txt", OTHER)):
            self.store._index_document(
                corpus_id=CORPUS, tenant_id="default", source_path=ROOT + "/" + name,
                title=name, pages=[(1, "root", text)], mtime=None, size=None, acl=None)

    def test_the_translated_question_finds_the_passage_by_its_words(self):
        for stems in (False, True):
            _, plain = self.store.search_context(CORPUS, QUESTION, top_k=2,
                                                 lexical_stems=stems)
            self.assertEqual(plain["lexical_candidates"], 0)
            self.assertEqual(plain["alternates"], 0)
            contexts, crossed = self.store.search_context(
                CORPUS, QUESTION, top_k=2, lexical_stems=stems, alternates=[TRANSLATED])
            self.assertEqual(crossed["alternates"], 1)
            self.assertEqual(crossed["lexical_candidates"], 1)
            self.assertEqual(contexts[0]["source_path"], ROOT + "/gyik.txt")
            self.assertEqual(contexts[0]["text"], FAQ)
            self.assertEqual(contexts[0]["score_breakdown"]["keyword"], 1.0)

    def test_a_source_limited_search_does_not_spread_away_clauses(self):
        real = retrieval.spread
        with mock.patch.object(retrieval, "spread", wraps=real) as spread:
            self.store.search_context(CORPUS, QUESTION, top_k=8,
                                      source_paths=[ROOT + "/gyik.txt", ROOT + "/hr.txt"])
        self.assertEqual(spread.call_args.args[2], 0.0)

    def test_dense_search_uses_scoped_spelling_repair(self):
        typed = "beallitas"
        with mock.patch.object(self.store, "_embed_queries",
                               wraps=self.store._embed_queries) as embed:
            self.store.search_context(CORPUS, typed, top_k=2)
        self.assertEqual(["be\u00e1ll\u00edt\u00e1s"], embed.call_args.args[0])

    def test_empty_alternates_change_nothing(self):
        before, _ = self.store.search_context(CORPUS, QUESTION, top_k=2)
        after, debug = self.store.search_context(CORPUS, QUESTION, top_k=2, alternates=["", " "])
        self.assertEqual(debug["alternates"], 0)
        self.assertEqual([c["chunk_id"] for c in after], [c["chunk_id"] for c in before])
        self.assertEqual([c["score"] for c in after], [c["score"] for c in before])


class SqliteStoreTest(JsonStoreTest):
    def make_store(self):
        import sqlite_store
        result = sqlite_store.SqliteVecStore()
        self.addCleanup(result._conn.close)
        return result


if __name__ == "__main__":
    unittest.main()
