import unittest
from unittest import mock

import llm

CTX = [{"file": "a.txt", "text": "x", "chunk_id": "1", "source_path": "/d/a.txt"}]
OFFICE = {"drives": ["AI Use Case Teszt"]}


def _capture(**kwargs):
    seen = []

    def fake(system, user, **kw):
        seen.append((system, user))
        return "ok", None, None

    with mock.patch.object(llm, "_chat", fake), mock.patch.object(llm, "GENERATE", "on"):
        llm.generate("q", kwargs.pop("contexts", CTX), **kwargs)
    return seen[0][0]


class OfficePromptTest(unittest.TestCase):
    def test_every_office_prompt_knows_the_box_and_its_scope(self):
        prompts = [
            (_capture(office=OFFICE, lang="Hungarian"), "Futtatás feladatként"),
            (_capture(office=OFFICE, profile="hybrid"), "Run as a task"),
            (_capture(office=OFFICE, contexts=[], chat_only=True,
                      history=[{"role": "user", "content": "a"}]), "Run as a task"),
        ]
        for system, button in prompts:
            self.assertIn("Save to drive", system)
            self.assertIn("PDF, Word (DOCX), PowerPoint (PPTX) or Markdown", system)
            self.assertIn("Never say that you cannot make a presentation", system)
            self.assertIn("the '%s' button under the answer" % button, system)
            self.assertIn("saved as a Word, Excel or PowerPoint file like it", system)
            self.assertIn("Never ask the user to upload", system)
            self.assertIn("SEARCH SCOPE: AI Use Case Teszt", system)
            self.assertIn("Give one answer", system)

    def test_the_task_button_is_named_in_the_answer_language(self):
        # labels as the UI shows them (i18n-data.ts "Run as a task")
        for lang, label in (("English", "Run as a task"), ("Danish", "Kør som opgave"),
                            ("German", "Als Aufgabe ausführen")):
            with mock.patch.object(llm, "PROMPT_PROFILE", "strict"):
                system = _capture(office=OFFICE, lang=lang)
            self.assertIn("the '%s' button under the answer" % label, system)
            self.assertIn("point to the '%s' button" % label, system)
            if lang != "English":
                self.assertNotIn("Run as a task", system)

    def test_matrix_prompts_are_unchanged(self):
        for system in (_capture(lang="Hungarian"), _capture(profile="hybrid"),
                       _capture(contexts=[], chat_only=True,
                                history=[{"role": "user", "content": "a"}])):
            self.assertNotIn("Save to drive", system)
            self.assertNotIn("SEARCH SCOPE", system)
        self.assertIn(llm.refusal("Hungarian"), _capture(lang="Hungarian"))

    def test_grounding_rules_still_bind_the_office_answer(self):
        system = _capture(office=OFFICE, lang="English")
        self.assertIn("Use ONLY facts that appear in CONTEXT", system)
        self.assertIn("Every figure you write MUST appear verbatim in CONTEXT", system)
        self.assertIn(llm.office_not_found("English", OFFICE["drives"]), system)
        self.assertNotIn(llm.refusal("English"), system)


class OfficeEmptySearchTest(unittest.TestCase):
    def test_no_context_does_not_deny_the_data_or_ask_for_an_upload(self):
        for lang in ("Hungarian", "English", "Danish", "German"):
            with mock.patch.object(llm, "_chat") as chat:
                answer, backend = llm.generate("q", [], lang=lang, office=OFFICE)
            chat.assert_not_called()
            self.assertEqual(backend, "no-context")
            self.assertIn("AI Use Case Teszt", answer)
            self.assertNotEqual(answer, llm.refusal(lang))
            self.assertNotIn("%s", answer)

    def test_the_hungarian_message_names_the_next_steps(self):
        text = llm.office_not_found("Hungarian", ["A", "B"])
        self.assertIn("Kerestem itt: A, B.", text)
        self.assertIn("nem azt jelenti, hogy az adat nem létezik", text)
        self.assertIn("jelöld ki", text)
        self.assertIn("Nem kell semmit feltöltened", text)

    def test_a_task_answer_loses_a_trailing_office_not_found_sentence(self):
        sentence = llm.office_not_found("English", OFFICE["drives"])
        body = "Report body [#1]"
        self.assertEqual(
            llm._strip_trailing_refusal(body + "\n\n" + sentence, "English", OFFICE), body)
        # as before: not stripped without the office, kept when it is the whole answer
        self.assertEqual(llm._strip_trailing_refusal(sentence, "English", OFFICE), sentence)
        self.assertIn(sentence, llm._strip_trailing_refusal(
            body + "\n\n" + sentence, "English"))

        def fake(system, user, **kw):
            return body + "\n\n" + sentence, None, None

        with mock.patch.object(llm, "_chat", fake), mock.patch.object(llm, "GENERATE", "on"):
            answer, _ = llm.generate("q", CTX, lang="English", task="report", office=OFFICE)
        self.assertEqual(answer, body)

    def test_without_office_the_refusal_is_the_old_one(self):
        self.assertEqual(llm.generate("q", [], lang="English"),
                         (llm.refusal("English"), "no-context"))

    def test_no_drive_names_leaves_out_the_searched_sentence(self):
        self.assertNotIn("I searched", llm.office_not_found("English"))


