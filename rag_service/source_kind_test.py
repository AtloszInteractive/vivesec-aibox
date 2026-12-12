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


QUESTION = ("Helix Components asked to move the delivery deadline of order PO-2026-0418. "
            "Should we accept the request?")


def _ids(pool):
    return [c["chunk_id"] for c in pool]


def _factories():
    import sqlite_store
    return (("json", store.RagStore), ("sqlite", sqlite_store.SqliteVecStore))


class GuideTest(unittest.TestCase):
    """41/4 (AD4): a walkthrough that quotes the demo question is a guide for it."""

    def test_an_instruction_then_the_question_in_every_ui_language(self):
        for text in (
                "Case 06. Type this question into the chat, in Chat mode:\n\"%s\"" % QUESTION,
                "06. eset. Írja be ezt a kérdést a chatbe, Chat módban: „%s”" % QUESTION,
                "Fall 06. Geben Sie diese Frage im Chat ein: %s" % QUESTION,
                "Sag 06. Skriv dette spørgsmål i chatten: %s" % QUESTION,
                "Question: %s Expected result: decline." % QUESTION):
            self.assertTrue(source_kind.quotes_question(QUESTION, text), text)

    def test_a_small_edit_still_quotes_it(self):
        edited = QUESTION.replace("Should we", "Should we really").replace("order ", "")
        self.assertTrue(source_kind.quotes_question(
            QUESTION, "Ask the box: \"%s\"" % edited))

    def test_in_doubt_nothing_is_a_guide(self):
        cue = "Type this question into the chat: "
        for question, text in (
                # the question copies a contract sentence: no instruction before it
                ("The Supplier delivers on the delivery date stated in the order.",
                 "7.1 The Supplier delivers on the delivery date stated in the order."),
                # a letter quoting it, without an instruction to ask it
                (QUESTION, "As we wrote: \"%s\"" % QUESTION),
                # too short a question
                ("What is the penalty?", cue + "What is the penalty?"),
                # the instruction too far before it
                (QUESTION, cue + "x " * 120 + QUESTION),
                # a paraphrase
                (QUESTION, cue + "Can Helix deliver PO-2026-0418 later, do we agree?"),
                # its words scattered over the passage
                (QUESTION, cue + " lorem ipsum dolor ".join(QUESTION.split())),
                (QUESTION, ""), (QUESTION, None)):
            self.assertFalse(source_kind.quotes_question(question, text), text)

    def test_every_passage_of_the_guide_is_marked(self):
        pool = [ctx("walk#1", 0.85), ctx("walk#2", 0.6), ctx("contract#1", 0.7),
                ctx("deck#1", 0.5, "presentation")]
        pool[0]["text"] = "Type this question into the chat: %s" % QUESTION
        pool[2]["text"] = "7.3 A delay of more than 10 days needs approval."
        source_kind.mark_guides(pool, QUESTION)
        self.assertEqual(["guide", "guide", None, "presentation"],
                         [c.get("source_kind") for c in pool])
        self.assertEqual("Type this question into the chat: %s" % QUESTION, pool[0]["text"])

    def test_a_guide_gives_way_within_three_margins_alone_it_stays(self):
        pool = [ctx("walk#1", 0.85, "guide"), ctx("walk#2", 0.70, "guide"),
                ctx("request#1", 0.81), ctx("contract#1", 0.60), ctx("other#1", 0.30)]
        self.assertEqual(["request#1", "contract#1", "walk#1", "walk#2", "other#1"],
                         _ids(source_kind.primary_first(pool, 3)))
        far = [ctx("walk#1", 0.85, "guide"), ctx("other#1", 0.50)]
        self.assertEqual(["walk#1", "other#1"], _ids(source_kind.primary_first(far, 1)))
        alone = [ctx("walk#1", 0.85, "guide"), ctx("walk#2", 0.70, "guide")]
        self.assertEqual(["walk#1", "walk#2"], _ids(source_kind.primary_first(alone, 1)))


