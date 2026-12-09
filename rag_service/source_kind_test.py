"""Secondary sources (40/7, AC10): a presentation or summary beside the primary documents.

    python -m unittest source_kind_test
"""
import os
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import source_kind  # noqa: E402
import store  # noqa: E402

DRIVE = "/storage/drives/partner"
CORPUS = "partner-5555"


def slide(n):
    return "Slide %d deadline overview with the key figures of the case in short bullet points " \
           "for the meeting and the next steps of the team" % n


class KindTest(unittest.TestCase):
    def test_presentation_and_summary_names_in_every_ui_language(self):
        for path in ("Demo_presentation.pdf", "ugyfel prezentáció.pdf", "termékbemutató.docx",
                     "Q3-slides.pdf", "pitch deck.pdf", "Kundenpräsentation.pdf",
                     "Foliensatz_2026.pdf", "deck.odp", "anything.pptx"):
            self.assertEqual(source_kind.PRESENTATION, source_kind.kind(path), path)
        for path in ("Case summary.docx", "projektösszefoglaló.pdf", "Overview.md",
                     "Zusammenfassung.pdf", "sammenfatning.docx", "ProjectOverview.txt",
                     "áttekintés.pdf"):
            self.assertEqual(source_kind.SUMMARY, source_kind.kind(path), path)

    def test_in_doubt_a_document_stays_primary(self):
        for path in ("szerzodes.pdf", "Invoice summary.xlsx", "summary.csv", "cegkivonat.pdf",
                     "bankszamlakivonat.pdf", "kivonat.pdf", "presenter_notes_policy.pdf",
                     "deckhand_contract.pdf", "summarycode.pdf"):
            self.assertIsNone(source_kind.kind(path), path)

    def test_a_slide_like_pdf_is_a_presentation_a_report_or_a_drawing_is_not(self):
        self.assertEqual(source_kind.PRESENTATION, source_kind.kind("deal.pdf", [30] * 8))
        self.assertIsNone(source_kind.kind("deal.pdf", [30] * 5))          # too few pages
        self.assertIsNone(source_kind.kind("report.pdf", [320] * 8))       # full pages
        self.assertIsNone(source_kind.kind("plan.pdf", [6] * 12))          # a drawing's labels
        self.assertIsNone(source_kind.kind("mixed.pdf", [30] * 7 + [400]))  # one long page
        self.assertIsNone(source_kind.kind("deal.docx", [30] * 8))         # only a PDF by shape

    def test_page_words_count_the_overlap_of_two_chunks_once(self):
        words = ["w%d" % i for i in range(150)]
        chunks = [(1, " ".join(words[:100])), (1, " ".join(words[80:])), (2, "a b c")]
        self.assertEqual([150, 3], source_kind.page_word_counts(chunks))

    def test_switches(self):
        self.assertTrue(source_kind.active({}))
        self.assertTrue(source_kind.active({"RAG_SECONDARY_SOURCES": "maybe"}))
        self.assertFalse(source_kind.active({"RAG_SECONDARY_SOURCES": "OFF"}))
        self.assertEqual(0.10, source_kind.margin({}))
        self.assertEqual(0.2, source_kind.margin({"RAG_SECONDARY_MARGIN": "0.2"}))
        self.assertEqual(0.10, source_kind.margin({"RAG_SECONDARY_MARGIN": "7"}))
        self.assertEqual(0.10, source_kind.margin({"RAG_SECONDARY_MARGIN": "x"}))


def ctx(name, score, secondary=None):
    out = {"chunk_id": name, "source_path": name.split("#")[0], "score": score}
    if secondary:
        out["source_kind"] = secondary
    return out


class PrimaryFirstTest(unittest.TestCase):
    def ids(self, pool):
        return [c["chunk_id"] for c in pool]

    def test_a_close_primary_passage_takes_the_slot_and_the_primary_ones_go_first(self):
        pool = [ctx("deck#1", 0.80, "presentation"), ctx("deck#2", 0.78, "presentation"),
                ctx("contract#1", 0.75), ctx("contract#2", 0.72), ctx("contract#3", 0.62)]
        self.assertEqual(["contract#1", "contract#2", "contract#3", "deck#1", "deck#2"],
                         self.ids(source_kind.primary_first(pool, 3)))

    def test_a_secondary_passage_far_ahead_keeps_its_slot_after_the_primary_ones(self):
        pool = [ctx("deck#1", 0.90, "presentation"), ctx("contract#1", 0.85),
                ctx("deck#2", 0.84, "presentation"), ctx("other#1", 0.50)]
        # contract#1 is in the head; other#1 is far below deck#2 and holds no slot yet
        self.assertEqual(["contract#1", "deck#1", "deck#2", "other#1"],
                         self.ids(source_kind.primary_first(pool, 3)))

    def test_the_document_already_in_gets_twice_the_margin(self):
        pool = [ctx("contract#1", 0.90), ctx("deck#1", 0.88, "summary"),
                ctx("contract#2", 0.72)]
        self.assertEqual(["contract#1", "contract#2", "deck#1"],
                         self.ids(source_kind.primary_first(pool, 2)))
        pool[2]["score"] = 0.60
        self.assertEqual(["contract#1", "deck#1", "contract#2"],
                         self.ids(source_kind.primary_first(pool, 2)))

    def test_only_secondary_sources_are_still_used(self):
        pool = [ctx("deck#1", 0.8, "presentation"), ctx("deck#2", 0.7, "presentation")]
        self.assertEqual(["deck#1", "deck#2"], self.ids(source_kind.primary_first(pool, 2)))

    def test_nothing_marked_keeps_the_order(self):
        pool = [ctx("a#1", 0.5), ctx("b#1", 0.9)]
        self.assertIs(pool, source_kind.primary_first(pool, 2))


