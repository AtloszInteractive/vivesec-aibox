import io
import json
import unittest
from unittest import mock

import llm


class StripReasoningTest(unittest.TestCase):
    def test_a_table_shown_twice_is_shown_once(self):
        table = "| Név | Összeg |\n|---|---|\n| A | 10 |\n| B | 20 |"
        text = "Itt a lista:\n\n%s\n\nMentés Excelbe:\n\n%s\n\nKész." % (table, table)
        out = llm.strip_reasoning(text)
        self.assertEqual(out.count("| A | 10 |"), 1)
        self.assertIn("Mentés Excelbe:", out)
        self.assertTrue(out.endswith("Kész."))
        other = table.replace("20", "30")
        both = "%s\n\n%s" % (table, other)
        self.assertEqual(llm.strip_reasoning(both), both)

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


class ThinkFieldTest(unittest.TestCase):
    def sent_think(self, think, level, own=None):
        sent = {}

        def urlopen(request, timeout=None):
            sent.update(json.loads(request.data.decode("utf-8")))
            return io.BytesIO(json.dumps({"message": {"content": "ok"}}).encode("utf-8"))

        with mock.patch.object(llm, "THINK", think), mock.patch.object(llm, "THINK_LEVEL", level), \
                mock.patch.object(llm.urllib.request, "urlopen", urlopen):
            llm._chat_call("sys", "user", stream=False, think=own)
        return sent.get("think", "omitted")

    def test_on_off_is_unchanged_without_a_level(self):
        self.assertEqual([self.sent_think(think, "") for think in ("off", "on", "")],
                         [False, True, "omitted"])

    def test_a_level_replaces_on_off(self):
        self.assertEqual(self.sent_think("off", "off"), "off")
        self.assertEqual(self.sent_think("off", "low"), "low")

    def test_a_calls_own_value_replaces_the_global_one(self):
        self.assertEqual(self.sent_think("off", "", own="medium"), "medium")
        self.assertIs(self.sent_think("on", "low", own=False), False)

    def test_pictures_go_with_the_last_user_message(self):
        sent = {}

        def urlopen(request, timeout=None):
            sent.update(json.loads(request.data.decode("utf-8")))
            return io.BytesIO(json.dumps({"message": {"content": "ok"}}).encode("utf-8"))

        with mock.patch.object(llm.urllib.request, "urlopen", urlopen):
            llm._chat_call("sys", "look", history=[{"role": "user", "content": "a"}],
                           stream=False, images=[b"\x89PNG1", b"\x89PNG2"])
        messages = sent["messages"]
        self.assertEqual(messages[-1]["images"], ["iVBORzE=", "iVBORzI="])
        self.assertTrue(all("images" not in message for message in messages[:-1]))

    def test_a_malformed_level_is_ignored(self):
        self.assertEqual([llm._think_level(raw) for raw in (" Off ", "high; rm", "", "x" * 40)],
                         ["off", "", "", ""])

    def test_thinking_needs_its_budget_unless_the_level_is_off(self):
        for think, level, expected in (("on", "", True), ("off", "", False), ("on", "off", False),
                                       ("off", "low", True), ("", "xhigh", True)):
            with mock.patch.object(llm, "THINK", think), mock.patch.object(llm, "THINK_LEVEL", level):
                self.assertEqual(llm.thinking_on(), expected, (think, level))


if __name__ == "__main__":
    unittest.main()
