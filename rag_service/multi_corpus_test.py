"""Retrieval across several corpora -- and the isolation that must survive it.

The corpus filter IS the ACL in this system, so widening a search from one
corpus to a list is a security change as much as a feature. These tests pin
both directions: a scope reaches every corpus it lists, and it reaches nothing
else, even when the question targets the excluded corpus directly.

    VIVESEC_BACKEND=fallback python rag_service/multi_corpus_test.py
"""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import store  # noqa: E402

FINANCE = "finance-1111"
HR = "hr-2222"
LEGAL = "legal-3333"

SHARED = "The travel policy grants a daily allowance for every trip."
HR_ONLY = "The works council reviews the salary bands each spring."
LEGAL_ONLY = "The supply agreement caps liquidated damages at ten percent."


class MultiCorpusSearchTest(unittest.TestCase):
    def setUp(self):
        self.store = store.RagStore()
        self._index(FINANCE, "/storage/drives/finance/travel.txt", SHARED)
        self._index(HR, "/storage/drives/hr/travel.txt", SHARED)
        self._index(HR, "/storage/drives/hr/council.txt", HR_ONLY)
        self._index(LEGAL, "/storage/drives/legal/supply.txt", LEGAL_ONLY)

    def _index(self, corpus_id, path, text):
        self.store._index_document(
            corpus_id=corpus_id, tenant_id="default", source_path=path,
            title=path.rsplit("/", 1)[-1], pages=[(1, "root", text)],
            mtime=None, size=None)

    def _paths(self, contexts):
        return [c["source_path"] for c in contexts]

    # -- the feature --------------------------------------------------------
    def test_scope_reaches_every_listed_corpus(self):
        contexts, _ = self.store.search_context(
            None, "travel policy daily allowance", top_k=2,
            corpus_ids=[FINANCE, HR])
        self.assertEqual(len(contexts), 2)
        self.assertEqual({c["corpus_id"] for c in contexts}, {FINANCE, HR})

    def test_each_context_reports_its_own_corpus(self):
        # The UI labels citations by drive; a hit carrying the requesting
        # corpus instead of its owner would mislabel every cross-drive answer.
        contexts, _ = self.store.search_context(
            None, "works council salary bands", top_k=3,
            corpus_ids=[FINANCE, HR])
        owners = {c["source_path"]: c["corpus_id"] for c in contexts}
        self.assertEqual(owners["/storage/drives/hr/council.txt"], HR)

    # -- the isolation that must not regress --------------------------------
    def test_a_corpus_outside_the_scope_is_never_returned(self):
        contexts, _ = self.store.search_context(
            None, "supply agreement liquidated damages", top_k=5,
            corpus_ids=[FINANCE, HR])
        self.assertNotIn("/storage/drives/legal/supply.txt", self._paths(contexts))
        self.assertNotIn(LEGAL, {c["corpus_id"] for c in contexts})

    def test_single_corpus_scope_stays_isolated(self):
        contexts, _ = self.store.search_context(
            None, "works council salary bands", top_k=5, corpus_ids=[FINANCE])
        self.assertTrue(contexts)
        self.assertEqual({c["corpus_id"] for c in contexts}, {FINANCE})

    # -- v1 contract compatibility ------------------------------------------
    def test_a_plain_corpus_id_still_works(self):
        contexts, _ = self.store.search_context(FINANCE, "travel policy", top_k=5)
        self.assertTrue(contexts)
        self.assertEqual({c["corpus_id"] for c in contexts}, {FINANCE})

    def test_empty_scope_returns_nothing(self):
        contexts, debug = self.store.search_context(None, "travel policy", top_k=5)
        self.assertEqual(contexts, [])
        self.assertEqual(debug["chunk_hits_count"], 0)

    # -- one document must not crowd out another the question needs ---------
    ORDERS = "/storage/drives/ops/orders.csv"
    STOCK = "/storage/drives/ops/stock.csv"
    NOISE = "/storage/drives/ops/canteen.txt"

    @staticmethod
    def _vector(text):
        if "zzother" in text:
            return [-0.559, 0.829]   # the stock list just under a 0.5 floor, orders far below
        if "zzquery" in text:
            return [1.0, 0.0]
        if text.startswith("Order"):
            return [0.95, 0.312]     # cosine 0.95 with zzquery
        if text.startswith("Stock"):
            return [0.47, 0.8827] if "stockword" in text else [0.9, 0.436]
        return [-0.94, -0.342]       # unrelated

    def _ops_store(self, stock_text):
        result = self._fresh_store()
        embed = patch.object(result, "_embed",
                             side_effect=lambda texts: [self._vector(t) for t in texts])
        embed.start()
        self.addCleanup(embed.stop)
        self.store = result
        result._index_document("ops-4444", "default", self.ORDERS, "orders.csv",
                               [(i, "root", "Order VR-%d of material PX-%d is open" % (i, i))
                                for i in range(1, 9)], None, None)
        result._index_document("ops-4444", "default", self.STOCK, "stock.csv",
                               [(1, "root", stock_text)], None, None)
        result._index_document("ops-4444", "default", self.NOISE, "canteen.txt",
                               [(1, "root", "Canteen menu for Monday")], None, None)
        return result

    def test_a_close_second_document_gets_a_slot_from_a_crowded_one(self):
        ops = self._ops_store("Stock list: PX-1 holds 620 pieces")
        contexts, _ = ops.search_context("ops-4444", "zzquery", top_k=5)
        paths = self._paths(contexts)
        self.assertEqual((5, 4, 1), (len(paths), paths.count(self.ORDERS), paths.count(self.STOCK)))
        self.assertNotIn(self.NOISE, paths)  # far from the best hit: no slot
        with patch.object(sys.modules[type(ops).__module__], "SPREAD_MARGIN", 0.0):
            contexts, _ = ops.search_context("ops-4444", "zzquery", top_k=5)
        self.assertEqual([self.ORDERS] * 5, self._paths(contexts))

    def test_the_floor_still_holds_for_a_keyword_match_under_it(self):
        ops = self._ops_store("Stock list: stockword PX-1 holds 620 pieces")
        module = sys.modules[type(ops).__module__]
        with patch.multiple(module, MIN_SCORE=0.5, MIN_SCORE_ACTIVE=True):
            contexts, _ = ops.search_context("ops-4444", "zzquery stockword", top_k=5)
            self.assertEqual([self.ORDERS] * 5, self._paths(contexts))
            contexts, _ = ops.search_context("ops-4444", "zzother stockword", top_k=5)
            self.assertEqual([], contexts)

    def _fresh_store(self):
        return store.RagStore()

    # -- the same question, the same passages (36/1, Z1) ---------------------
    def test_passages_of_an_equal_score_come_in_the_same_order_whatever_the_index_order(self):
        paths = ["/storage/drives/ops/copy%d.txt" % index for index in range(6)]
        orders = []
        for indexed in (paths, list(reversed(paths))):
            ops = self._fresh_store()
            with patch.object(ops, "_embed", side_effect=lambda texts: [[1.0, 0.0] for _ in texts]):
                for path in indexed:
                    ops._index_document("ops-4444", "default", path, path.rsplit("/", 1)[-1],
                                        [(1, "root", "Canteen menu for Monday, %s" % path[-5])],
                                        None, None)
                contexts, _ = ops.search_context("ops-4444", "canteen menu", top_k=4)
            orders.append([context["chunk_id"] for context in contexts])
        self.assertEqual(len(orders[0]), 4)
        self.assertEqual(orders[0], orders[1])

    def test_a_question_is_embedded_once_and_asked_again_with_the_same_vector(self):
        calls = []

        def embed(texts):
            calls.append(list(texts))
            return [[1.0, 0.0] for _ in texts]

        ops = self._fresh_store()
        with patch.object(ops, "_embed", side_effect=embed):
            ops._index_document("ops-4444", "default", self.NOISE, "canteen.txt",
                                [(1, "root", "Canteen menu for Monday")], None, None)
            calls.clear()
            first, _ = ops.search_context("ops-4444", "canteen menu", top_k=3)
            asked = len(calls)
            second, _ = ops.search_context("ops-4444", "canteen menu", top_k=3)
            self.assertEqual(len(calls), asked)
            self.assertEqual(first, second)
            ops.search_context("ops-4444", "monday", top_k=3)
            self.assertGreater(len(calls), asked)