class StoreTest(unittest.TestCase):
    """Both stores: the deck's passages score higher than the contract's clauses."""
    DECK = DRIVE + "/Demo_presentation.pdf"
    CONTRACT = DRIVE + "/contract.pdf"
    SLIDES = DRIVE + "/meeting.pdf"

    @staticmethod
    def _vector(text):
        if text.startswith("zzquery"):
            return [1.0, 0.0]
        if text.startswith("Slide"):
            return [0.95, 0.312]
        if text.startswith("Clause"):
            return [0.88, 0.475] if "far" not in text else [0.3, 0.954]
        return [-1.0, 0.0]

    def _store(self, factory, clause="Clause"):
        result = factory()
        if hasattr(result, "_conn"):
            self.addCleanup(result._conn.close)
        embed = patch.object(result, "_embed",
                             side_effect=lambda texts: [self._vector(t) for t in texts])
        embed.start()
        self.addCleanup(embed.stop)
        result._index_document(CORPUS, "default", self.DECK, "Demo_presentation.pdf",
                               [(i, "root", slide(i)) for i in range(1, 4)], None, None)
        result._index_document(CORPUS, "default", self.CONTRACT, "contract.pdf",
                               [(i, "root", "%s %d.2 The supplier pays a penalty of %d "
                                            "percent." % (clause, i, i)) for i in range(1, 5)],
                               None, None)
        return result

    def factories(self):
        import sqlite_store
        return (("json", store.RagStore), ("sqlite", sqlite_store.SqliteVecStore))

    def test_the_contract_fills_the_top_k_and_the_deck_is_marked(self):
        for name, factory in self.factories():
            with self.subTest(store=name):
                contexts, _ = self._store(factory).search_context(CORPUS, "zzquery", top_k=3)
                self.assertEqual([self.CONTRACT] * 3, [c["source_path"] for c in contexts])
                self.assertTrue(all("source_kind" not in c for c in contexts))
                contexts, _ = self._store(factory).search_context(CORPUS, "zzquery", top_k=6)
                self.assertEqual([self.CONTRACT] * 4 + [self.DECK] * 2,
                                 [c["source_path"] for c in contexts])
                self.assertEqual(["presentation"] * 2, [c["source_kind"] for c in contexts[4:]])
                self.assertIn(contexts[4]["text"], [slide(i) for i in range(1, 4)])  # verbatim

    def test_the_deck_alone_answers_when_no_primary_passage_comes_close(self):
        for name, factory in self.factories():
            with self.subTest(store=name):
                contexts, _ = self._store(factory, "Clause far").search_context(
                    CORPUS, "zzquery", top_k=2)
                self.assertEqual([self.DECK] * 2, [c["source_path"] for c in contexts])

    def test_off_keeps_the_old_ranking(self):
        for name, factory in self.factories():
            with self.subTest(store=name):
                rag = self._store(factory)
                with patch.object(sys.modules[type(rag).__module__], "SECONDARY_ACTIVE", False):
                    contexts, _ = rag.search_context(CORPUS, "zzquery", top_k=3)
                self.assertEqual(self.DECK, contexts[0]["source_path"])
                self.assertTrue(all("source_kind" not in c for c in contexts))

    def test_a_slide_like_pdf_is_told_by_its_pages(self):
        for name, factory in self.factories():
            with self.subTest(store=name):
                rag = self._store(factory)
                rag._index_document(CORPUS, "default", self.SLIDES, "meeting.pdf",
                                    [(i, "root", slide(i)) for i in range(1, 9)], None, None)
                contexts, _ = rag.search_context(CORPUS, "zzquery", top_k=4)
                self.assertEqual([self.CONTRACT] * 4, [c["source_path"] for c in contexts])
                contexts, _ = rag.search_context(CORPUS, "zzquery", top_k=8)
                kinds = {c["source_path"]: c.get("source_kind") for c in contexts}
                self.assertIn(self.SLIDES, kinds)
                self.assertEqual("presentation", kinds[self.SLIDES])
                self.assertIsNone(kinds[self.CONTRACT])


if __name__ == "__main__":
    unittest.main(verbosity=2)
