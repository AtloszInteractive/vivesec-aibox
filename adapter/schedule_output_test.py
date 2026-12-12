"""schedule_output.py: the target folder, the file name template, notify and case_run."""
import datetime
import unittest

import schedule_output as so

MOMENT = datetime.datetime(2026, 12, 31, 7, 5, tzinfo=datetime.timezone.utc)


class FolderTest(unittest.TestCase):
    def test_a_folder_stays_below_the_target(self):
        self.assertEqual(so.clean_folder(" Reports\\Monthly/ "), "Reports/Monthly")
        self.assertEqual(so.clean_folder(""), "")
        self.assertEqual(so.clean_folder(None), "")
        for bad in ("../x", "a/../b", "a/./b", ".hidden", "a//b", "a/b/c/d/e/f", 7, "x" * 300):
            with self.assertRaises(so.OutputError, msg=bad) as caught:
                so.clean_folder(bad)
            self.assertEqual(caught.exception.field, "folder")


class TemplateTest(unittest.TestCase):
    def test_tokens_in_english_and_hungarian(self):
        template = so.clean_template("{ÜGYSZÁM}  havi {DÁTUM} {TIME} {CIM}")
        self.assertEqual(so.render_name(template, ".docx", MOMENT, "BV/2026/0042", "Riport: Q4"),
                         "BV-2026-0042 havi 2026-12-31 0705 Riport- Q4.docx")
        self.assertEqual(so.render_name("{YYYY}-{HH}-{NN}_{EEEE}{MM}{DD}", ".pdf", MOMENT),
                         "2026-12-31_20261231.pdf")

    def test_what_a_template_cannot_hold(self):
        for bad, code in (("a/{DATE}", "template_character"), ("{NOPE}", "template_token"),
                          ("{DATE", "template_braces"), ("x}", "template_braces"),
                          ("x" * 200, "template_too_long")):
            with self.assertRaises(so.OutputError, msg=bad) as caught:
                so.clean_template(bad)
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(so.clean_template("  "), "")

    def test_an_empty_name_or_none_keeps_the_box_name(self):
        self.assertIsNone(so.render_name("{CASE}", ".docx", MOMENT, None))
        self.assertIsNone(so.render_name("", ".docx", MOMENT))
        self.assertEqual(so.render_name("{CASE} riport", ".docx", MOMENT, None), "riport.docx")
        # a case number of dots and separators gives no hidden or relative name
        self.assertEqual(so.render_name("{CASE}", ".docx", MOMENT, "../.."), None)


class ChoiceTest(unittest.TestCase):
    def test_notify_case_run_and_the_outcome_kinds(self):
        self.assertEqual(so.clean_notify(None), ["done", "partial", "failed"])
        self.assertEqual(so.clean_notify(["failed", "done"]), ["done", "failed"])
        self.assertEqual(so.clean_notify([]), [])
        with self.assertRaises(so.OutputError):
            so.clean_notify(["always"])
        self.assertEqual((so.clean_case_run(""), so.clean_case_run("new")), (None, "new"))
        with self.assertRaises(so.OutputError):
            so.clean_case_run("each")
        self.assertEqual([so.notify_kind(o) for o in ("saved", "stored", "partial", "question",
                                                      "failed", "skipped", "not_saved")],
                         ["done", "done", "partial", "partial", "failed", "failed", "failed"])
        self.assertEqual(so.fields({"folder": "a", "notify": None}),
                         {"folder": "a", "notify": ["done", "partial", "failed"]})


if __name__ == "__main__":
    unittest.main()
