"""Secondary sources (40/7, AC10) on the adapter's side: the chat's context and merges,
the task's whole files. Model and RAG are fakes: these tests show what the model is
told and in which order, not how a real model weighs it (harness: usecase_eval.py)."""
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import chat_focus
import llm
import office_agent
import scope
import secondary_source
import workpack
from tablestore import TableStore
from workpack_test import fake_extract

D = "/storage/drives/partner"


def ctx(name, score, secondary=None, text=None):
    out = {"source_path": D + "/" + name.split("#")[0], "chunk_id": name, "score": score,
           "text": text or "passage %s" % name}
    if secondary:
        out["source_kind"] = secondary
    return out


class KindTest(unittest.TestCase):
    def test_the_rules_of_the_rag(self):
        self.assertEqual("presentation", secondary_source.kind("a/Demo bemutató.pdf"))
        self.assertEqual("presentation", secondary_source.kind("a/x.pptx"))
        self.assertEqual("summary", secondary_source.kind("a/UC27__osszefoglalo.md"))
        self.assertIsNone(secondary_source.kind("a/Invoice summary.xlsx"))
        self.assertIsNone(secondary_source.kind("a/cegkivonat.pdf"))
        deck = "\f".join("Slide %d: deadline, penalty and the next steps of the case for "
                         "the meeting of the team today" % i for i in range(8))
        self.assertEqual("presentation", secondary_source.kind("a/meeting.pdf", deck))
        self.assertIsNone(secondary_source.kind("a/meeting.pdf", deck.replace("\f", " ")))
        self.assertIsNone(secondary_source.kind("a/meeting.docx", deck))

    def test_secondary_files_are_set_apart_only_beside_a_primary_one(self):
        texts = [("a/contract.pdf", "x"), ("a/Demo_presentation.pdf", "y")]
        self.assertEqual({"a/Demo_presentation.pdf": "presentation"},
                         secondary_source.of_texts(texts))
        self.assertEqual({}, secondary_source.of_texts(texts[1:]))
        with patch.object(secondary_source, "ACTIVE", False):
            self.assertEqual({}, secondary_source.of_texts(texts))


class ChatContextTest(unittest.TestCase):
    def test_a_secondary_passage_is_labelled_and_the_rule_names_it(self):
        contexts = [ctx("contract.pdf#1", 0.8), ctx("Demo_presentation.pdf#1", 0.7,
                                                    "presentation")]
        block, citations = llm.build_context(contexts)
        self.assertIn("[#2] %s/Demo_presentation.pdf [presentation]\npassage" % D, block)
        self.assertIn("[#1] %s/contract.pdf\npassage" % D, block)
        self.assertEqual("presentation", citations[1]["source_kind"])
        self.assertNotIn("source_kind", citations[0])
        rules = llm.secondary_rules(contexts)
        self.assertIn("SECONDARY SOURCES: [#2] come from a presentation", rules)
        self.assertIn("the primary document is authoritative", rules)

    def test_no_rule_without_both_kinds_or_when_off(self):
        self.assertEqual("", llm.secondary_rules([ctx("contract.pdf#1", 0.8)]))
        self.assertEqual("", llm.secondary_rules([ctx("deck.pdf#1", 0.8, "presentation")]))
        contexts = [ctx("contract.pdf#1", 0.8), ctx("deck.pdf#1", 0.7, "summary")]
        with patch.object(secondary_source, "ACTIVE", False):
            self.assertEqual("", llm.secondary_rules(contexts))
            block, citations = llm.build_context(contexts)
        self.assertNotIn("[summary]", block)
        self.assertNotIn("source_kind", citations[1])

    def test_the_rule_reaches_the_grounded_and_the_hybrid_prompt(self):
        contexts = [ctx("contract.pdf#1", 0.8), ctx("deck.pdf#1", 0.7, "presentation")]
        for profile in ("grounded", "hybrid"):
            with self.subTest(profile=profile):
                prompts = []

                def chat(system, user, **kwargs):
                    prompts.append(user)
                    return "Answer [#1].", None, None
                with patch.object(llm, "_chat", chat), patch.object(llm, "GENERATE", "on"):
                    llm.generate("What is the penalty?", contexts, profile=profile)
                self.assertTrue(prompts, "no model call")
                self.assertIn("SECONDARY SOURCES: [#2]", prompts[0])


