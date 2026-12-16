"""The visual check of a designed deck (deck_vision). The renderer and the model are mocked:
these tests say nothing about what a real model sees on real pictures."""
import json
import unittest

import office_agent_test as agent_test
import deck_outline
import deck_vision
import task_report as tr
import task_report_test as trt
from task_report_test import editor, fake_result

PNG = b"\x89PNG\r\n\x1a\nfake"


class FakeModel:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 images=None, **_):
        self.calls.append({"system": system, "user": user, "images": images})
        if isinstance(self.reply, Exception):
            raise self.reply
        return {"content": self.reply if isinstance(self.reply, str)
                else json.dumps(self.reply, ensure_ascii=False)}


def pictures(data, width):
    return [PNG] * len(deck_vision.slide_titles(data))


def write(report):
    return tr.render_pptx(report, now=0)


SLIDES = (
    {"kind": "cover", "title": "Az L1 sor hozza a célt"},
    {"kind": "kpi", "title": "Az L1 sor OEE-je 84,6%",
     "kpis": [{"value": "84,6%", "label": "OEE, L1"}]},
    {"kind": "bullets", "title": "Mit jelent ez", "bullets": ["A cél teljesül.",
                                                              "Az L2 lassabb."],
     "notes": "Kérdés jöhet."},
    {"kind": "bullets", "title": "A gépek constantly futnak",
     "bullets": ["Első pont.", "Második pont.", "Harmadik pont.", "Negyedik pont.",
                 "Ez egy hosszú pont, amely két mondatból áll, és sokkal hosszabb a kelleténél "
                 "egy dián. A második mondat már csak részlet."]},
    {"kind": "bullets", "title": "Ugyanaz még egyszer", "bullets": ["A cél teljesül."]},
    {"kind": "chart", "title": "Az over limit gép a jobb",
     "chart": {"table": "t1", "label": "Machine", "values": ["OEE"], "type": "bar"}},
    {"kind": "closing", "title": "Következő lépés", "bullets": ["Mérjük újra."]})


