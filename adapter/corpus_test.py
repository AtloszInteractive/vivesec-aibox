"""The ids the adapter derives must match the RAG's (rag_service/store.py)."""
import unittest
from unittest.mock import patch

import corpus


class DocIdTest(unittest.TestCase):
    def test_doc_id_is_the_rags(self):
        # Values computed with rag_service/store.py `_doc_id`.
        self.assertEqual("022ef9201f8c", corpus.doc_id_of(
            "default", "jelentesek-1a2b3c4d",
            "/storage/drives/jelentesek/feljegyzesek/2025/Feljegyzes_00169.docx"))
        self.assertEqual("b4f2b4d3f6fc", corpus.doc_id_of("t1", "c", "/storage/drives/x/a b/ő.pdf/"))


class LocalPrefixTest(unittest.TestCase):
    def test_a_prefix_that_could_reach_the_drives_turns_local_rooms_off(self):
        warnings = []
        self.assertEqual(corpus.parse_local_prefix("/storage/local/", "/storage/drives"),
                         "/storage/local")
        self.assertEqual(corpus.parse_local_prefix(None, "/storage/drives"), "")
        for raw in ("storage/local", "/", "/storage/../drives", "/storage//local",
                    "/storage/drives", "/storage/drives/local", "/storage"):
            self.assertEqual(corpus.parse_local_prefix(raw, "/storage/drives",
                                                       warn=warnings.append), "", raw)
        self.assertEqual(len(warnings), 7)

    def test_box_paths_never_name_a_local_room(self):
        with patch.object(corpus, "LOCAL_PREFIX", "/storage/local"):
            self.assertTrue(corpus.is_local("/storage/local/team/a.txt"))
            self.assertFalse(corpus.is_local("/storage/localx/a.txt"))
            self.assertEqual(corpus.drive_root_of_path("/storage/local/team/a.txt"),
                             "/storage/local/team")
            self.assertEqual(corpus.corpus_id_of_box_path("/storage/drives/hr/a.txt"),
                             corpus.corpus_id_of_drive("/storage/drives/hr/"))
            with self.assertRaises(ValueError):
                corpus.corpus_id_of_box_path("/storage/local/team/a.txt")
        self.assertFalse(corpus.is_local("/storage/local/team"))
        self.assertIsNone(corpus.drive_root_of_path("/storage/local/team/a.txt"))


if __name__ == "__main__":
    unittest.main()
