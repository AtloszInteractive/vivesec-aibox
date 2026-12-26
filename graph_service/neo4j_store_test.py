"""The Neo4j store must behave exactly like the memory store.

Opt-in, because it WIPES the graph in the target database:
    GRAPH_TEST_NEO4J_URI=bolt://127.0.0.1:7687
    GRAPH_TEST_NEO4J_PASSWORD_FILE=<file with the password>   (user: neo4j)
"""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import queries  # noqa: E402
import leakage_test  # noqa: E402
import review_undo_test  # noqa: E402
import visibility_test  # noqa: E402
from model import Document, Entity, Evidence, Mention, Relation  # noqa: E402
from visibility import Scope  # noqa: E402


class CachedAclTest(unittest.TestCase):
    """The read cache over a stand-in for Neo4j (no database needed)."""

    def setUp(self):
        import neo4j_store
        from graph_store import MemoryGraphStore

        class Db(MemoryGraphStore):
            def __init__(self):
                super().__init__()
                self.writes = []

            def export(self):
                return [], [], [], []

            def set_acls(self, doc_ids, acl):
                self.writes.append(list(doc_ids))
                return super().set_acls(doc_ids, acl)

        patcher = mock.patch.object(neo4j_store, "ACL_BATCH", 2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = Db()
        self.s = neo4j_store.CachedNeo4jStore(self.db)
        for i in range(5):
            # Two objects: the database and the mirror never share one.
            doc = Document("d%d" % i, "c1", "/x/d%d.pdf" % i)
            self.db.put_document(copy.deepcopy(doc), [], [], [])
            self.s.mirror.put_document(doc, [], [], [])
        self.ids = ["d%d" % i for i in range(5)]
        self.rule = {"restricted": True, "allow": ["user:u1"], "deny": [], "classification": 0}

    def test_only_changed_documents_reach_the_database_in_batches(self):
        self.s.set_acl("d1", self.rule)
        self.db.writes.clear()
        self.assertEqual(5, self.s.set_acls(self.ids + ["missing"], self.rule))
        self.assertEqual([["d0"], ["d2", "d3"], ["d4"]], self.db.writes)
        self.assertEqual([self.rule] * 5, [self.db.documents[d].acl for d in self.ids])
        self.db.writes.clear()
        self.assertEqual(5, self.s.set_acls(self.ids, self.rule))
        self.assertEqual([], self.db.writes)

    def test_a_failed_write_is_tried_again(self):
        with mock.patch.object(self.db, "set_acls", side_effect=OSError("database away")):
            with self.assertRaises(OSError):
                self.s.set_acls(self.ids, self.rule)
        self.assertEqual(5, self.s.set_acls(self.ids, self.rule))
        self.assertEqual([self.rule] * 5, [self.db.documents[d].acl for d in self.ids])


URI = os.environ.get("GRAPH_TEST_NEO4J_URI", "")
PASSWORD_FILE = os.environ.get("GRAPH_TEST_NEO4J_PASSWORD_FILE", "")


def neo4j_store():
    from neo4j_store import Neo4jGraphStore

    with open(PASSWORD_FILE, encoding="utf-8") as f:
        store = Neo4jGraphStore(URI, "neo4j", f.read().strip())
    store.wipe()
    return store


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class Neo4jVisibilityTest(visibility_test.VisibilityTest):
    def make_store(self):
        self._store = neo4j_store()
        return self._store

    def tearDown(self):
        self._store.close()


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class CachedNeo4jVisibilityTest(visibility_test.VisibilityTest):
    def make_store(self):
        from neo4j_store import CachedNeo4jStore

        self._store = CachedNeo4jStore(neo4j_store())
        return self._store

    def tearDown(self):
        self._store.close()

    def test_a_restarted_service_sees_the_same_graph(self):
        from neo4j_store import CachedNeo4jStore

        before = self.s.view(Scope(["c1"], visibility_test.ANNA))
        again = CachedNeo4jStore(self._store.db)
        after = again.view(Scope(["c1"], visibility_test.ANNA))
        self.assertEqual([n["id"] for n in before.nodes()], [n["id"] for n in after.nodes()])
        self.assertEqual(list(before.edges()), list(after.edges()))


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class CachedNeo4jUndoTest(review_undo_test.SharedDocumentUndoTest):
    """Undoing a merge on Neo4j: what is persisted equals the mirror."""

    def make_store(self):
        from neo4j_store import CachedNeo4jStore

        return CachedNeo4jStore(neo4j_store())

    def tearDown(self):
        from neo4j_store import CachedNeo4jStore

        self.assertEqual(review_undo_test.snapshot(self.store),
                         review_undo_test.snapshot(CachedNeo4jStore(self.store.db)))
        self.store.close()


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class Neo4jStoreTest(unittest.TestCase):
    def setUp(self):
        self.s = neo4j_store()

    def tearDown(self):
        self.s.close()

    def test_reingesting_a_document_replaces_its_data(self):
        doc = Document("d1", "c1", "/x/d1.pdf")
        a, b = Entity("A", "person", "", "Kiss Ádám"), Entity("B", "person", "", "Nagy Béla")
        self.s.put_document(doc, [a, b], [Mention("m1", "d1", "A", "Kiss Ádám"),
                                          Mention("m2", "d1", "B", "Nagy Béla")],
                            [Relation("r1", "MET", "A", "B", "2026-01-01", "2026-01-01", "",
                                      [Evidence("d1", "q")])])
        self.s.put_document(doc, [a], [Mention("m1", "d1", "A", "Kiss Ádám")], [])
        self.assertEqual({"documents": 1, "entities": 1, "mentions": 1, "relations": 0},
                         self.s.counts())

    def test_failed_document_is_rolled_back(self):
        from graph_store import StoreError

        doc = Document("d1", "c1", "/x/d1.pdf")
        with self.assertRaises(StoreError):
            self.s.put_document(doc, [Entity("A", "person", "", "x")],
                                [Mention("m1", "d1", "A", "x")],
                                [Relation("r1", "MET", "A", "missing", None, None, "",
                                          [Evidence("d1", "q")])])
        self.assertEqual(0, self.s.counts()["entities"])

    def test_path_over_persisted_graph(self):
        for i in range(4):
            doc = Document("d%d" % i, "c1", "/x/d%d.pdf" % i)
            ents = [Entity("P%d" % i, "person", "", "P%d" % i),
                    Entity("P%d" % (i + 1), "person", "", "P%d" % (i + 1))]
            self.s.put_document(doc, ents,
                                [Mention("m%d-%d" % (i, j), doc.doc_id, e.id, e.label)
                                 for j, e in enumerate(ents)],
                                [Relation("r%d" % i, "MET", ents[0].id, ents[1].id, None, None,
                                          "", [Evidence(doc.doc_id, "q")])])
        path = queries.shortest_path(self.s.view(Scope(["c1"])), "P0", "P4")
        self.assertEqual(["P0", "P1", "P2", "P3", "P4"], [n["id"] for n in path["nodes"]])


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class Neo4jLeakageTest(leakage_test.LeakageTest):
    """The full graph in Neo4j (Cypher reads), the oracle in memory."""

    with_worker = False  # ingestion needs the read cache
    # Answered from the read cache only (no cache: no ingestion, no reprocessing).
    skip_paths = frozenset({"/documents/profile"})

    def make_store(self):
        return neo4j_store()

    def close_store(self, store):
        store.close()


@unittest.skipUnless(URI and PASSWORD_FILE, "GRAPH_TEST_NEO4J_URI not set")
class CachedNeo4jLeakageTest(leakage_test.LeakageTest):
    """As served on the box: Neo4j with the in-memory read cache."""

    def make_store(self):
        from neo4j_store import CachedNeo4jStore

        return CachedNeo4jStore(neo4j_store())

    def close_store(self, store):
        store.close()


if __name__ == "__main__":
    unittest.main()
