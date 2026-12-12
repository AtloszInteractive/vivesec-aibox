"""deck_set.py: the generated set is whole, the same bytes every time, and each case says
what its deck should show."""
import os
import tempfile
import unittest

import deck_set
import template_score


def _files(root):
    out = {}
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, root)] = handle.read()
    return out


class DeckSetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.one = tempfile.mkdtemp(prefix="deck_set_test_")
        cls.two = tempfile.mkdtemp(prefix="deck_set_test_")
        deck_set.generate(cls.one)
        deck_set.generate(cls.two)

    def test_the_selfcheck_passes(self):
        ok, lines = deck_set.selfcheck(self.one)
        self.assertTrue(ok, "\n".join(lines))
        self.assertEqual(len(lines), len(deck_set.CASES))

    def test_the_set_is_the_same_bytes_every_time(self):
        self.assertEqual(_files(self.one), _files(self.two))

    def test_every_case_says_what_its_deck_should_show(self):
        langs, outlines, kinds, samples = set(), 0, set(), set()
        for case_id, _ in deck_set.CASES:
            case = template_score.load_case(os.path.join(self.one, case_id))
            deck = case["deck"]
            self.assertEqual(case["format"], "pptx")
            samples.add(bool(case.get("sample")))
            low, high = deck["slides"]
            self.assertLessEqual(low, high)
            langs.add(deck["lang"])
            outlines += any("outline" in f or "vazlat" in f for f in case["data"])
            kinds.update(os.path.splitext(f)[1] for f in case["data"])
        self.assertEqual(langs, {"hu", "en"})
        self.assertEqual(samples, {True, False})
        self.assertGreaterEqual(outlines, 2)
        self.assertTrue({".csv", ".xlsx", ".txt"} <= kinds)


if __name__ == "__main__":
    unittest.main()
