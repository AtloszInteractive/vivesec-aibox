import unittest
from unittest.mock import patch

import llm
import whole_table
from store_http_test import ROOM, StandaloneHttpCase

HEAD = "Columns: datum | ugyfel | tetel | ora"
ROWS = ["datum: 10-%02d; ugyfel: EF-02; tetel: T-%d; ora: %d" % (d, 100 + d, d)
        for d in range(1, 9)]
PATH = "/d/ido/idonyilvantartas_2026-10.csv"


def chunk(rows, chunk_id, score=0.5, path=PATH):
    return {"source_path": path, "chunk_id": chunk_id, "score": score, "page_number": None,
            "text": "\n".join([HEAD] + rows)}


class WholeTableTest(unittest.TestCase):
    def setUp(self):
        # the index: three chunks, each repeating the last row of the one before
        self.index = [chunk(ROWS[0:3], "c1"), chunk(ROWS[2:6], "c2"), chunk(ROWS[5:8], "c3")]
        self.document = {"source_path": PATH, "truncated": False}

    def read(self, path):
        return (self.index, self.document) if path == PATH else ([], None)

    def test_overlapping_passages_give_way_to_every_row_once(self):
        # the search found c3 and c2 (sharing the 6th row) and missed the first rows
        other = {"source_path": "/d/szerzodes.docx", "text": "Átalánydíj 140 000 Ft",
                 "chunk_id": "d1"}
        contexts = [self.index[2], other, self.index[1]]
        out, given = whole_table.whole(contexts, self.read)
        self.assertEqual(given, [PATH])
        self.assertEqual([c["chunk_id"] for c in out], ["c3", "d1"])
        text = out[0]["text"]
        self.assertTrue(out[0]["whole_table"])
        self.assertEqual(text.split("\n"), [HEAD] + ROWS)

    def test_a_file_the_index_holds_in_part_keeps_its_passages(self):
        self.document = {"source_path": PATH, "truncated": True}
        contexts = [self.index[2], self.index[1]]
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))

    def test_a_big_table_or_rows_not_indexed_keep_their_passages(self):
        contexts = [self.index[1]]
        self.assertEqual(whole_table.whole(contexts, self.read, limit=100), (contexts, []))
        self.index = [chunk(ROWS[0:3] + ["[5 more rows not indexed]"], "c1")]
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))

    def test_no_table_or_a_box_note_is_left_alone(self):
        note = dict(self.index[1], origin="register-compare")
        doc = {"source_path": "/d/a.docx", "text": "Columns: x", "chunk_id": "x"}
        contexts = [note, doc]
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))

    def test_rows_the_file_repeats_stay(self):
        self.index = [chunk(ROWS[0:2] + [ROWS[1]], "c1")]
        out, _ = whole_table.whole([self.index[0]], self.read)
        self.assertEqual(out[0]["text"].split("\n"), [HEAD, ROWS[0], ROWS[1], ROWS[1]])


class ChatTest(StandaloneHttpCase):
    """The chat's search path; the RAG and the model are fakes (no real answer)."""

    CSV = ROOM + "/ido/idonyilvantartas.csv"

    def post(self, path, body):
        chunks = [dict(c, source_path=self.CSV) for c in
                  (chunk(ROWS[0:3], "c1"), chunk(ROWS[2:6], "c2"), chunk(ROWS[5:8], "c3"))]
        if path == "/rag/document_context":
            self.read.append(body["source_path"])
            return {"contexts": chunks, "document": {"source_path": body["source_path"],
                                                     "truncated": False}}
        if path == "/rag/search_context":
            return {"contexts": [chunks[2], chunks[1]], "debug": {}}
        return {"ok": True}

    def test_the_search_passages_of_a_small_table_give_way_to_the_whole_table(self):
        self.read, seen = [], {}

        def generate(question, contexts, **kwargs):
            seen["contexts"] = contexts
            return "Összesen [#1]", "fake"

        with patch.object(self.service, "rag_post_json", self.post), \
                patch.object(llm, "generate", generate):
            access = self.service.ACL.access_for("anna", None, None)
            result = self.service._answer("anna", ROOM + "/", "Mennyi az EF-02 órája?", 5,
                                          "Hungarian", access=access)
        self.assertEqual(len(self.read), 1)
        self.assertEqual(len(seen["contexts"]), 1)
        self.assertEqual(seen["contexts"][0]["text"].split("\n"), [HEAD] + ROWS)
        self.assertEqual(result["retrieval_debug"]["whole_tables"], [self.CSV])


if __name__ == "__main__":
    unittest.main()
