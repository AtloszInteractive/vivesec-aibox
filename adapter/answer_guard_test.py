"""The checks of a model's visible text: foreign scripts, the prompt's labels, a cut answer.

  Push-Location adapter; python -m unittest answer_guard_test; Pop-Location
"""
import unittest

import answer_guard as guard


class ForeignScriptTest(unittest.TestCase):
    def test_a_chinese_word_in_a_hungarian_sentence_is_marked(self):
        text = "Ez két\u5bf9\u4e0d\u540c forrásból jön, és \u4e3a\u4f55 nem?"
        self.assertEqual(guard.mark_foreign(text, "forrás"),
                         ("Ez két […] forrásból jön, és […] nem?", 2))

    def test_a_quotation_of_a_source_in_its_own_script_stays(self):
        allowed = guard.allowed_text("Hol az iroda?", [{"text": "Iroda: \u5317\u4eac, "
                                                                 "\u041c\u043e\u0441\u043a\u0432\u0430"}])
        text = "Az iroda: \u5317\u4eac [#1] és \u041c\u043e\u0441\u043a\u0432\u0430 [#1]."
        self.assertEqual(guard.foreign_runs(text, allowed), [])
        self.assertEqual(guard.mark_foreign(text + " \u4ee5\u53ca", allowed)[1], 1)

    def test_greek_symbols_are_not_a_foreign_script(self):
        self.assertFalse(guard.has_foreign("Δ: +26 552 736 HUF, Σ = 3"))

    def test_only_the_latin_answer_languages_are_checked(self):
        self.assertTrue(guard.checked("Hungarian", "Mi a határidő?"))
        self.assertTrue(guard.checked("", "Mi a határidő?"))
        self.assertFalse(guard.checked("", "\u622a\u6b62\u65e5\u671f\u662f\u4ec0\u4e48?"))
        self.assertFalse(guard.checked("Hungarian", "Hogy mondják kínaiul, hogy köszönöm?"))
        self.assertTrue(guard.checked("Hungarian", "Hány darab rendelés volt?"))


class InternalLabelTest(unittest.TestCase):
    def test_the_hungarian_label_takes_the_case_ending(self):
        for text, expected in (
                ("Mi áll rendelkezésre a CONTEXT-ben?", "Mi áll rendelkezésre a talált anyagban?"),
                ("A CONTEXT hat személyt tartalmaz [#1].", "A talált anyag hat személyt tartalmaz [#1]."),
                ("hiányzik a CONTEXT-ből", "hiányzik a talált anyagból"),
                ("több CONTEXT-részletben szerepel", "több részletben szerepel"),
                ("A határidő (CONTEXT) olvasható.", "A határidő olvasható.")):
            self.assertEqual(guard.replace_internal(text, "Hungarian"), (expected, 1))

    def test_other_languages_and_a_label_a_source_writes(self):
        self.assertEqual(guard.replace_internal("The CONTEXT covers May.", "English")[0],
                         "The retrieved material covers May.")
        self.assertEqual(guard.replace_internal("Im CONTEXT fehlt es.", "German")[0],
                         "Im Suchbefund fehlt es.")
        self.assertEqual(guard.replace_internal("A CONTEXT mező üres.", "Hungarian",
                                                "Mezők: CONTEXT, NAME"), ("A CONTEXT mező üres.", 0))
        self.assertEqual(guard.replace_internal("NO-CONTEXT", "English"), ("NO-CONTEXT", 0))


class CutTest(unittest.TestCase):
    def test_a_cut_answer_ends_at_its_last_complete_line_with_a_note(self):
        out = guard.trim_cut("Összesítés.\n| Gép | Selejt |\n| M1 | 2 |\n| M2 | 3", "Hungarian")
        self.assertTrue(out.startswith("Összesítés.\n| Gép | Selejt |\n| M1 | 2 |\n\n_"))
        self.assertIn("hosszkorlát miatt itt megszakadt", out)
        self.assertTrue(guard.trim_cut("First. Second half", "English").startswith(
            "First.\n\n_The answer was cut"))


if __name__ == "__main__":
    unittest.main()
