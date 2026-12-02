import unittest
from unittest import mock

import llm


class StripReasoningTest(unittest.TestCase):
    def test_think_blocks_and_stray_closing_tag(self):
        self.assertEqual(llm.strip_reasoning("<think>a\nb</think>\nThe answer is 49."),
                         "The answer is 49.")
        self.assertEqual(llm.strip_reasoning("reasoning...\n</think>\nFinal."), "Final.")
        self.assertEqual(llm.strip_reasoning("Done.\n<think>never closed"), "Done.")

    def test_leading_restart_sentence_is_dropped_rest_kept(self):
        text = "Az eredmény 48 nap.\nVárjunk, nézzük újra. A helyes érték 49 nap.\nÖsszesen: 49."
        self.assertEqual(llm.strip_reasoning(text),
                         "Az eredmény 48 nap.\nA helyes érték 49 nap.\nÖsszesen: 49.")
        self.assertEqual(llm.strip_reasoning("Wait, let me recheck 3.14 days.\nIt is 49."),
                         "It is 49.")

    def test_legitimate_text_is_untouched(self):
        for text in ("Wait times are 3.5 days on average.",
                     "Moment der Vertragsunterzeichnung: 2026-03-14.",
                     "| Várjunk, nézzük újra | 1 |",
                     "```\nWait, this is code.\n```",
                     "- Wait, a list item"):
            self.assertEqual(llm.strip_reasoning(text), text)

    def test_long_opener_and_empty_result_are_kept(self):
        long_line = "Wait, " + "x" * 120 + "."
        self.assertEqual(llm.strip_reasoning(long_line), long_line)
        self.assertEqual(llm.strip_reasoning("Várjunk."), "Várjunk.")
        self.assertEqual(llm.strip_reasoning(None), "")


class GenerateFiltersReasoningTest(unittest.TestCase):
    def test_chat_and_hybrid_answers_are_filtered_and_prompts_forbid_it(self):
        seen = []

        def fake(system, user, **kwargs):
            seen.append(system)
            return "Hmm, nézzük újra.\nHelyes: 49 nap.", None, None

        with mock.patch.object(llm, "_chat", fake), mock.patch.object(llm, "GENERATE", "on"):
            answer, _ = llm.generate("számolj", [], history=[{"role": "user", "content": "a"}],
                                     chat_only=True)
            hybrid, _ = llm.generate("számolj", [], profile="hybrid")
            grounded, _ = llm.generate("q", [{"file": "a.txt", "text": "x", "chunk_id": "1"}])
        self.assertEqual(answer, "Helyes: 49 nap.")
        self.assertEqual(hybrid, "Helyes: 49 nap.")
        self.assertEqual(grounded, "Helyes: 49 nap.")
        for system in seen:
            self.assertIn(llm.FINAL_ONLY_RULE, system)


if __name__ == "__main__":
    unittest.main()