class DeckVisionTest(unittest.TestCase):
    def setUp(self):
        self.saved = dict(deck_vision.SETTINGS)

    def tearDown(self):
        deck_vision.SETTINGS.clear()
        deck_vision.SETTINGS.update(self.saved)

    def designed(self, *slides):
        report = tr.describe(fake_result(), agent_test.ScriptedModel(editor()))
        deck = deck_outline.plan(report, fake_result(), "Készíts prezentációt.", [],
                                 agent_test.ScriptedModel(trt.DeckOutlineTest.design(*slides)))
        self.assertEqual(deck["source"], "design")
        report["deck"] = deck
        return report

    def test_the_model_points_and_the_code_fixes_the_deck(self):
        report = self.designed(*SLIDES)
        model = FakeModel({"issues": [
            {"slide": 2, "problem": "empty"},
            {"slide": 4, "problem": "language", "wrong": "constantly", "right": "folyamatosan"},
            {"slide": 4, "problem": "crowded"},
            {"slide": 5, "problem": "duplicate", "same_as": 3},
            {"slide": 4, "problem": "language", "wrong": "84,6%", "right": "85%"},
            {"slide": 4, "problem": "language", "wrong": "gépek", "right": "gépeken"},
            {"slide": 4, "problem": "ugly"}, {"slide": 99, "problem": "crowded"},
            {"slide": 8, "problem": "crowded"}]})
        done = deck_vision.check(report, write, pictures, model)
        call = model.calls[0]
        self.assertEqual(len(call["images"]), 8)       # seven slides and the sources
        self.assertIn("THE PRESENTATION (Hungarian), 8 slides", call["user"])
        self.assertIn("4. [bullets] A gépek constantly futnak", call["user"])
        self.assertIn("8. [sources] Források", call["user"])
        self.assertIn("not Hungarian", call["system"])
        self.assertEqual(done, [{"slide": 4, "problem": "language"},
                                {"slide": 4, "problem": "crowded"},
                                {"slide": 2, "problem": "empty"},
                                {"slide": 5, "problem": "duplicate"}])
        slides = report["deck"]["slides"]
        self.assertEqual([s["title"] for s in slides],
                         ["Az L1 sor hozza a célt", "Az L1 sor OEE-je 84,6%",
                          "A gépek folyamatosan futnak", "Az over limit gép a jobb",
                          "Következő lépés"])
        self.assertEqual(slides[1]["bullets"], ["A cél teljesül.", "Az L2 lassabb."])
        self.assertIn("Kérdés jöhet.", slides[1]["notes"])
        crowded = slides[2]
        self.assertEqual(crowded["bullets"], ["Első pont.", "Második pont.", "Harmadik pont."])
        self.assertIn("Negyedik pont.", crowded["notes"])
        self.assertIn("A második mondat már csak részlet.", crowded["notes"])
        # the duplicate ("Ugyanaz még egyszer") went; its text is the notes of the one kept,
        # which itself went into the key-figure slide
        self.assertIn("Ugyanaz még egyszer", slides[1]["notes"])
        self.assertEqual(report["deck"]["vision"]["slides"], 8)
        self.assertEqual(len(report["deck"]["vision"]["issues"]), 5)
        tr.render_pptx(report, now=0)

    def test_the_cover_and_the_closing_stay_and_a_short_deck_keeps_its_slides(self):
        report = self.designed(SLIDES[0], SLIDES[5], SLIDES[6])
        before = json.dumps(report["deck"]["slides"], ensure_ascii=False)
        model = FakeModel({"issues": [{"slide": 1, "problem": "duplicate", "same_as": 2},
                                      {"slide": 3, "problem": "empty"}]})
        self.assertEqual(deck_vision.check(report, write, pictures, model), [])
        self.assertEqual(json.dumps(report["deck"]["slides"], ensure_ascii=False), before)
        report = self.designed(SLIDES[0], SLIDES[1], SLIDES[2], SLIDES[5], SLIDES[6])
        model = FakeModel({"issues": [{"slide": 5, "problem": "duplicate", "same_as": 3}]})
        deck_vision.check(report, write, pictures, model)
        self.assertEqual([s["kind"] for s in report["deck"]["slides"]],
                         ["cover", "kpi", "chart", "closing"])
        # AL11: a deck of the slides the request asks for keeps all of them
        report = self.designed(SLIDES[0], SLIDES[1], SLIDES[2], SLIDES[5], SLIDES[6])
        report["deck"]["count"] = 5
        model = FakeModel({"issues": [{"slide": 5, "problem": "duplicate", "same_as": 3}]})
        self.assertEqual(deck_vision.check(report, write, pictures, model), [])
        self.assertEqual(len(report["deck"]["slides"]), 5)

    def test_without_pictures_or_a_usable_reply_the_deck_stays_as_it_was(self):
        cases = [(lambda data, width: None, FakeModel({"issues": []})),
                 (lambda data, width: [PNG], FakeModel({"issues": []})),
                 (pictures, FakeModel("not json at all")),
                 (pictures, FakeModel(RuntimeError("model down")))]
        for draw, model in cases:
            report = self.designed(*SLIDES)
            before = json.dumps(report["deck"], ensure_ascii=False)
            self.assertIsNone(deck_vision.check(report, write, draw, model))
            self.assertEqual(json.dumps(report["deck"], ensure_ascii=False), before)
        cancelled = FakeModel(type("Stop", (Exception,), {"code": "cancelled"})())
        with self.assertRaises(Exception):
            deck_vision.check(self.designed(*SLIDES), write, pictures, cancelled)

    def test_only_a_designed_deck_is_checked_and_the_switch_turns_it_off(self):
        report = self.designed(*SLIDES)
        deck_vision.SETTINGS.update(deck_vision.settings({"ADAPTER_DECK_VISION": "off"}))
        model = FakeModel({"issues": []})
        self.assertIsNone(deck_vision.check(report, write, pictures, model))
        self.assertEqual(model.calls, [])
        self.assertEqual(deck_vision.settings({"ADAPTER_DECK_VISION": "maybe"}),
                         {"vision": True})
        deck_vision.SETTINGS.update(vision=True)
        report["deck"]["source"] = "request"
        self.assertFalse(deck_vision.applies(report))

    def test_a_tables_continuation_slides_are_their_slides(self):
        slides = [{"title": "A"}, {"title": "B"}]
        self.assertEqual(deck_vision.slide_map(["A", "B (1/2)", "B (2/2)", "Források"], slides),
                         [0, 1, 1, None])

    def test_a_misspelled_replacement_takes_the_reports_own_spelling(self):
        report = {"deck": {"slides": [{"title": "Budapest constantly nőtt",
                                       "bullets": ["Konzisztensen emelkedő pálya"]}]}}

        def fixed(right):
            issue = {"slide": 1, "problem": "language", "wrong": "constantly", "right": right}
            return deck_vision._spelled([issue], report)[0]["right"]

        self.assertEqual(fixed("konisztensen"), "konzisztensen")
        self.assertEqual(fixed("Konisztensen"), "Konzisztensen")
        self.assertEqual(fixed("állandóan"), "állandóan")      # nothing close: as the model wrote


if __name__ == "__main__":
    unittest.main()
