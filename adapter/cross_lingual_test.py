"""AJ16: an Office chat question written in another language than its passages is
searched in theirs too (cross_lingual), and the model's translation call
(llm.translate_query). The model is a fake: these tests show when the box translates
and what it sends, not how well a real model translates."""
import unittest
from unittest.mock import patch

import cross_lingual
import llm


def lang_of(text):
    return {"hu": "Hungarian", "en": "English"}.get((text or "")[:2], "")


def ctx(text):
    return {"text": text, "source_path": "/d/" + text}


class TargetTest(unittest.TestCase):
    def test_the_passages_language_when_it_is_not_the_question_s(self):
        mostly = [ctx("hu a"), ctx("hu b"), ctx("hu c"), ctx("en d"), ctx("?? e")]
        self.assertEqual(cross_lingual.target("English", mostly, lang_of), "Hungarian")
        # The question's own language, no language at all, or too few passages: nothing.
        self.assertEqual(cross_lingual.target("Hungarian", mostly, lang_of), "")
        self.assertEqual(cross_lingual.target("", mostly, lang_of), "")
        self.assertEqual(cross_lingual.target("English", [ctx("?? a")], lang_of), "")
        self.assertEqual(cross_lingual.target("English", [ctx("hu a")], lang_of), "")
        # A minority other language stays useful beside passages in the question's
        # language: an English distractor folder must not suppress Hungarian.
        split = [ctx("hu a"), ctx("hu b"), ctx("en c"), ctx("en d"), ctx("en e")]
        self.assertEqual(cross_lingual.target("German", split, lang_of), "English")
        self.assertEqual(cross_lingual.target("English", split, lang_of), "Hungarian")

    def test_one_clear_foreign_passage_can_retarget_through_distractors(self):
        clear = dict(ctx("hu a"), score=0.61)
        distractors = [dict(ctx("en b"), score=0.49), dict(ctx("en c"), score=0.48)]
        self.assertEqual(cross_lingual.target("English", [clear] + distractors, lang_of),
                         "Hungarian")
        clear["score"] = 0.54
        self.assertEqual(cross_lingual.target("English", [clear] + distractors, lang_of), "")

    def test_two_foreign_languages_keep_the_question_searchable_in_both(self):
        passages = [ctx("en a"), ctx("en b"), ctx("en c"),
                    ctx("hu d"), ctx("hu e"), ctx("hu f")]
        self.assertEqual(cross_lingual.targets("German", passages, lang_of),
                         ["English", "Hungarian"])
        asked = []
        translated = cross_lingual.prepare(
            "Wo ist es?", passages, "German", lang_of,
            lambda text, lang: asked.append(lang) or "translated " + lang)
        self.assertEqual(asked, ["English", "Hungarian"])
        self.assertEqual(translated,
                         {"lang": "English",
                          "alternates": ["translated English", "translated Hungarian"]})

    def test_prepare_translates_once_and_fails_open(self):
        asked = []

        def translate(text, lang):
            asked.append((text, lang))
            return "hol a proxy?"
        passages = [ctx("hu a"), ctx("hu b")]
        self.assertEqual(cross_lingual.prepare("where is the proxy?", passages, "English",
                                               lang_of, translate),
                         {"lang": "Hungarian", "alternates": ["hol a proxy?"]})
        self.assertEqual(asked, [("where is the proxy?", "Hungarian")])
        self.assertEqual(cross_lingual.prepare("hol?", passages, "Hungarian", lang_of,
                                               translate), {})
        self.assertEqual(len(asked), 1)
        self.assertEqual(cross_lingual.prepare("where?", passages, "English", lang_of,
                                               lambda text, lang: ""),
                         {"lang": "Hungarian", "alternates": [], "failed": True})

    def test_the_switch(self):
        self.assertTrue(cross_lingual.enabled({}))
        self.assertTrue(cross_lingual.enabled({"ADAPTER_CROSS_LINGUAL": "bogus"}))
        self.assertFalse(cross_lingual.enabled({"ADAPTER_CROSS_LINGUAL": "Off"}))


class TranslateQueryTest(unittest.TestCase):
    def ask(self, reply, text="How do I set the proxy?", lang="Hungarian"):
        calls = []

        def chat_call(system, user, **kwargs):
            calls.append((system, user, kwargs))
            if isinstance(reply, Exception):
                raise reply
            return reply, 0, 0
        with patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat_call", chat_call):
            return llm.translate_query(text, lang), calls

    def test_the_translation_line(self):
        out, calls = self.ask("„Hogyan állítom be a proxyt?”\n")
        self.assertEqual(out, "Hogyan állítom be a proxyt?")
        system, user, kwargs = calls[0]
        self.assertIn("Hungarian", system)
        self.assertEqual(user, "How do I set the proxy?")
        self.assertFalse(kwargs["stream"])

    def test_no_translation_when_it_cannot_be_trusted(self):
        self.assertEqual(self.ask("")[0], "")
        self.assertEqual(self.ask("How do I set the proxy?")[0], "")
        self.assertEqual(self.ask("x" * 500)[0], "")
        self.assertEqual(self.ask(OSError("gate busy"))[0], "")
        self.assertEqual(self.ask("Hogyan?", lang="Klingon"), ("", []))
        with patch.object(llm, "GENERATE", "off"):
            self.assertEqual(llm.translate_query("How?", "Hungarian"), "")


if __name__ == "__main__":
    unittest.main()
