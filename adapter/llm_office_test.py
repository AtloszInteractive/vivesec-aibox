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
            _capture(office=OFFICE, lang="Hungarian"),
            _capture(office=OFFICE, profile="hybrid"),
            _capture(office=OFFICE, contexts=[], chat_only=True,
                     history=[{"role": "user", "content": "a"}]),
        ]
        for system in prompts:
            self.assertIn("Save to drive", system)
            self.assertIn("PDF, Word (DOCX), PowerPoint (PPTX) or Markdown", system)
            self.assertIn("Never say that you cannot make a presentation", system)
            self.assertIn("Run as a task", system)
            self.assertIn("saved as a Word, Excel or PowerPoint file like it", system)
            self.assertIn("Never ask the user to upload", system)
            self.assertIn("SEARCH SCOPE: AI Use Case Teszt", system)
            self.assertIn("Give one answer", system)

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


if __name__ == "__main__":
    unittest.main()