class QueryVectorsTest(unittest.TestCase):
    def test_a_failed_vector_is_asked_again_and_the_oldest_question_leaves_first(self):
        import retrieval
        calls = []

        def embed(texts):
            calls.append(list(texts))
            return [[] if text == "down" else [float(len(text))] for text in texts]

        cache = retrieval.QueryVectors(size=2)
        self.assertEqual(cache.get("b", ["a", "down", "a"], embed), [[1.0], [], [1.0]])
        self.assertEqual(calls, [["a", "down"]])
        self.assertEqual(cache.get("b", ["down"], embed), [[]])
        cache.get("b", ["bb", "ccc"], embed)
        cache.get("b", ["bb", "a"], embed)
        cache.get("other", ["bb"], embed)
        self.assertEqual(calls[2:], [["bb", "ccc"], ["a"], ["bb"]])

    def test_a_tie_is_decided_by_the_chunk_id_below_the_reported_precision(self):
        import retrieval
        hits = [(0.8000000001, "c"), (0.8, "a"), (0.9, "z"), (0.7999999999, "b")]
        hits.sort(key=lambda hit: retrieval.rank_key(*hit))
        self.assertEqual([chunk_id for _, chunk_id in hits], ["z", "a", "b", "c"])


class SqliteHybridSearchTest(MultiCorpusSearchTest):
    def setUp(self):
        import sqlite_store
        self.store = sqlite_store.SqliteVecStore()
        self.addCleanup(self.store._conn.close)
        self._index(FINANCE, "/storage/drives/finance/travel.txt", SHARED)
        self._index(HR, "/storage/drives/hr/travel.txt", SHARED)
        self._index(HR, "/storage/drives/hr/council.txt", HR_ONLY)
        self._index(LEGAL, "/storage/drives/legal/supply.txt", LEGAL_ONLY)

    def test_name_lookup_survives_unhelpful_vectors(self):
        target = "/storage/drives/hr/director.txt"
        with patch.object(self.store, "_embed", side_effect=lambda texts: [[1.0, 0.0] for text in texts]):
            self.store = self._fresh_store()
            with patch.object(self.store, "_embed", side_effect=lambda texts: [[1.0, 0.0] for text in texts]):
                for index in range(300):
                    self._index(FINANCE, "/storage/drives/finance/staff%d.txt" % index,
                                "Other staff work for another company.")
                self._index(HR, target, "Szeredy Csaba represents ViVeTech Zrt as CEO.")
                self._index(LEGAL, "/storage/drives/legal/secret.txt", "Szeredy Csaba private legal record.")
                contexts, debug = self.store.search_context(
                    [FINANCE, HR], "szeredy csaba melyik cegnel dolgozik?", top_k=1)
                self.assertEqual([target], self._paths(contexts))
                self.assertGreater(debug["lexical_candidates"], 0)
                self.assertLessEqual(debug["dense_candidates"], 40)
                self.assertLessEqual(debug["lexical_candidates"], 40)

    def _fresh_store(self):
        import sqlite_store
        result = sqlite_store.SqliteVecStore()
        self.addCleanup(result._conn.close)
        return result

    def test_explicit_file_is_a_prefilter_across_drives(self):
        contexts, _ = self.store.search_context(
            [FINANCE, HR], "salary bands", top_k=5, source_paths=["travel.txt"])
        self.assertEqual({FINANCE, HR}, {context["corpus_id"] for context in contexts})
        self.assertTrue(all(context["source_path"].endswith("/travel.txt") for context in contexts))
        contexts, _ = self.store.search_context(
            [FINANCE, HR], "supply", source_paths=["/storage/drives/legal/supply.txt"])
        self.assertEqual(contexts, [])
        contexts, _ = self.store.search_context(FINANCE, "travel", source_paths=["missing.txt"])
        self.assertEqual(contexts, [])

    def test_evidence_is_reloaded_only_inside_current_scope(self):
        old, _ = self.store.search_context(HR, "works council", top_k=1)
        reference = old[0]["chunk_id"]
        contexts, debug = self.store.search_context(
            FINANCE, "travel", evidence_chunk_ids=[reference])
        self.assertEqual(debug["evidence_revalidated"], 0)
        self.assertNotIn(reference, [context["chunk_id"] for context in contexts])
        contexts, debug = self.store.search_context(
            [FINANCE, HR], "travel", evidence_chunk_ids=[reference])
        self.assertEqual(contexts[0]["chunk_id"], reference)
        self.assertEqual(debug["evidence_revalidated"], 1)

    def test_fts_tracks_replacement_and_deletion(self):
        path = "/storage/drives/hr/person.txt"
        self._index(HR, path, "Uniquename person record")
        self._index(HR, path, "Replacement text")
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM chunk_text_fts WHERE chunk_text_fts MATCH 'Uniquename'").fetchone()[0], 0)
        self.store.drop_tree(HR, path, False)
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM chunk_text_fts WHERE chunk_text_fts MATCH 'Replacement'").fetchone()[0], 0)

    def test_existing_database_backfills_without_embedding(self):
        import sqlite_store
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "index.sqlite")
            original = sqlite_store.SqliteVecStore(path)
            original._index_document(HR, "default", "/hr/person.txt", "person.txt",
                                     [(1, "root", "Uniquename employment record")], None, None)
            original._conn.executescript("""
                DROP TRIGGER chunks_fts_insert;
                DROP TRIGGER chunks_fts_delete;
                DROP TRIGGER chunks_fts_update;
                DROP TABLE chunk_text_fts;
                DELETE FROM meta WHERE key='fts_ready';
            """)
            original._conn.close()
            with patch.object(sqlite_store.SqliteVecStore, "_embed", side_effect=AssertionError("reembedding")):
                migrated = sqlite_store.SqliteVecStore(path)
            try:
                self.assertEqual(migrated._conn.execute(
                    "SELECT count(*) FROM chunk_text_fts WHERE chunk_text_fts MATCH 'Uniquename'").fetchone()[0], 1)
                migrated._conn.execute("DELETE FROM meta WHERE key='fts_ready'")
                migrated._conn.execute("INSERT INTO chunk_text_fts(chunk_text_fts) VALUES('delete-all')")
                migrated._conn.commit()
            finally:
                migrated._conn.close()
            restarted = sqlite_store.SqliteVecStore(path)
            try:
                self.assertEqual(restarted._conn.execute(
                    "SELECT count(*) FROM chunk_text_fts WHERE chunk_text_fts MATCH 'Uniquename'").fetchone()[0], 1)
                restarted._conn.execute("INSERT INTO chunk_text_fts(chunk_text_fts, rank) VALUES('integrity-check', 1)")
            finally:
                restarted._conn.close()


class NormalizeCorpusIdsTest(unittest.TestCase):
    def test_prefers_the_list_and_keeps_order(self):
        self.assertEqual(
            store.normalize_corpus_ids("ignored", [HR, FINANCE]), [HR, FINANCE])

    def test_falls_back_to_the_single_id(self):
        self.assertEqual(store.normalize_corpus_ids(FINANCE, None), [FINANCE])
        self.assertEqual(store.normalize_corpus_ids(FINANCE, []), [FINANCE])

    def test_drops_duplicates_and_blanks(self):
        self.assertEqual(
            store.normalize_corpus_ids(None, [FINANCE, " ", FINANCE, HR, None]),
            [FINANCE, HR])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(store.normalize_corpus_ids(None, None), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