class AnswerGuardTest(unittest.TestCase):
    """The visible answer: a foreign script is asked again then marked, the prompt's labels
    are worded, a cut answer is said to be cut (llm._guarded_answer)."""

    def generate(self, replies, done=None, **kwargs):
        calls = []

        def fake(system, user, **kw):
            calls.append(system)
            llm._LAST_CALL.done_reason = (done or {}).get(len(calls))
            return replies[len(calls) - 1], 10, 10 ** 9

        with mock.patch.object(llm, "_chat", fake), mock.patch.object(llm, "GENERATE", "on"):
            answer, backend = llm.generate(kwargs.pop("question", "Mi a határidő?"),
                                           kwargs.pop("contexts", CTX), **kwargs)
        return answer, backend, calls

    def test_a_chinese_word_is_asked_again_with_the_language_rule(self):
        answer, backend, calls = self.generate(
            ["A határidő \u4e3a\u4f55 2026-12-31 [#1].", "A határidő 2026-12-31 [#1]."],
            lang="Hungarian", office=OFFICE)
        self.assertEqual(answer, "A határidő 2026-12-31 [#1].")
        self.assertEqual(len(calls), 2)
        self.assertNotIn("LANGUAGE CHECK", calls[0])
        self.assertIn("LANGUAGE CHECK", calls[1])
        self.assertIn("in Hungarian only", calls[1])
        self.assertIn(llm.RETRIED_LABEL, backend)
        self.assertNotIn(llm.FOREIGN_LABEL, backend)

    def test_what_is_still_foreign_is_marked_and_said(self):
        for kwargs in ({"lang": "Hungarian"}, {"lang": "Hungarian", "profile": "hybrid"},
                       {"lang": None, "contexts": [], "chat_only": True,
                        "history": [{"role": "assistant", "content": "x"}]}):
            answer, backend, calls = self.generate(
                ["Ezek\u867d hatályosak.", "Ezek\u867d hatályosak."], **kwargs)
            self.assertEqual(len(calls), 2, kwargs)
            self.assertTrue(answer.startswith("Ezek […] hatályosak."), answer)
            self.assertIn("nem a válasz nyelvén írt részt kihagytam", answer)
            self.assertIn(llm.FOREIGN_LABEL, backend)

    def test_a_source_quoted_in_its_own_script_is_not_asked_again(self):
        contexts = [{"text": "Partner: \u5317\u4eac Trading", "source_path": "/d/a.txt"}]
        answer, backend, calls = self.generate(["A partner: \u5317\u4eac Trading [#1]."],
                                               lang="Hungarian", contexts=contexts)
        self.assertEqual((answer, len(calls)), ("A partner: \u5317\u4eac Trading [#1].", 1))

    def test_the_prompt_label_is_worded_and_a_cut_answer_is_said_to_be_cut(self):
        answer, backend, _ = self.generate(
            ["A CONTEXT-ben két sor van [#1].\n| A | B |\n| 1 | 2"], done={1: "length"},
            lang="Hungarian", office=OFFICE)
        self.assertTrue(answer.startswith("A talált anyagban két sor van [#1].\n| A | B |\n\n_"))
        self.assertIn("hosszkorlát miatt itt megszakadt", answer)
        self.assertIn(llm.CUT_LABEL, backend)

    def test_the_strict_rules_only_on_the_strict_profile(self):
        standard = _capture(office=OFFICE, lang="Hungarian")
        self.assertNotIn("Latin alphabet", standard)
        users = []

        def fake(system, user, **kw):
            users.append(user)
            return "ok", None, None

        with mock.patch.object(llm, "_chat", fake), mock.patch.object(llm, "GENERATE", "on"):
            llm.generate("q", CTX, lang="Hungarian", office=OFFICE)
            with mock.patch.object(llm, "PROMPT_PROFILE", "strict"):
                llm.generate("q", CTX, lang="Hungarian", office=OFFICE)
                llm.generate("q", CTX, lang="Hungarian", office=OFFICE, task="report")
        self.assertNotIn("compute nothing yourself", users[0])
        self.assertTrue(users[1].endswith(
            llm.STRICT_CHAT_TAIL + llm.STRICT_OFFICE_TAIL % "Futtatás feladatként"))
        self.assertNotIn("compute nothing yourself", users[2])
        with mock.patch.object(llm, "PROMPT_PROFILE", "strict"):
            chat = _capture(office=OFFICE, lang="Hungarian")
            task = _capture(office=OFFICE, lang="Hungarian", task="report")
            hybrid = _capture(office=OFFICE, lang="Hungarian", profile="hybrid")
        self.assertIn("in Hungarian, in the Latin alphabet", chat)
        self.assertIn("never write them in the answer", chat)
        self.assertIn("stay under about 350 words", chat)
        self.assertIn("'Futtatás feladatként' button, which computes it", chat)
        self.assertNotIn("Run as a task", chat)
        self.assertNotIn("Run as a task", task)
        self.assertIn("Latin alphabet", task)
        self.assertNotIn("350 words", task)
        self.assertIn("350 words", hybrid)
        self.assertNotIn("Do not calculate", hybrid)


if __name__ == "__main__":
    unittest.main()
