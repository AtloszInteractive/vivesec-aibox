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
