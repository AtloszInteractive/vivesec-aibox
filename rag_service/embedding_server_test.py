"""Embedding server changes must never mix old and new vectors."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "poc"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import store
import embeddings
import sqlite_store


class EmbeddingServerIsolationTest(unittest.TestCase):
    def test_both_stores_reject_search_and_ingest_on_switch_in_either_direction(self):
        for store_type in (store.RagStore, sqlite_store.SqliteVecStore):
            for previous, current in (("ollama", "openai"), ("openai", "ollama")):
                with self.subTest(store=store_type.__name__, previous=previous, current=current):
                    with patch.dict(os.environ, {"VIVESEC_EMBED_API": previous, "RAG_REEMBED": "off"}), \
                            patch.object(embeddings, "use_ollama_embed", return_value=True):
                        index = store_type()
                    if hasattr(index, "_conn"):
                        self.addCleanup(index._conn.close)
                    with patch.object(index, "_embed", side_effect=lambda texts: [[1.0, 0.0] for _ in texts]):
                        index._index_document("drive", "default", "/storage/a.txt", "a.txt",
                                              [(1, "root", "some text")], None, None)
                        with patch.dict(os.environ, {"VIVESEC_EMBED_API": current}):
                            index._backend = embeddings.backend_name(True)
                        with self.assertRaises(store.EmbeddingConflict):
                            index.search_context("drive", "some text")
                        with self.assertRaises(store.EmbeddingConflict):
                            index._index_document("drive", "default", "/storage/b.txt", "b.txt",
                                                  [(1, "root", "other text")], None, None)


if __name__ == "__main__":
    unittest.main()
