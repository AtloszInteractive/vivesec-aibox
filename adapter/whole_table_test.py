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
        out, given = whole_table.whole(contexts, self.read, focus_limit=0)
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
        self.assertEqual(whole_table.whole(contexts, self.read, limit=100, focus_limit=0),
                         (contexts, []))
        self.index = [chunk(ROWS[0:3] + ["[5 more rows not indexed]"], "c1")]
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))

    def test_no_table_or_a_box_note_is_left_alone(self):
        note = dict(self.index[1], origin="register-compare")
        doc = {"source_path": "/d/a.docx", "text": "Columns: x", "chunk_id": "x"}
        contexts = [note, doc]
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))

    def test_rows_the_file_repeats_stay(self):
        self.index = [chunk(ROWS[0:2] + [ROWS[1]], "c1")]
        out, _ = whole_table.whole([self.index[0]], self.read, focus_limit=0)
        self.assertEqual(out[0]["text"].split("\n"), [HEAD, ROWS[0], ROWS[1], ROWS[1]])


class FocusTableTest(unittest.TestCase):
    """AK15: a return log of 120 rows the passages are about, over DEFAULT_LIMIT."""

    LOG = "/d/returns/returns_log.xlsx"
    COLUMNS = "Columns: Order no. | Return reason | Refund (USD)"
    REASONS = ("Too small, ordered by the size chart", "Changed my mind", "Too large")

    def setUp(self):
        rows = ["Order no.: WS-%05d; Return reason: %s; Refund (USD): %d"
                % (51000 + i, self.REASONS[i % 3], 100 + i % 3) for i in range(120)]
        self.index = [{"source_path": self.LOG, "chunk_id": "r%d" % n, "page_number": 1,
                       "text": "\n".join(["Sheet: Log", self.COLUMNS] + rows[n:n + 10])}
                      for n in range(0, 120, 10)]

    def read(self, path):
        return (self.index, {"source_path": path}) if path == self.LOG else ([], None)

    def test_the_table_the_passages_are_about_comes_whole_with_the_box_count(self):
        other = {"source_path": "/d/faq.docx", "chunk_id": "f", "text": "Returns: 14 days."}
        out, given = whole_table.whole([self.index[3], self.index[5], other], self.read)
        self.assertEqual(given, [self.LOG])
        lines = out[0]["text"].split("\n")
        self.assertGreater(len(out[0]["text"]), whole_table.DEFAULT_LIMIT)
        self.assertEqual(len([line for line in lines if line.startswith("Order no.")]), 120)
        self.assertIn("[Box count (Log): 120 rows, every row of the table, Refund (USD) "
                      "total 12 120]", lines)
        # the reasons as the file writes them, 40 rows each, with their refunds
        self.assertIn("[Box count by Return reason: Changed my mind: 40 rows, Refund (USD) "
                      "4 040; Too large: 40 rows, Refund (USD) 4 080; Too small, ordered by "
                      "the size chart: 40 rows, Refund (USD) 4 000]", lines)
        self.assertEqual(out[1:], [other])

    def test_a_big_table_beside_others_keeps_its_passages(self):
        others = [{"source_path": "/d/a%d.docx" % n, "chunk_id": "a%d" % n, "text": "x"}
                  for n in range(3)]
        contexts = [self.index[3]] + others
        self.assertEqual(whole_table.whole(contexts, self.read), (contexts, []))
        self.assertIsNone(whole_table.focus_of(contexts))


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
        # AK15: the table the passages are about comes with the box's count of its rows
        self.assertEqual(seen["contexts"][0]["text"].split("\n"),
                         [HEAD] + ROWS + ["[Box count: 8 rows, every row of the table]"])
        self.assertEqual(result["retrieval_debug"]["whole_tables"], [self.CSV])


if __name__ == "__main__":
    unittest.main()