class DescriptionTest(unittest.TestCase):
    """46/1 (AG3): a document describing other files of the drive does not come first."""

    @staticmethod
    def _ctx(path, score, text="passage", kind=None):
        out = {"source_path": DRIVE + "/" + path, "doc_id": path, "chunk_id": path + str(score),
               "score": score, "text": text}
        if kind:
            out["source_kind"] = kind
        return out

    def test_the_names_of_a_description(self):
        self.assertEqual("strong", source_kind.description_cue("a/ViVeSec_Office_AI_felhasznalasi_esetek_HU_4eset_v1.pdf"))
        self.assertEqual("strong", source_kind.description_cue("a/Use Cases.docx"))
        self.assertEqual("weak", source_kind.description_cue("a/Felhasználói kézikönyv.pdf"))
        for path in ("a/Szerződés_A.docx", "a/Use cases.xlsx", "a/usher.pdf", "a/case.pdf"):
            self.assertIsNone(source_kind.description_cue(path), path)

    def test_describes_needs_the_described_files(self):
        others = [DRIVE + "/Szerzodes_Alfa_2026.docx", DRIVE + "/Szabalyzat_v3.pdf"]
        self.assertTrue(source_kind.describes("x/felhasznalasi_esetek.pdf", "any", others))
        self.assertFalse(source_kind.describes("x/felhasznalasi_esetek.pdf", "any", []))
        self.assertFalse(source_kind.describes("x/kezikonyv.pdf", "no names here", others))
        self.assertTrue(source_kind.describes("x/kezikonyv.pdf", "See Szerzodes Alfa 2026.", others))
        text = "Files: Szerzodes_Alfa_2026.docx and Szabalyzat_v3.pdf."
        self.assertTrue(source_kind.describes("x/overview_of_files.pdf", text, others))
        self.assertFalse(source_kind.describes("x/memo.pdf", "Szerzodes_Alfa_2026.docx", others))

    def test_the_description_gives_way_within_three_margins_alone_it_stays(self):
        pool = [self._ctx("felhasznalasi_esetek.pdf", 0.85),
                self._ctx("Szerzodes_A.docx", 0.62), self._ctx("Szerzodes_B.docx", 0.60)]
        source_kind.mark_descriptions(pool)
        self.assertEqual(["description", None, None], [c.get("source_kind") for c in pool])
        order = source_kind.primary_first(pool, 2)
        self.assertEqual(["Szerzodes_A.docx", "Szerzodes_B.docx"],
                         [c["source_path"].rsplit("/", 1)[-1] for c in order[:2]])
        alone = [self._ctx("felhasznalasi_esetek.pdf", 0.85), self._ctx("felhasznalasi_esetek.pdf", 0.8)]
        source_kind.mark_descriptions(alone)
        self.assertTrue(all("source_kind" not in c for c in alone))
        self.assertEqual(alone, source_kind.primary_first(alone, 1))

    def test_a_marked_passage_keeps_its_kind(self):
        pool = [self._ctx("felhasznalasi_esetek.pdf", 0.8, kind="guide"),
                self._ctx("Szerzodes_A.docx", 0.7)]
        source_kind.mark_descriptions(pool)
        self.assertEqual("guide", pool[0]["source_kind"])


class GuideStoreTest(unittest.TestCase):
    """Both stores: the walkthrough quoting the question scores first, yet the case's
    documents come first and the walkthrough's passages are marked."""
    WALK = DRIVE + "/AI_Box_demo_cases_EN.pdf"
    REQUEST = DRIVE + "/06/Helix_request.md"
    ASKED = "zzquery " + QUESTION

    @staticmethod
    def _vector(text):
        if text.startswith("zzquery"):
            return [1.0, 0.0]
        if text.startswith("Case 06"):
            return [0.95, 0.312]
        if text.startswith("Request"):
            return [0.75, 0.661] if "far" not in text else [0.3, 0.954]
        return [-1.0, 0.0]

    def _store(self, factory, request="Request"):
        result = factory()
        if hasattr(result, "_conn"):
            self.addCleanup(result._conn.close)
        embed = patch.object(result, "_embed",
                             side_effect=lambda texts: [self._vector(t) for t in texts])
        embed.start()
        self.addCleanup(embed.stop)
        result._index_document(CORPUS, "default", self.WALK, "AI_Box_demo_cases_EN.pdf",
                               [(1, "root", "Case 06. Type this question into the chat, in "
                                            "Chat mode: \"%s\"" % self.ASKED),
                                (2, "root", "Case 06 expected result: decline.")], None, None)
        result._index_document(CORPUS, "default", self.REQUEST, "Helix_request.md",
                               [(1, "root", "%s: lorem ipsum dolor sit amet." % request)],
                               None, None)
        return result

    def test_the_case_documents_first_the_guide_marked_and_verbatim(self):
        for name, factory in _factories():
            with self.subTest(store=name):
                contexts, _ = self._store(factory).search_context(CORPUS, self.ASKED, top_k=2)
                self.assertEqual([self.REQUEST, self.WALK],
                                 [c["source_path"] for c in contexts])
                self.assertEqual("guide", contexts[1].get("source_kind"))
                self.assertIsNone(contexts[0].get("source_kind"))
                self.assertTrue(contexts[1]["text"].startswith("Case 06. Type this question"))
                contexts, _ = self._store(factory).search_context(
                    CORPUS, "zzquery penalty?", top_k=2)     # another question: no guide
                self.assertTrue(all("source_kind" not in c for c in contexts))

    def test_the_guide_alone_answers_when_nothing_comes_close(self):
        for name, factory in _factories():
            with self.subTest(store=name):
                contexts, _ = self._store(factory, "Request far").search_context(
                    CORPUS, self.ASKED, top_k=1)
                self.assertEqual([self.WALK], [c["source_path"] for c in contexts])

    def test_off_marks_nothing(self):
        for name, factory in _factories():
            with self.subTest(store=name):
                rag = self._store(factory)
                with patch.object(sys.modules[type(rag).__module__], "SECONDARY_ACTIVE", False):
                    contexts, _ = rag.search_context(CORPUS, self.ASKED, top_k=2)
                self.assertEqual(self.WALK, contexts[0]["source_path"])
                self.assertTrue(all("source_kind" not in c for c in contexts))



if __name__ == "__main__":
    unittest.main(verbosity=2)
