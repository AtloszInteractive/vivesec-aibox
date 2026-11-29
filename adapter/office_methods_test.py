import json
import os
import tempfile
import unittest

import office_methods
from office_methods import Method, MethodError, fold, load


def method(**extra):
    data = {"id": "bridge", "version": 1, "title": "Bridge", "when": "two periods",
            "triggers": ["price effect", "számla+szerződés"], "rules": ["Split the change."]}
    data.update(extra)
    return data


class ShippedMethodsTest(unittest.TestCase):
    def test_every_shipped_method_loads(self):
        library = load(trial=True)
        self.assertEqual(library.errors, [])
        self.assertEqual(sorted(library.methods), ["deadline_calendar", "duplicates",
                                                   "invoice_match", "oee", "variance_bridge"])
        for item in library.methods.values():
            with self.subTest(method=item.id):
                self.assertTrue(item.text().startswith("METHOD %s v" % item.id))
                self.assertIn("SQL hints:", item.text(analyst=True))

    def test_methods_on_trial_stay_out_of_the_default_library(self):
        self.assertEqual(sorted(load().methods), ["invoice_match", "oee", "variance_bridge"])

    def test_requests_suggest_their_methods(self):
        library = load(trial=True)
        cases = [
            ("Bontsd volumen-, ár- és összetételhatásra az árbevétel változását!",
             ["variance_bridge"]),
            ("Számold ki gépenként az OEE-t és a rendelkezésre állást!", ["oee"]),
            ("Vesd össze a számlákat a szerződéses árakkal és a megrendelésekkel!",
             ["invoice_match"]),
            ("Which contracts renew automatically, and what is the notice deadline?",
             ["deadline_calendar"]),
            ("Finde doppelt gebuchte Rechnungen.", ["duplicates"]),
            ("Készíts havi költségösszesítőt költséghelyenként.", []),
        ]
        for request, expected in cases:
            with self.subTest(request=request):
                self.assertEqual([item.id for item in library.match(request)], expected)


class MethodTest(unittest.TestCase):
    def test_triggers_match_word_starts_and_need_every_part(self):
        item = Method(method())
        self.assertTrue(item.matches(fold("The PRICE EFFECTS of 2026")))
        self.assertFalse(item.matches(fold("unprice effect")))
        self.assertTrue(item.matches(fold("a számlák és a szerződések")))
        self.assertFalse(item.matches(fold("a számlák listája")))

    def test_an_invalid_method_is_refused(self):
        for extra, message in [({"id": "Bad Id"}, "id"), ({"version": 0}, "version"),
                               ({"when": ""}, "when are required"), ({"rules": []}, "rules"),
                               ({"triggers": "oee"}, "triggers"),
                               ({"status": "draft"}, "status"),
                               ({"parameters": [{"name": "x"}]}, "parameter")]:
            with self.subTest(message=message):
                with self.assertRaisesRegex(MethodError, message):
                    Method(method(**extra))

    def test_a_broken_file_is_left_out_and_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            for name, content in [("a.json", json.dumps(method())), ("b.json", "{broken"),
                                  ("c.json", json.dumps(method(id="other", version="2"))),
                                  ("d.json", json.dumps(method())), ("notes.txt", "x")]:
                with open(os.path.join(directory, name), "w", encoding="utf-8") as handle:
                    handle.write(content)
            library = load(directory)
        self.assertEqual(list(library.methods), ["bridge"])
        self.assertEqual([error.split(":")[0] for error in library.errors],
                         ["b.json", "c.json", "bridge"])
        self.assertEqual(len(load(os.path.join(directory, "missing")).errors), 1)

    def test_the_default_library_is_the_shipped_directory(self):
        self.assertEqual(office_methods.DIRECTORY,
                         os.path.join(os.path.dirname(os.path.abspath(office_methods.__file__)),
                                      "methods"))
        self.assertIs(office_methods.default_library(), office_methods.default_library())


if __name__ == "__main__":
    unittest.main()