class ChatMergeTest(unittest.TestCase):
    def test_the_cut_keeps_primary_passages_in_the_top_k(self):
        contexts = [ctx("deck.pdf#1", 0.80, "presentation"), ctx("deck.pdf#2", 0.79,
                                                                 "presentation"),
                    ctx("contract.pdf#1", 0.75), ctx("contract.pdf#2", 0.74)]
        cut = chat_focus._cut(contexts, 2, 10000)
        self.assertEqual(["contract.pdf#1", "contract.pdf#2"], [c["chunk_id"] for c in cut])
        with patch.object(secondary_source, "ACTIVE", False):
            cut = chat_focus._cut(contexts, 2, 10000)
        self.assertEqual(["deck.pdf#1", "deck.pdf#2"], [c["chunk_id"] for c in cut])

    def test_a_secondary_passage_alone_is_used(self):
        contexts = [ctx("deck.pdf#1", 0.80, "presentation"), ctx("memo.pdf#1", 0.40)]
        cut = chat_focus._cut(contexts, 1, 10000)
        self.assertEqual(["deck.pdf#1"], [c["chunk_id"] for c in cut])


QUESTION = ("Helix Components asked to move the delivery deadline of order PO-2026-0418. "
            "Based on the supply contract and the delivery schedule, should we accept the "
            "request?")
WALK = "AI_Box_demo_cases_EN.pdf"


class GuideTest(unittest.TestCase):
    """41/4 (AD4): the RAG marks a walkthrough that quotes the question as a guide."""

    def guide(self, score=0.85):
        return ctx(WALK + "#6", score, "guide",
                   "Type this question into the chat, in Chat mode: \"%s\"" % QUESTION)

    def test_the_guide_is_labelled_and_its_own_rule_names_it(self):
        contexts = [ctx("06/Helix_request.md#1", 0.81), self.guide(),
                    ctx("deck.pdf#1", 0.6, "presentation")]
        block, citations = llm.build_context(contexts)
        self.assertIn("[#2] %s/%s [guide]\nType this question" % (D, WALK), block)
        self.assertEqual("guide", citations[1]["source_kind"])
        rules = llm.secondary_rules(contexts)
        self.assertIn("GUIDE PASSAGES: [#2] come from a guide", rules)
        self.assertIn("Never answer with its text or its instructions", rules)
        self.assertIn("SECONDARY SOURCES: [#3] come from a presentation", rules)
        self.assertNotIn("[#2]", rules.split("GUIDE PASSAGES")[0])
        self.assertEqual("", llm.secondary_rules([self.guide()]))    # alone: as any other
        with patch.object(secondary_source, "ACTIVE", False):
            self.assertEqual("", llm.secondary_rules(contexts))

    def test_the_cut_puts_the_case_documents_before_the_guide(self):
        contexts = [self.guide(0.85), ctx(WALK + "#7", 0.70, "guide"),
                    ctx("06/Helix_request.md#1", 0.81), ctx("06/contract.docx#1", 0.60),
                    ctx("other.md#1", 0.30)]
        cut = chat_focus._cut(contexts, 3, 10000)
        self.assertEqual(["06/Helix_request.md#1", "06/contract.docx#1", WALK + "#6"],
                         [c["chunk_id"] for c in cut])
        alone = [self.guide(0.85), ctx("other.md#1", 0.50)]
        self.assertEqual([WALK + "#6"], [c["chunk_id"] for c in chat_focus._cut(alone, 1, 10000)])

    def test_the_weighed_focus_does_not_give_way_to_the_guide(self):
        picked = [D + "/06/Helix_request.md", D + "/06/contract.docx"]
        found = [ctx("06/Helix_request.md#1", 0.81,
                     text="Helix asks to move the delivery of PO-2026-0418 to 22 December.")]
        pool = [self.guide(), found[0]]
        self.assertFalse(chat_focus.uncertain(QUESTION, found, pool, picked))
        self.assertFalse(chat_focus.weak(QUESTION, found, pool, picked))
        unmarked = [dict(pool[0], source_kind=None), found[0]]
        self.assertTrue(chat_focus.uncertain(QUESTION, found, unmarked, picked))
        self.assertTrue(chat_focus.weak(QUESTION, found, unmarked, picked))
        with patch.object(secondary_source, "ACTIVE", False):
            self.assertTrue(chat_focus.uncertain(QUESTION, found, pool, picked))


class DescriptionTest(unittest.TestCase):
    """46/1 (AG3): a document describing the files beside it comes after them."""
    DESC = "ViVeSec_Office_AI_felhasznalasi_esetek_HU.pdf"

    def test_the_rule_names_the_description_and_asks_for_the_secondary_label(self):
        contexts = [ctx("08/Szerzodes_A.docx#1", 0.62),
                    ctx(self.DESC + "#26", 0.80, "description")]
        block, citations = llm.build_context(contexts)
        self.assertIn("[#2] %s/%s [description]" % (D, self.DESC), block)
        rules = llm.secondary_rules(contexts)
        self.assertIn("DESCRIPTION PASSAGES: [#2]", rules)
        self.assertIn("másodlagos forrásból", rules)
        self.assertEqual("", llm.secondary_rules(contexts[1:]))

    def test_the_cut_and_the_focus_pass_it_over(self):
        contexts = [ctx(self.DESC + "#26", 0.80, "description"),
                    ctx("08/Szerzodes_A.docx#1", 0.62), ctx("08/Szabalyzat.pdf#1", 0.60)]
        cut = chat_focus._cut(contexts, 2, 10000)
        self.assertEqual(["08/Szerzodes_A.docx#1", "08/Szabalyzat.pdf#1"],
                         [c["chunk_id"] for c in cut])
        picked = [D + "/08/Szerzodes_A.docx"]
        found = [contexts[1]]
        self.assertFalse(chat_focus.weak("anything", found, contexts, picked + [D + "/x"]))

    def test_task_files_describing_the_others_come_last_and_alone_nothing_changes(self):
        texts = [(D + "/felhasznalasi_esetek.pdf", "A case: " + "Szerzodes_A.docx"),
                 (D + "/Szerzodes_A.docx", "clause"), (D + "/Szabalyzat.pdf", "policy")]
        self.assertEqual({D + "/felhasznalasi_esetek.pdf": "description"},
                         secondary_source.of_texts(texts))
        block = office_agent.texts_block(texts)
        self.assertLess(block.index("DOCUMENT %s/Szerzodes_A.docx:" % D),
                        block.index("felhasznalasi_esetek.pdf (secondary: description)"))
        self.assertEqual({}, secondary_source.of_texts(texts[:1]))
        self.assertEqual({}, secondary_source.of_texts([(D + "/memo.pdf", "x"), texts[1]]))


class TaskTextsTest(unittest.TestCase):
    def test_primary_files_first_the_secondary_one_marked(self):
        block = office_agent.texts_block([("a/Demo_presentation.pdf", "deck text"),
                                          ("a/contract.pdf", "clause text")])
        self.assertTrue(block.startswith("SECONDARY DOCUMENTS:"))
        self.assertLess(block.index("DOCUMENT a/contract.pdf:\nclause text"),
                        block.index("DOCUMENT a/Demo_presentation.pdf (secondary: "
                                    "presentation):\ndeck text"))

    def test_without_a_secondary_file_the_block_is_unchanged(self):
        self.assertEqual("DOCUMENT a/contract.pdf:\nx\n\nDOCUMENT a/memo.docx:\ny",
                         office_agent.texts_block([("a/contract.pdf", "x"),
                                                   ("a/memo.docx", "y")]))
        self.assertEqual("DOCUMENT a/summary.docx:\ny",
                         office_agent.texts_block([("a/summary.docx", "y")]))


class WorkPackTest(unittest.TestCase):
    def test_the_planner_is_told_which_file_is_secondary(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for rel, text in (("alpha/deal/contract.txt", "Clause 9.2: penalty 5 percent."),
                          ("alpha/deal/Demo_presentation.txt", "Penalty 3 percent.")):
            path = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        alpha = "/storage/drives/alpha"
        pack = workpack.build(workpack.LocalSource(root, "/storage/drives"), [alpha + "/deal"],
                              scope.resolve(alpha + "/"), extract=fake_extract(),
                              result_folder="AI eredmények")
        store = TableStore()
        self.addCleanup(store.close)
        pack.load(store)
        text = pack.describe(store)
        note = workpack.SECONDARY_NOTE % "presentation"
        self.assertIn("Demo_presentation.txt (txt, 18 B)\n" + note, text)
        self.assertEqual(1, text.count("NOTE: a secondary source"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
